"""Journalisation — même format que le service IA, pour que les deux traces se lisent ensemble.

    15:42:31.128  INFO   boutons    wolof appuyé (142 ms)
    └ heure à la ms      └ composant

Une borne tourne sans personne devant l'écran pendant des heures. Quand un
usager signale « ça n'a pas marché ce matin », ce fichier est la seule chose qui
reste. Il est donc écrit sur disque par défaut, avec rotation — la carte SD d'un
Pi se remplit vite, et une carte pleine corrompt le système de fichiers.
"""
import logging
import logging.handlers
import os
import sys
from pathlib import Path

_NIVEAUX = {"DEBUG": logging.DEBUG, "INFO": logging.INFO,
            "WARNING": logging.WARNING, "ERROR": logging.ERROR}

_COULEURS = {"DEBUG": "\033[2m", "INFO": "", "WARNING": "\033[33m", "ERROR": "\033[31m"}
_RESET = "\033[0m"


class _Format(logging.Formatter):
    def __init__(self, couleur: bool):
        super().__init__(datefmt="%H:%M:%S")
        self.couleur = couleur

    def format(self, record: logging.LogRecord) -> str:
        heure = self.formatTime(record, self.datefmt) + f".{int(record.msecs):03d}"
        niveau = record.levelname
        ligne = f"{heure}  {niveau:<7} {record.name:<10} {record.getMessage()}"
        if record.exc_info:
            ligne += "\n" + self.formatException(record.exc_info)
        if self.couleur and _COULEURS.get(niveau):
            ligne = _COULEURS[niveau] + ligne + _RESET
        return ligne


_configure = False


def configurer(niveau: str = "INFO", fichier: str = "", couleur: str = "auto") -> None:
    global _configure
    if _configure:
        return
    _configure = True

    racine = logging.getLogger()
    racine.setLevel(_NIVEAUX.get(niveau.upper(), logging.INFO))
    for h in list(racine.handlers):
        racine.removeHandler(h)

    en_couleur = couleur == "oui" or (couleur == "auto" and sys.stderr.isatty())
    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(_Format(en_couleur))
    racine.addHandler(console)

    if fichier:
        Path(fichier).parent.mkdir(parents=True, exist_ok=True)
        # Rotation obligatoire : une carte SD pleine ne se contente pas de
        # refuser d'écrire, elle corrompt le système de fichiers au redémarrage.
        disque = logging.handlers.RotatingFileHandler(
            fichier, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
        disque.setFormatter(_Format(False))
        racine.addHandler(disque)

    for bavarde in ("urllib3", "httpx", "httpcore", "websockets", "asyncio", "aiohttp"):
        logging.getLogger(bavarde).setLevel(logging.WARNING)


def journal(composant: str) -> logging.Logger:
    return logging.getLogger(composant)
