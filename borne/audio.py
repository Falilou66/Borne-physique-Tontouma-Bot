"""Capture et restitution audio — ALSA, via arecord et aplay.

Pourquoi les outils en ligne de commande plutôt qu'une bibliothèque
---------------------------------------------------------------------
`arecord` et `aplay` sont livrés avec Raspberry Pi OS, ne se compilent pas, ne
dépendent d'aucune roue Python et acceptent un nom de périphérique ALSA tel
quel. Sur une borne qu'un technicien installera sans réseau de développement,
c'est ce qui a le moins de chances de casser. PortAudio et consorts apportent
surtout des occasions de panne à l'installation.

Le format est imposé par le service IA
--------------------------------------
WAV PCM 16 bits, 16 kHz, mono. C'est ce qu'attendent Whisper et
Wolof-HuBERT-CTC ; envoyer autre chose oblige le serveur à reconvertir, ou fait
transcrire du bruit.
"""
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Optional

from .config import reglages
from .journal import journal

_log = journal("audio")

TAUX = 16000
CANAUX = 1
FORMAT = "S16_LE"

# Au-delà de cette proportion d'échantillons en butée, l'enregistrement est
# écrêté et la transcription se dégrade fortement.
#
# Mesuré sur le modèle wolof, en comparant à une captation propre :
#   signal faible (-26 dB) + bruit de salle  → WER 0,043   (négligeable)
#   gain simple  +20 dB                      → WER 0,043   (n'apporte rien)
#   normalisation dynamique                  → WER 0,098   (AGGRAVE : elle
#                                                comprime et déforme)
#   saturation   +18 dB                      → WER 0,630   (désastreux)
#
# La leçon est contre-intuitive et dicte tout le réglage du matériel : un micro
# trop DISCRET ne coûte presque rien, un micro trop FORT ruine la
# transcription. On règle donc le gain bas, et on surveille l'écrêtage — au
# lieu d'ajouter un contrôle automatique de gain, qui ne ferait que pousser
# vers le seul défaut vraiment grave.
SEUIL_ECRETAGE = 0.005          # 0,5 % des échantillons
PLEINE_ECHELLE = 32767


def niveau(chemin: str) -> dict:
    """Crête et taux d'écrêtage d'un WAV 16 bits.

    Sans numpy : `array` de la bibliothèque standard suffit, et `audioop` — qui
    aurait fait ça en une ligne — a été retiré de Python 3.13.
    """
    import array
    import wave
    try:
        with wave.open(chemin, "rb") as w:
            if w.getsampwidth() != 2:
                return {"lisible": False}
            trames = w.readframes(w.getnframes())
            duree = w.getnframes() / float(w.getframerate() or TAUX)
    except (OSError, wave.Error):
        return {"lisible": False}

    ech = array.array("h")
    ech.frombytes(trames[: len(trames) - (len(trames) % 2)])
    if not ech:
        return {"lisible": False}

    crete = max(abs(min(ech)), abs(max(ech)))
    en_butee = sum(1 for v in ech if abs(v) >= PLEINE_ECHELLE - 1)
    taux = en_butee / len(ech)
    import math
    return {
        "lisible":  True,
        "duree_s":  round(duree, 2),
        "crete_db": round(20 * math.log10(crete / PLEINE_ECHELLE), 1) if crete else -99.0,
        "ecretage": round(taux, 5),
        "sature":   taux > SEUIL_ECRETAGE,
    }


def outils_presents() -> tuple[bool, str]:
    """`arecord` et `aplay` sont-ils installés ?"""
    manquants = [o for o in ("arecord", "aplay") if shutil.which(o) is None]
    if manquants:
        return False, ("outils ALSA absents : " + ", ".join(manquants) +
                       " — installez le paquet alsa-utils")
    return True, ""


# =============================================================================
#  Capture
# =============================================================================

class Enregistreur:
    """Enregistre tant que le bouton est maintenu.

    L'appelant démarre à l'appui et arrête au relâchement : aucune détection de
    silence, donc rien à régler en fonction du bruit de la salle. Une durée
    maximale reste en place pour le cas où un bouton resterait coincé — sur une
    borne publique, ça arrive.
    """

    def __init__(self, peripherique: str = None, duree_max_s: int = None):
        self.peripherique = peripherique or reglages.AUDIO_ENTREE
        self.duree_max_s = duree_max_s or reglages.DUREE_MAX_S
        self._proc: Optional[subprocess.Popen] = None
        self._chemin: Optional[str] = None
        self._debut: float = 0.0
        self._minuteur: Optional[threading.Timer] = None
        self._verrou = threading.Lock()

    @property
    def en_cours(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def demarrer(self) -> bool:
        with self._verrou:
            if self.en_cours:
                return True
            fd, self._chemin = tempfile.mkstemp(prefix="question_", suffix=".wav")
            os.close(fd)
            cmd = ["arecord", "-D", self.peripherique, "-f", FORMAT,
                   "-r", str(TAUX), "-c", str(CANAUX), "-t", "wav",
                   "-d", str(self.duree_max_s), self._chemin]
            try:
                self._proc = subprocess.Popen(
                    cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            except FileNotFoundError:
                _log.error("arecord introuvable — installez alsa-utils")
                self._supprimer(self._chemin)
                self._proc = self._chemin = None
                return False
            try:
                self._proc.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass
            else:
                erreur = (self._proc.stderr.read().decode(errors="replace").strip()
                          if self._proc.stderr else "")
                _log.error("arecord n'a pas pu démarrer%s",
                           f" : {erreur.splitlines()[-1][:160]}" if erreur else "")
                self._supprimer(self._chemin)
                self._proc = self._chemin = None
                return False
            self._debut = time.monotonic()
            _log.info("enregistrement démarré (%s)", self.peripherique)
            return True

    def arreter(self) -> Optional[str]:
        """Arrête et retourne le chemin du WAV, ou None si rien d'exploitable."""
        with self._verrou:
            proc, chemin = self._proc, self._chemin
            self._proc = self._chemin = None
        if proc is None:
            return None

        duree = time.monotonic() - self._debut
        try:
            proc.terminate()
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)

        erreur = (proc.stderr.read().decode(errors="replace").strip()
                  if proc.stderr else "")
        if erreur and "Aborted" not in erreur and "Interrupted" not in erreur:
            _log.warning("arecord : %s", erreur.splitlines()[-1][:160])

        taille = os.path.getsize(chemin) if chemin and os.path.exists(chemin) else 0
        # 44 octets = un en-tête WAV sans échantillon. En dessous d'un tiers de
        # seconde, il n'y a rien à transcrire : mieux vaut le dire à l'usager
        # que d'envoyer du vide au serveur et lui rendre une réponse absurde.
        if taille <= 44 or duree < 0.35:
            _log.info("enregistrement trop court (%.2f s, %d o) — ignoré", duree, taille)
            self._supprimer(chemin)
            return None

        n = niveau(chemin)
        if n.get("sature"):
            # L'écrêtage est le seul défaut de captation qui ruine vraiment la
            # transcription : il doit se voir dans le journal, pas se deviner
            # en écoutant des réponses absurdes pendant une semaine.
            _log.warning("enregistrement ÉCRÊTÉ (%.1f %% des échantillons en butée, "
                         "crête %.1f dB) — baissez le gain du micro : "
                         "`alsamixer` puis F4",
                         n["ecretage"] * 100, n["crete_db"])
        elif n.get("lisible"):
            _log.info("enregistrement terminé : %.1f s, %.0f Ko, crête %.1f dB",
                      duree, taille / 1024, n["crete_db"])
        else:
            _log.info("enregistrement terminé : %.1f s, %.0f Ko", duree, taille / 1024)
        return chemin

    def annuler(self) -> None:
        chemin = self.arreter()
        self._supprimer(chemin)

    @staticmethod
    def _supprimer(chemin: Optional[str]) -> None:
        if chemin and os.path.exists(chemin):
            try:
                os.unlink(chemin)
            except OSError:
                pass


# =============================================================================
#  Restitution
# =============================================================================

class Lecteur:
    """File de lecture des morceaux de synthèse, dans l'ordre.

    Le serveur produit la voix par morceaux et les annonce au fil de l'eau : le
    premier son est disponible bien avant la fin de l'énoncé. Cette file les
    enchaîne sans trou.

    Elle est faite pour ATTENDRE : la synthèse produit environ deux fois moins
    vite qu'on n'écoute, donc la file se vide en cours de route. Rendre la main
    à ce moment-là couperait la phrase au milieu.
    """

    def __init__(self, peripherique: str = None):
        self.peripherique = peripherique or reglages.AUDIO_SORTIE
        self._file: "queue.Queue[Optional[str]]" = queue.Queue()
        self._fil: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._stop = threading.Event()
        self._fini = threading.Event()
        self._fini.set()

    def enfiler(self, chemin: str) -> None:
        # `_stop` est remis à zéro AVANT le test de vivacité du fil, et non
        # dedans. Sinon : `couper()` lève `_stop`, le fil met jusqu'à 0,3 s à
        # s'en apercevoir (il dort sur `queue.get`), et un morceau enfilé dans
        # cet intervalle trouve le fil encore vivant. On ne relance donc rien,
        # `_stop` reste levé, le fil sort — et le morceau dort dans la file
        # sans que personne ne le joue. Silence complet, aucune trace.
        self._stop.clear()
        self._fini.clear()
        self._file.put(chemin)
        if self._fil is None or not self._fil.is_alive():
            self._fil = threading.Thread(target=self._boucle, daemon=True)
            self._fil.start()

    def terminer(self) -> None:
        """Signale qu'il n'y aura plus de morceau — la file se vide puis s'arrête."""
        self._file.put(None)

    def attendre(self, timeout: float = None) -> bool:
        return self._fini.wait(timeout)

    @property
    def parle(self) -> bool:
        return not self._fini.is_set()

    def couper(self) -> None:
        """Arrête net et vide la file — bouton d'arrêt, nouvelle question."""
        self._stop.set()
        while not self._file.empty():
            try:
                self._file.get_nowait()
            except queue.Empty:
                break
        proc = self._proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=1)
            except Exception:  # noqa: BLE001
                proc.kill()
        self._fini.set()

    # Sur la sortie HDMI, la carte peut être retenue une fraction de seconde
    # par WirePlumber (Pi OS tourne sous PipeWire) ou par le navigateur
    # kiosque qui sonde les périphériques audio — surtout juste après le
    # démarrage du service. `aplay` échoue alors avec `Device or resource
    # busy` sur un appel qui, repris aussitôt, réussit sans rien changer
    # d'autre. Observé en usage réel le 22/09 : les deux messages de
    # bienvenue avaient échoué ainsi à l'allumage.
    _ESSAIS_SI_OCCUPE = 3
    _ATTENTE_REESSAI_S = 0.3

    def _boucle(self) -> None:
        while not self._stop.is_set():
            try:
                chemin = self._file.get(timeout=0.3)
            except queue.Empty:
                continue
            if chemin is None:
                break
            if not os.path.exists(chemin):
                _log.warning("morceau introuvable : %s", chemin)
                continue
            if not self._jouer(chemin):
                break
        self._fini.set()

    def _jouer(self, chemin: str) -> bool:
        """Joue un fichier. Rend False seulement si `aplay` est introuvable —
        les autres échecs sont journalisés mais ne doivent pas arrêter la file."""
        for essai in range(1, self._ESSAIS_SI_OCCUPE + 1):
            if self._stop.is_set():
                return True
            try:
                t0 = time.time()
                self._proc = subprocess.Popen(
                    ["aplay", "-D", self.peripherique, "-q", chemin],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                # `communicate` plutôt que `wait` : la sortie d'erreur est un
                # tuyau, et un `wait` qui ne le lit pas se bloque dès qu'aplay
                # le remplit. Le contenu sert aussi à dire POURQUOI ça n'a pas
                # joué, au lieu de laisser un silence sans explication.
                _, err = self._proc.communicate()
                code = self._proc.returncode
            except FileNotFoundError:
                _log.error("aplay introuvable — installez alsa-utils")
                return False
            except Exception as e:  # noqa: BLE001
                _log.warning("lecture en échec : %s", e)
                return True
            finally:
                self._proc = None

            if code == 0:
                # Une lecture réussie ne laissait AUCUNE trace, et l'on ne
                # pouvait donc pas distinguer « ça a joué mais personne
                # n'écoutait » de « ça n'a jamais joué ». Une ligne suffit.
                _log.info("lu sur %s : %s (%.1f s)", self.peripherique,
                          os.path.basename(chemin), time.time() - t0)
                return True

            detail = (err or b"").decode(errors="replace").strip()
            if "busy" in detail.lower() and essai < self._ESSAIS_SI_OCCUPE:
                _log.warning("carte %s occupée — nouvel essai (%d/%d)",
                             self.peripherique, essai, self._ESSAIS_SI_OCCUPE)
                time.sleep(self._ATTENTE_REESSAI_S)
                continue
            _log.warning("aplay a rendu %d sur %s — %s", code, self.peripherique,
                         detail.splitlines()[-1][:120] if detail else "sans message")
            return True


def bip(frequence: int = 880, duree_ms: int = 90) -> None:
    """Retour sonore court — l'usager doit savoir qu'un appui a été pris.

    Sans lui, un bouton dont l'enregistrement n'a pas démarré est indiscernable
    d'un bouton qui fonctionne. Généré à la volée : aucun fichier à embarquer.
    """
    import math
    import struct
    import wave
    chemin = os.path.join(tempfile.gettempdir(), f"bip_{frequence}_{duree_ms}.wav")
    if not os.path.exists(chemin):
        n = int(TAUX * duree_ms / 1000)
        with wave.open(chemin, "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(TAUX)
            trames = b"".join(
                struct.pack("<h", int(16000 * math.sin(2 * math.pi * frequence * i / TAUX)
                                      # fondu de 5 ms aux deux bouts : un carré
                                      # net produit un claquement désagréable
                                      * min(1.0, i / (TAUX * 0.005),
                                            (n - i) / (TAUX * 0.005))))
                for i in range(n))
            w.writeframes(trames)
    try:
        subprocess.Popen(["aplay", "-D", reglages.AUDIO_SORTIE, "-q", chemin],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        pass
