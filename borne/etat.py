"""Machine à états de la borne.

           marche (bouton)
    ÉTEINTE ──ou approche (capteur)──▶ REPOS ──maintien WO/FR──▶ ÉCOUTE
                          ▲                          │ relâchement
                          │                          ▼
                       AFFICHE ◀──fin de voix── RÉPONSE ◀── TRAITEMENT

Trois boutons, un micro, un capteur de présence, et un écran qu'on ne peut pas
toucher : toute l'interaction tient là-dedans. Les décisions qui comptent :

**On parle en maintenant le bouton.** Pas de bascule, pas de détection de
silence. Dans un hall, c'est le seul geste sans ambiguïté : l'usager voit quand
la borne écoute, et rien ne continue à enregistrer parce qu'il a oublié
d'appuyer une seconde fois.

**L'allumage n'attend pas forcément un geste.** Le capteur de présence
(`capteur.py`) et le bouton MARCHE mènent tous les deux à `allumer()`, qui joue
le même accueil (wolof puis français) avant d'attendre WO ou FR. Le capteur
n'agit que si la borne est ÉTEINTE — il n'interrompt jamais un échange en
cours parce que quelqu'un est passé devant (voir `_approche`).

**La réponse reste affichée après avoir été dite.** Il n'y a ni ticket imprimé
ni écran tactile pour revenir en arrière : l'écran est la seule chose que
l'usager emporte, en la photographiant. Elle reste donc lisible
`AFFICHAGE_REPONSE_S` secondes, et tout appui la fait disparaître plus tôt.

**La borne n'écoute jamais pendant qu'elle parle.** Micro et haut-parleur sont
sur la même façade : s'écouter soi-même donne du larsen et des transcriptions
absurdes.
"""
import os
import threading
import time
from typing import Callable, Optional

from . import audio
from .boutons import Boutons, FRANCAIS, MARCHE, WOLOF
from .capteur import CapteurPresence
from .client import Serveur
from .config import reglages
from .journal import journal

_log = journal("borne")

ETEINTE, REPOS, ECOUTE, TRAITEMENT, REPONSE = "eteinte", "repos", "ecoute", "traitement", "reponse"

LANGUES = {
    WOLOF:    {"code": "wo", "nom": "wolof",    "invite": "Waxal ci wolof…"},
    FRANCAIS: {"code": "fr", "nom": "français", "invite": "Parlez en français…"},
}

# Un frôlement n'est pas une question : en dessous, on ignore l'appui plutôt que
# d'envoyer un souffle au serveur et de rendre une réponse au hasard.
APPUI_MINIMAL_S = 0.35


class Borne:
    def __init__(self, sur_changement: Optional[Callable[[dict], None]] = None):
        self.sur_changement = sur_changement
        self.etat = ETEINTE
        self.langue = WOLOF
        self.question_texte = ""
        self.reponse_texte = ""
        self.qr_code = ""
        self.message = ""
        self.questions_posees = 0
        self.erreur = ""

        self.serveur = Serveur()
        self.enregistreur = audio.Enregistreur()
        self.lecteur = audio.Lecteur()
        self._verrou_bouton_audio = threading.Lock()
        self._bouton_ecoute: Optional[str] = None
        self._minuteur_ecoute: Optional[threading.Timer] = None
        self.boutons = Boutons(sur_appui=self._appui, sur_relache=self._relache)
        self.capteur = CapteurPresence(sur_approche=self._approche)

        self._verrou = threading.Lock()
        self._fil: Optional[threading.Thread] = None
        # Numéro de l'échange en cours. Un drapeau booléen ne suffirait pas :
        # il est partagé, et le nouvel échange le remettrait à zéro pendant
        # que l'ancien tourne encore — celui-ci se croirait de nouveau
        # légitime et reprendrait la main sur l'écran. Chaque échange retient
        # donc SON numéro et n'agit que tant qu'il est encore le courant.
        self._generation = 0
        self._minuteur: Optional[threading.Timer] = None
        self._derniere_activite = time.monotonic()
        self._surveillance = threading.Thread(target=self._surveiller, daemon=True)
        self._surveillance.start()

    # ── Publication de l'état vers l'écran ────────────────────────────────

    def instantane(self) -> dict:
        return {
            "etat":      self.etat,
            "langue":    self.langue,
            "langue_nom": LANGUES[self.langue]["nom"],
            "invite":    LANGUES[self.langue]["invite"],
            "question":  self.question_texte,
            "reponse":   self.reponse_texte,
            "qr_code":   self.qr_code,
            "message":   self.message,
            "erreur":    self.erreur,
            "questions": self.questions_posees,
            "max_questions": reglages.MAX_QUESTIONS,
            "organisation": reglages.ORGANIZATION_ID,
        }

    def _publier(self) -> None:
        if self.sur_changement:
            try:
                self.sur_changement(self.instantane())
            except Exception:  # noqa: BLE001
                _log.exception("publication de l'état en échec")

    def _aller(self, etat: str, message: str = "") -> None:
        self.etat = etat
        self.message = message
        self._derniere_activite = time.monotonic()
        _log.info("état → %s%s", etat, f" ({message})" if message else "")
        self._publier()

    # ── Boutons ───────────────────────────────────────────────────────────

    def _appui(self, nom: str) -> None:
        self._derniere_activite = time.monotonic()

        if nom == MARCHE:
            if self.etat == ETEINTE:
                self.allumer()
            elif self.lecteur.parle:
                # Couper la parole est le geste le plus demandé sur une borne :
                # l'usager a entendu ce qu'il voulait et veut enchaîner.
                self._couper_parole()
            elif self._echange_en_cours():
                # La réponse s'affiche bien avant d'être dite : la synthèse
                # prend une vingtaine de secondes. Pendant cette fenêtre rien
                # ne joue encore, donc `lecteur.parle` est faux — et l'appui
                # tombait dans le `else`, qui ÉTEINT la borne. L'usager croyait
                # couper une parole ou relancer ; il coupait la borne.
                # Relevé le 21/09/2026 : réponse affichée à 14:16:44, borne
                # éteinte à 14:17:18, audio jamais joué.
                self._interrompre()
            else:
                self.eteindre()
            return

        if nom in (WOLOF, FRANCAIS):
            with self._verrou_bouton_audio:
                if self.etat == ETEINTE:
                    self.allumer()
                    return
                if self.etat in (TRAITEMENT,):
                    return                      # une question est déjà en route
                if self.etat == ECOUTE:
                    return                      # un seul bouton possède la capture
                if self.lecteur.parle:
                    self._couper_parole()
                elif self._echange_en_cours():
                    # Même fenêtre que ci-dessus : sans ça, la réponse précédente
                    # se mettrait à parler par-dessus la nouvelle question.
                    self._interrompre()
                self._commencer_ecoute(nom)

    def _relache(self, nom: str, duree: float) -> None:
        if nom in (WOLOF, FRANCAIS):
            with self._verrou_bouton_audio:
                if nom == self._bouton_ecoute and self.etat == ECOUTE:
                    self._terminer_ecoute(nom, duree)

    # ── Écoute ────────────────────────────────────────────────────────────

    def _commencer_ecoute(self, nom: str) -> None:
        self.langue = nom
        self.erreur = ""
        self.question_texte = ""
        self.reponse_texte = ""
        self.qr_code = ""
        if not self.enregistreur.demarrer():
            self._bouton_ecoute = None
            self.erreur = "Microphone indisponible. Vérifiez le micro et AUDIO_ENTREE."
            self._aller(REPOS)
            return
        self._bouton_ecoute = nom
        audio.bip(880, 80)
        self.boutons.voyant(nom, True)
        self._aller(ECOUTE, LANGUES[nom]["invite"])
        self._minuteur_ecoute = threading.Timer(
            reglages.DUREE_MAX_S, self._limite_ecoute, args=(nom,))
        self._minuteur_ecoute.daemon = True
        self._minuteur_ecoute.start()

    def _terminer_ecoute(self, nom: str, duree: float) -> None:
        self._bouton_ecoute = None
        if self._minuteur_ecoute:
            self._minuteur_ecoute.cancel()
            self._minuteur_ecoute = None
        self.boutons.voyant(nom, False)
        chemin = self.enregistreur.arreter()

        if duree < APPUI_MINIMAL_S or chemin is None:
            audio.bip(330, 120)
            self.erreur = ("Microphone indisponible. Vérifiez le micro et AUDIO_ENTREE."
                           if chemin is None else
                           "Maintenez le bouton pendant que vous parlez.")
            self._aller(REPOS)
            return

        audio.bip(660, 70)
        self._aller(TRAITEMENT, "Question envoyée…")
        langue = LANGUES[nom]["code"]
        self._fil = threading.Thread(target=self._traiter, args=(chemin, langue), daemon=True)
        self._fil.start()

    def _limite_ecoute(self, nom: str) -> None:
        with self._verrou_bouton_audio:
            if self._bouton_ecoute == nom and self.etat == ECOUTE:
                _log.warning("durée maximale d'écoute atteinte (%d s)", reglages.DUREE_MAX_S)
                self._terminer_ecoute(nom, reglages.DUREE_MAX_S)

    # ── Échange avec le serveur ───────────────────────────────────────────

    def _traiter(self, chemin_wav: str, langue: str) -> None:
        morceaux = 0
        self._generation += 1
        generation = self._generation
        try:
            for nom, donnees in self.serveur.demander_audio(chemin_wav, langue):
                if generation != self._generation:
                    # On ne sort pas de la boucle : le flux doit être consommé
                    # jusqu'au bout pour que la connexion se ferme proprement.
                    # On cesse simplement d'agir.
                    continue

                if nom == "etape":
                    etape = donnees.get("step", "")
                    if etape == "start" and donnees.get("question"):
                        self.question_texte = donnees["question"]
                        # La transcription au journal : sans elle, une réponse
                        # à côté de la plaque est indébogable à distance — on
                        # ne sait pas si c'est le micro, le STT ou le RAG.
                        # (Ajoutée directement sur la borne le 18/09, reprise
                        # ici pour qu'un déploiement ne l'efface plus.)
                        _log.info("transcription (%s) : %s", langue, self.question_texte)
                        self._publier()
                    elif etape == "alerte_langue":
                        # Rien n'est corrigé en amont : la transcription est
                        # déjà faite. On le dit à l'usager, sans quoi la réponse
                        # va lui paraître absurde sans raison.
                        _log.info("alerte_langue brute : %s", donnees)
                        self.erreur = ("Vous avez parlé en "
                                       f"{donnees.get('detectee', '?')} mais le bouton "
                                       f"{donnees.get('declaree', '?')} était pressé.")
                        self._publier()
                    else:
                        self.message = _libelle(etape)
                        self._publier()

                elif nom == "texte":
                    self.reponse_texte = donnees.get("response", "")
                    self._aller(REPONSE, "")

                elif nom == "morceau":
                    morceaux += 1
                    self.lecteur.enfiler(donnees["chemin"])

                elif nom == "resultat":
                    self.reponse_texte = donnees.get("response") or self.reponse_texte
                    self.qr_code = donnees.get("qr_code") or ""
                    if not morceaux and donnees.get("audio_url"):
                        fichier = self.serveur._telecharger(donnees["audio_url"])
                        if fichier:
                            self.lecteur.enfiler(fichier)
                    self._publier()

                elif nom == "erreur":
                    self.erreur = donnees.get("message", "Une erreur est survenue.")
                    _log.error("erreur du serveur : %s", self.erreur)

        except Exception as e:  # noqa: BLE001
            _log.exception("échange en échec")
            self.erreur = "Le service est momentanément indisponible."
        finally:
            audio.Enregistreur._supprimer(chemin_wav)

        self.lecteur.terminer()
        if generation != self._generation:
            # L'usager est passé à autre chose — peut-être déjà en train de
            # poser la question suivante. Ne rien réafficher, ne rien attendre.
            _log.info("échange abandonné — réponse non affichée")
            return

        self.questions_posees += 1
        self._aller(REPONSE, "")
        # On attend la fin de la parole AVANT de lancer le compte à rebours
        # d'affichage : sinon la réponse disparaîtrait pendant qu'elle est dite.
        self.lecteur.attendre(timeout=180)
        self._programmer_effacement()

        if self.questions_posees >= reglages.MAX_QUESTIONS:
            _log.info("limite de %d questions atteinte", reglages.MAX_QUESTIONS)
            self.message = "Merci. La borne va se libérer."
            self._publier()
            threading.Timer(8.0, self.eteindre).start()

    # ── Affichage et extinction ───────────────────────────────────────────

    def _programmer_effacement(self) -> None:
        if self._minuteur:
            self._minuteur.cancel()
        self._minuteur = threading.Timer(reglages.AFFICHAGE_REPONSE_S, self._effacer)
        self._minuteur.daemon = True
        self._minuteur.start()

    def _effacer(self) -> None:
        if self.etat == REPONSE:
            self.reponse_texte = ""
            self.qr_code = ""
            self.question_texte = ""
            self._aller(REPOS)

    def _couper_parole(self) -> None:
        self.lecteur.couper()
        self._publier()

    def _echange_en_cours(self) -> bool:
        """Une réponse est-elle encore en train d'arriver du serveur ?

        L'état ne suffit pas à le dire : la borne passe en REPONSE dès que le
        TEXTE arrive, alors que la synthèse continue une vingtaine de secondes.
        Le fil d'échange, lui, vit exactement le temps de l'échange.
        """
        return self._fil is not None and self._fil.is_alive()

    def _interrompre(self) -> None:
        """L'usager renonce à une réponse encore en route.

        On ne peut pas arrêter le fil : il dort dans une lecture réseau. Il
        consulte donc le numéro d'échange avant de toucher à l'écran ou au
        son, et la borne revient au repos sans attendre la fin de la synthèse.
        """
        self._generation += 1
        self.lecteur.couper()
        self.reponse_texte = self.question_texte = self.qr_code = ""
        self.message = ""
        _log.info("réponse abandonnée par l'usager")
        self._aller(REPOS, "")

    # ── Présence ──────────────────────────────────────────────────────────

    def _approche(self) -> None:
        """Le capteur ultrason signale un usager sous le seuil de distance.

        Appelé depuis le fil de mesure de gpiozero, jamais celui de la borne :
        on ne touche à l'état que si elle est bien éteinte, pour ne pas
        interrompre un échange en cours parce que quelqu'un est passé devant.
        """
        if self.etat == ETEINTE:
            _log.info("présence détectée — allumage automatique")
            self.allumer()

    def allumer(self) -> None:
        self.questions_posees = 0
        self.erreur = ""
        self.boutons.voyant(MARCHE, True)
        audio.bip(990, 70)
        self._aller(REPOS, "Bienvenue…")
        # `nouvelle_session` attend une réponse HTTP (jusqu'à TIMEOUT_CONNEXION,
        # 5 s par défaut) : appelée ici en direct, un backend lent retardait
        # d'autant le bip ET le message de bienvenue. Pour un allumage déclenché
        # par le capteur de présence — censé réagir tout de suite — c'était un
        # décalage bien trop sensible. La session s'ouvre donc en tâche de
        # fond ; si elle n'est pas prête au moment de parler, `_demander_backend`
        # en rouvre une (voir client.py), donc rien n'est perdu.
        threading.Thread(target=self.serveur.nouvelle_session, daemon=True).start()
        threading.Thread(target=self._jouer_bienvenue, daemon=True).start()

    def _jouer_bienvenue(self) -> None:
        """Message d'accueil wolof puis français, joué à chaque allumage.

        Dans un fil séparé : `allumer()` est appelée depuis le rappel GPIO du
        bouton MARCHE ou du capteur de présence, et bloquer ce fil le temps
        des deux messages retarderait la prise en compte du prochain appui.
        Un appui sur WO/FR pendant la lecture la coupe déjà (`lecteur.parle`
        dans `_appui`) : l'usager pressé n'attend pas la fin du message.
        """
        for chemin in (reglages.AUDIO_BIENVENUE_WOLOF, reglages.AUDIO_BIENVENUE_FRANCAIS):
            if not chemin:
                continue
            if not os.path.exists(chemin):
                _log.warning("audio de bienvenue introuvable : %s", chemin)
                continue
            self.lecteur.enfiler(chemin)
        self.lecteur.terminer()
        self.lecteur.attendre(timeout=30)
        if self.etat == REPOS and self.message == "Bienvenue…":
            self.message = ""
            self._publier()

    def eteindre(self) -> None:
        if self._minuteur:
            self._minuteur.cancel()
        self.lecteur.couper()
        self.enregistreur.annuler()
        self.serveur.fermer_session()
        self.boutons.eteindre_tout()
        self.question_texte = self.reponse_texte = self.qr_code = self.erreur = ""
        self.questions_posees = 0
        self._aller(ETEINTE)

    # ── Inactivité ────────────────────────────────────────────────────────

    def _surveiller(self) -> None:
        """Libère la borne quand personne ne s'en sert.

        Une borne publique laissée en session garde l'historique de l'usager
        précédent : la question suivante d'un inconnu serait comprise à la
        lumière de la sienne.
        """
        while True:
            time.sleep(5)
            if self.etat == ETEINTE:
                continue
            if time.monotonic() - self._derniere_activite > reglages.INACTIVITE_S:
                _log.info("inactivité de %d s — extinction", reglages.INACTIVITE_S)
                self.eteindre()

    def fermer(self) -> None:
        self.eteindre()
        self.boutons.fermer()
        self.capteur.fermer()


_LIBELLES = {
    "stt": "Transcription…", "detect": "Analyse de la langue…",
    "translate_in": "Traduction…", "intent": "Compréhension…",
    "retrieval": "Recherche dans les documents…", "llm": "Rédaction de la réponse…",
    "translate_out": "Traduction…", "tts": "Mise en voix…",
}


def _libelle(etape: str) -> str:
    return _LIBELLES.get(etape, "")
