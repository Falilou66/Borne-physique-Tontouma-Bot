"""Dialogue avec le serveur — envoi de la question, lecture du flux SSE.

Deux modes, réglés par MODE dans .env :

  « backend » — la borne parle au backend Spring Boot, qui détient
      l'organisation, les sessions et relaie vers l'IA. C'est l'architecture
      cible : le service IA n'est jamais exposé, y compris sur le réseau local
      d'une mairie où une borne est un point d'entrée physique.

  « ia » — la borne parle directement au service IA. Pour les essais sur table,
      quand le backend n'est pas là.

Le découpage du flux n'est pas négociable
-----------------------------------------
Un événement SSE peut arriver coupé en deux lectures réseau. On découpe sur
« \\n\\n » en CONSERVANT le fragment incomplet pour la lecture suivante. Un
découpage naïf marche en essai sur table, puis perd des événements sur un
réseau réel — c'est-à-dire en production, sur une réponse longue.
"""
import json
import os
import tempfile
import uuid
from typing import Callable, Iterator, Optional

import requests

from .config import reglages
from .journal import journal

_log = journal("client")

# Événement normalisé, quel que soit le mode :
#   ("etape",    {step, ...})        progression
#   ("texte",    {response, ...})    le texte de la réponse, AVANT l'audio
#   ("morceau",  {index, total, chemin})  un morceau audio téléchargé
#   ("resultat", {...})              la réponse complète
#   ("erreur",   {message})
#   ("fin",      {})


class Serveur:
    def __init__(self):
        self.base = reglages.base_url.rstrip("/")
        self.mode = reglages.MODE
        self.session_id: Optional[str] = None
        self._http = requests.Session()

    # ── État du service ───────────────────────────────────────────────────

    def sante(self) -> dict:
        """Le serveur répond-il ? Appelé au démarrage et pendant les inactivités."""
        url = f"{self.base}/health" if self.mode == "ia" else f"{self.base}/actuator/health"
        try:
            r = self._http.get(url, timeout=reglages.TIMEOUT_CONNEXION)
            return {"joignable": r.status_code == 200, "detail": r.json()}
        except Exception as e:  # noqa: BLE001
            return {"joignable": False, "detail": str(e)[:200]}

    # ── Session ───────────────────────────────────────────────────────────

    def nouvelle_session(self) -> str:
        """Ouvre une conversation. Une session = une organisation, toujours.

        Sur une borne la question ne se pose pas : elle est installée DANS une
        structure, son organisation est connue au provisionnement et l'usager
        n'a jamais à la choisir.
        """
        if self.mode == "ia":
            self.session_id = str(uuid.uuid4())
            return self.session_id
        try:
            r = self._http.post(
                f"{self.base}/api/v1/public/conversations",
                json={"organizationId": reglages.ORGANIZATION_ID, "language": "fr"},
                timeout=reglages.TIMEOUT_CONNEXION)
            r.raise_for_status()
            self.session_id = r.json().get("id")
        except Exception as e:  # noqa: BLE001
            _log.error("ouverture de conversation en échec : %s", e)
            self.session_id = None
        return self.session_id

    def fermer_session(self) -> None:
        self.session_id = None

    # ── Question vocale ───────────────────────────────────────────────────

    def demander_audio(self, chemin_wav: str, langue: str) -> Iterator[tuple[str, dict]]:
        """Envoie l'enregistrement et rend les événements au fil de l'eau."""
        if self.mode == "ia":
            yield from self._demander_ia(chemin_wav, langue)
        else:
            yield from self._demander_backend(chemin_wav, langue)

    def _demander_ia(self, chemin_wav: str, langue: str) -> Iterator[tuple[str, dict]]:
        champs = {
            "lang": langue,
            "tts": "true",
            "organization_id": reglages.ORGANIZATION_ID,
        }
        if self.session_id:
            champs["session_id"] = self.session_id
        try:
            with open(chemin_wav, "rb") as f:
                r = self._http.post(
                    f"{self.base}/ask/audio",
                    files={"file": ("question.wav", f, "audio/wav")},
                    data=champs, stream=True,
                    # Connexion courte, inactivité longue : une réponse vocale
                    # monte à 120 s côté serveur, mais un silence de 3 minutes
                    # entre deux événements est bien une panne.
                    timeout=(reglages.TIMEOUT_CONNEXION, reglages.TIMEOUT_INACTIVITE))
                if r.status_code != 200:
                    yield "erreur", {"message": f"serveur : HTTP {r.status_code}"}
                    yield "fin", {}
                    return
                yield from self._lire_sse(r)
        except requests.Timeout:
            yield "erreur", {"message": "le serveur ne répond plus"}
            yield "fin", {}
        except Exception as e:  # noqa: BLE001
            _log.error("appel /ask/audio en échec : %s", e)
            yield "erreur", {"message": "serveur injoignable"}
            yield "fin", {}

    def _demander_backend(self, chemin_wav: str, langue: str) -> Iterator[tuple[str, dict]]:
        """Voie backend — contrat vérifié sur leur OpenAPI le 21/09/2026.

        `lang` et `tts` sont des paramètres de REQUÊTE, pas des champs de
        formulaire. Leur `/v3/api-docs` est formel :

            POST /api/v1/public/conversations/{id}/messages/audio
              lang  in=query
              tts   in=query
              body  file

        Cette méthode envoyait `data={"language": langue}` — faux deux fois,
        sur le nom et sur l'emplacement. Le motif venait de `_demander_ia`,
        où il est juste : notre `/ask/audio` accepte bien un champ de
        formulaire. Recopié ici, il rendait la langue invisible au backend,
        qui retombait sur le français.

        Ça ne se voyait pas comme une panne. La borne affichait « Waxal ci
        wolof… », l'usager parlait wolof, et Whisper-français transcrivait ce
        wolof en bouillie — « Je veux que tu me laisses », « pour », « et ».
        On accusait le micro. Mesuré sur la borne le 21/09 à 11:48.

        Les noms d'événements SSE suivis plus bas viennent, eux, de leur
        documentation écrite et restent à confirmer contre le service réel.
        """
        if not self.session_id:
            self.nouvelle_session()
        if not self.session_id:
            yield "erreur", {"message": "impossible d'ouvrir une conversation"}
            yield "fin", {}
            return
        url = f"{self.base}/api/v1/public/conversations/{self.session_id}/messages/audio"
        try:
            with open(chemin_wav, "rb") as f:
                r = self._http.post(
                    url,
                    params={"lang": langue, "tts": True},
                    files={"file": ("question.wav", f, "audio/wav")},
                    stream=True,
                    timeout=(reglages.TIMEOUT_CONNEXION, reglages.TIMEOUT_INACTIVITE))
                if r.status_code != 200:
                    yield "erreur", {"message": f"backend : HTTP {r.status_code}"}
                    yield "fin", {}
                    return
                yield from self._lire_sse(r, backend=True)
        except Exception as e:  # noqa: BLE001
            _log.error("appel backend en échec : %s", e)
            yield "erreur", {"message": "backend injoignable"}
            yield "fin", {}

    # ── Lecture du flux ───────────────────────────────────────────────────

    def _lire_sse(self, reponse, backend: bool = False) -> Iterator[tuple[str, dict]]:
        tampon = ""
        for paquet in reponse.iter_content(chunk_size=1024, decode_unicode=False):
            if not paquet:
                continue
            tampon += paquet.decode("utf-8", errors="replace")
            blocs = tampon.split("\n\n")
            tampon = blocs.pop()          # fragment incomplet gardé pour la suite
            for bloc in blocs:
                for evt in self._traduire(bloc, backend):
                    yield evt
        for bloc in tampon.split("\n\n"):
            for evt in self._traduire(bloc, backend):
                yield evt

    def _traduire(self, bloc: str, backend: bool) -> Iterator[tuple[str, dict]]:
        bloc = bloc.strip()
        if not bloc:
            return
        nom, donnees = None, {}
        for ligne in bloc.splitlines():
            if ligne.startswith("event:"):
                nom = ligne.split(":", 1)[1].strip()
            elif ligne.startswith("data:"):
                brut = ligne.split(":", 1)[1].strip()
                try:
                    donnees = json.loads(brut) if brut else {}
                except json.JSONDecodeError:
                    donnees = {"texte": brut}
        if nom is None:
            return

        if nom in ("done", "fin"):
            yield "fin", donnees
        elif nom in ("error", "erreur"):
            yield "erreur", donnees
        elif nom == "result":
            yield "resultat", donnees
        elif nom == "status":
            etape = donnees.get("step")
            if etape == "tts":
                # Le texte est disponible ICI, bien avant l'audio. L'écran doit
                # l'afficher tout de suite : sinon la borne parle une minute
                # avant de montrer ce qu'elle dit.
                yield "texte", donnees
            elif etape == "tts_chunk":
                chemin = self._telecharger(donnees.get("audio_url"))
                if chemin:
                    yield "morceau", {"index": donnees.get("index"),
                                      "total": donnees.get("total"), "chemin": chemin}
            else:
                # Toute étape inconnue est ignorable : le serveur peut en
                # ajouter sans que la borne ait à être mise à jour.
                yield "etape", donnees
        elif backend and nom == "message":
            yield "texte", {"response": donnees.get("delta") or donnees.get("content", "")}
        elif backend and nom == "audio-chunk":
            chemin = self._telecharger(donnees.get("url") or donnees.get("audioUrl"))
            if chemin:
                yield "morceau", {"index": donnees.get("index"),
                                  "total": donnees.get("total"), "chemin": chemin}
        elif backend and nom == "language-alert":
            yield "etape", {"step": "alerte_langue", **donnees}
        else:
            yield "etape", {"step": nom, **donnees}

    # ── Fichiers audio ────────────────────────────────────────────────────

    def _telecharger(self, url: Optional[str]) -> Optional[str]:
        """Rapatrie un morceau de synthèse. Les URL rendues sont relatives."""
        if not url:
            return None
        if url.startswith("/"):
            url = self.base + url
        try:
            r = self._http.get(url, timeout=(reglages.TIMEOUT_CONNEXION, 60))
            r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            _log.warning("morceau audio non récupéré (%s) : %s", url, e)
            return None
        fd, chemin = tempfile.mkstemp(prefix="reponse_", suffix=".wav")
        with os.fdopen(fd, "wb") as f:
            f.write(r.content)
        return chemin
