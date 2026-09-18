"""Serveur local : sert l'écran et lui pousse l'état en SSE.

Chromium en mode kiosque affiche une page servie ici ; ce module lui envoie
l'état de la borne au fil de l'eau. Le navigateur n'a AUCUNE logique : ni
micro, ni boutons, ni appel au serveur distant. Il affiche, c'est tout.

Pourquoi ce partage
-------------------
Les boutons sont sur le GPIO, donc côté Python. Y mettre aussi l'audio évite
d'avoir à négocier l'autorisation microphone de Chromium au démarrage d'une
borne sans clavier ni souris — un réglage qui casse à chaque mise à jour du
navigateur. Le navigateur ne fait plus que ce qu'il fait bien : du rendu.

Rien de plus que la bibliothèque standard : sur une borne installée par un
technicien, chaque dépendance est une panne possible à l'installation.
"""
import json
import mimetypes
import os
import queue
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

from .config import RACINE, reglages
from .journal import journal

_log = journal("ecran")

INTERFACE = RACINE / "interface"


class _Diffusion:
    """Garde les écrans connectés et leur pousse chaque changement d'état."""

    def __init__(self):
        self._abonnes: list[queue.Queue] = []
        self._verrou = threading.Lock()
        self._dernier: dict = {}

    def abonner(self) -> queue.Queue:
        f: queue.Queue = queue.Queue(maxsize=32)
        with self._verrou:
            self._abonnes.append(f)
        if self._dernier:
            f.put(self._dernier)       # l'écran qui arrive voit l'état courant
        return f

    def desabonner(self, f: queue.Queue) -> None:
        with self._verrou:
            if f in self._abonnes:
                self._abonnes.remove(f)

    def publier(self, etat: dict) -> None:
        self._dernier = etat
        with self._verrou:
            abonnes = list(self._abonnes)
        for f in abonnes:
            try:
                f.put_nowait(etat)
            except queue.Full:
                # Un écran qui ne suit pas ne doit pas bloquer la borne :
                # il rattrapera au prochain état.
                pass


diffusion = _Diffusion()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    borne = None                        # renseigné par demarrer()

    def log_message(self, *a):          # le journal du projet suffit
        pass

    def do_GET(self):  # noqa: N802
        chemin = self.path.split("?", 1)[0]
        if chemin == "/etat":
            return self._flux_etat()
        if chemin in ("/", "/index.html"):
            return self._fichier("index.html")
        if chemin == "/sante":
            return self._json({"ok": True, "etat": self.borne.etat if self.borne else "?"})
        return self._fichier(chemin.lstrip("/"))

    # ── Flux d'état ───────────────────────────────────────────────────────

    def _flux_etat(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        f = diffusion.abonner()
        try:
            while True:
                try:
                    etat = f.get(timeout=15)
                    bloc = f"event: etat\ndata: {json.dumps(etat, ensure_ascii=False)}\n\n"
                except queue.Empty:
                    # Commentaire SSE : garde la connexion ouverte à travers
                    # les coupures de veille réseau du Pi.
                    bloc = ": ping\n\n"
                self.wfile.write(bloc.encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            diffusion.desabonner(f)

    # ── Fichiers ──────────────────────────────────────────────────────────

    def _fichier(self, relatif: str) -> None:
        # Toujours résoudre puis vérifier l'appartenance au dossier : sans ça,
        # « ../../.env » sort l'interface et livre la configuration.
        cible = (INTERFACE / relatif).resolve()
        if not str(cible).startswith(str(INTERFACE.resolve())) or not cible.is_file():
            self.send_error(404)
            return
        contenu = cible.read_bytes()
        type_mime = mimetypes.guess_type(cible.name)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", type_mime)
        self.send_header("Content-Length", str(len(contenu)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(contenu)

    def _json(self, objet: dict) -> None:
        corps = json.dumps(objet, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)


def demarrer(borne) -> ThreadingHTTPServer:
    _Handler.borne = borne
    serveur = ThreadingHTTPServer((reglages.HOTE, reglages.PORT), _Handler)
    serveur.daemon_threads = True
    fil = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil.start()
    _log.info("écran servi sur http://%s:%d", reglages.HOTE, reglages.PORT)
    return serveur
