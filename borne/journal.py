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

# Teintes stables : un composant garde SA couleur d'un bout à l'autre. Palette
# 256 couleurs dans les tons moyens, lisible sur fond sombre comme sur fond
# clair — ce qu'on ne peut pas dire des huit couleurs de base.
_PALETTE = (72, 79, 109, 110, 140, 143, 173, 175, 108, 67, 138, 180)

# Le niveau se lit à la couleur : un glyphe suffit, et la colonne du message y
# gagne la largeur d'un « WARNING » aligné.
_GLYPHES = {
    "DEBUG":   ("·", "\033[38;5;242m"),
    "INFO":    ("│", "\033[38;5;245m"),
    "WARNING": ("▲", "\033[33m"),
    "ERROR":   ("✖", "\033[31m"),
    "CRITICAL": ("✖", "\033[1;37;41m"),
}
_GRIS = "\033[38;5;240m"
_RESET = "\033[0m"

# Repère visuel par composant : sur une borne, on cherche « le micro a-t-il
# capté ? » plutôt qu'une ligne précise, et l'œil va au symbole avant le mot.
# Uniquement des glyphes de largeur NEUTRE au sens d'Unicode. Un emoji occupe
# deux colonnes et décale la ligne ; un caractère de largeur « ambiguë »
# (♪, ▣) s'affiche étroit ici mais large dans un terminal en locale asiatique.
# Une colonne qui saute d'un cran selon le composant annule tout le bénéfice de
# l'alignement — et ne se voit qu'une fois le projet livré ailleurs.
_SIGNES = {
    "boutons": "◉", "audio": "⇅", "client": "⇄", "borne": "⏣", "ecran": "⊡",
}


def _teinte(texte: str) -> str:
    return f"\033[38;5;{_PALETTE[sum(map(ord, texte)) % len(_PALETTE)]}m"


def banniere(lignes: list[tuple[str, str]], couleur: bool = None) -> str:
    """Encadré de démarrage — ce qu'un technicien regarde en premier sur place."""
    if couleur is None:
        couleur = sys.stderr.isatty()
    titre = "Borne TontumaBot"
    largeur = max(len(titre), max((len(c) + len(str(v)) + 4 for c, v in lignes), default=0)) + 4
    A = "\033[38;5;79m" if couleur else ""
    T = "\033[1m" if couleur else ""
    C = "\033[38;5;245m" if couleur else ""
    Z = _RESET if couleur else ""
    out = [f"{A}  ╭{'─' * largeur}╮{Z}",
           f"{A}  │{Z}  {T}{titre}{Z}{' ' * (largeur - len(titre) - 2)}{A}│{Z}",
           f"{A}  ╰{'─' * largeur}╯{Z}"]
    for cle, valeur in lignes:
        out.append(f"     {C}{cle:<11}{Z}{valeur}")
    return "\n".join(out)


class _Format(logging.Formatter):
    """Deux rendus pour un même enregistrement.

    Au terminal : teinté, glyphes, horodatage estompé — l'œil va au message.
    Au fichier : la même ligne sans un seul code d'échappement. Le journal d'une
    borne se relit des semaines plus tard, au `grep`, sur une carte SD.
    """

    def __init__(self, couleur: bool):
        super().__init__(datefmt="%H:%M:%S")
        self.couleur = couleur

    def format(self, record: logging.LogRecord) -> str:
        heure = self.formatTime(record, self.datefmt) + f".{int(record.msecs):03d}"
        message = record.getMessage()

        if not self.couleur:
            ligne = f"{heure}  {record.levelname:<7} {record.name:<10} {message}"
            if record.exc_info:
                ligne += "\n" + self.formatException(record.exc_info)
            return ligne

        glyphe, teinte_niveau = _GLYPHES.get(record.levelname, ("│", ""))
        signe = _SIGNES.get(record.name, " ")
        corps = (f"{teinte_niveau}{message}{_RESET}"
                 if record.levelname in ("WARNING", "ERROR", "CRITICAL") else message)
        ligne = (f"{_GRIS}{heure}{_RESET} "
                 f"{teinte_niveau}{glyphe}{_RESET} "
                 f"{_teinte(record.name)}{signe} {record.name:<9}{_RESET} {corps}")
        if record.exc_info:
            ligne += f"\n{_GRIS}" + self.formatException(record.exc_info) + _RESET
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
