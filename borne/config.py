"""Configuration de la borne, chargée depuis .env.

Une borne est installée par un technicien, pas par un développeur : tout ce qui
change d'une structure à l'autre — l'organisation, l'adresse du serveur, les
numéros de broche — se règle ici, sans toucher au code.
"""
import os
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
ENV = RACINE / ".env"


def _charger_env() -> None:
    """Lit .env sans dépendance externe.

    Le commentaire de fin de ligne est retiré : `.env.example` en est rempli, et
    `cp .env.example .env` produirait sinon des valeurs comme
    « 17 # broche 11 » là où le code attend un entier.
    """
    if not ENV.exists():
        return
    for ligne in ENV.read_text(encoding="utf-8").splitlines():
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#") or "=" not in ligne:
            continue
        cle, _, brut = ligne.partition("=")
        brut = brut.strip()
        if brut[:1] in ("'", '"'):
            fin = brut.find(brut[0], 1)
            valeur = brut[1:fin] if fin > 0 else brut[1:]
        else:
            # Un « # » ne démarre un commentaire que précédé d'une espace : une
            # clé d'API peut en contenir un.
            valeur = brut.split(" #", 1)[0].strip()
        os.environ.setdefault(cle.strip(), valeur)


_charger_env()


def _bool(cle: str, defaut: bool) -> bool:
    return os.getenv(cle, str(defaut)).strip().lower() in ("1", "true", "oui", "yes", "on")


class Reglages:
    # ── Identité de la borne ──────────────────────────────────────────────
    # La borne est installée DANS une structure : son organisation est connue
    # au provisionnement, l'usager n'a jamais à la choisir. C'est le cas le plus
    # simple du routage décrit dans ROUTAGE_ORGANISATION.md.
    ORGANIZATION_ID = os.getenv("ORGANIZATION_ID", "")
    BORNE_NOM       = os.getenv("BORNE_NOM", "borne-1")

    # ── Serveur ───────────────────────────────────────────────────────────
    # « backend » : la borne parle au backend Spring Boot, qui gère
    #               l'organisation, les sessions et relaie vers l'IA. C'est
    #               l'architecture cible — le service IA n'est jamais exposé.
    # « ia »      : la borne parle directement au service IA. Pour le
    #               développement et les essais sur table uniquement.
    MODE            = os.getenv("MODE", "backend").strip().lower()
    BACKEND_URL     = os.getenv("BACKEND_URL", "http://192.168.2.119:8080")
    IA_URL          = os.getenv("IA_URL", "http://192.168.2.108:8008")

    # Une réponse vocale monte à 120 s côté IA : on borne l'inactivité ENTRE
    # deux événements du flux, jamais la durée totale.
    TIMEOUT_CONNEXION = int(os.getenv("TIMEOUT_CONNEXION", "5"))
    TIMEOUT_INACTIVITE = int(os.getenv("TIMEOUT_INACTIVITE", "180"))

    # ── Boutons (numérotation BCM, pas les numéros de broche) ─────────────
    GPIO_BOUTON_WOLOF    = int(os.getenv("GPIO_BOUTON_WOLOF", "17"))
    GPIO_BOUTON_FRANCAIS = int(os.getenv("GPIO_BOUTON_FRANCAIS", "27"))
    GPIO_BOUTON_MARCHE   = int(os.getenv("GPIO_BOUTON_MARCHE", "22"))

    GPIO_LED_WOLOF       = int(os.getenv("GPIO_LED_WOLOF", "23"))
    GPIO_LED_FRANCAIS    = int(os.getenv("GPIO_LED_FRANCAIS", "24"))
    GPIO_LED_MARCHE      = int(os.getenv("GPIO_LED_MARCHE", "25"))

    # Un bouton mécanique rebondit : un appui produit plusieurs fronts en
    # quelques millisecondes. Sans anti-rebond, une pression démarre et arrête
    # l'enregistrement dans la foulée.
    ANTIREBOND_MS        = int(os.getenv("ANTIREBOND_MS", "80"))

    # Faux boutons au clavier quand aucun GPIO n'est disponible (développement
    # sur un poste de bureau) : touches 1, 2, 0.
    GPIO_SIMULE          = _bool("GPIO_SIMULE", False)

    # ── Capteur de présence (détection d'approche) ─────────────────────────
    # Permet à la borne de s'allumer seule quand un usager s'approche, sans
    # qu'il cherche le bouton MARCHE. Câblage et pont diviseur : MATERIEL.md §6.
    CAPTEUR_ACTIF        = _bool("CAPTEUR_ACTIF", True)
    GPIO_CAPTEUR_TRIG    = int(os.getenv("GPIO_CAPTEUR_TRIG", "5"))
    GPIO_CAPTEUR_ECHO    = int(os.getenv("GPIO_CAPTEUR_ECHO", "6"))
    # En dessous de cette distance, on considère qu'un usager s'approche.
    SEUIL_DISTANCE_CM    = int(os.getenv("SEUIL_DISTANCE_CM", "60"))

    # Message d'accueil joué à l'allumage, wolof puis français. Chemin absent
    # ou fichier manquant : ignoré silencieusement (avertissement au journal),
    # la borne ne bloque jamais l'allumage pour un MP3 manquant.
    AUDIO_BIENVENUE_WOLOF    = os.getenv("AUDIO_BIENVENUE_WOLOF",
                                          str(RACINE / "audio" / "bienvenue_wolof.wav"))
    AUDIO_BIENVENUE_FRANCAIS = os.getenv("AUDIO_BIENVENUE_FRANCAIS",
                                          str(RACINE / "audio" / "bienvenue_francais.wav"))

    # ── Audio ─────────────────────────────────────────────────────────────
    # Noms ALSA. « default » suit le réglage système ; `aplay -l` et
    # `arecord -l` donnent les noms réels des cartes USB.
    AUDIO_ENTREE   = os.getenv("AUDIO_ENTREE", "default")
    AUDIO_SORTIE   = os.getenv("AUDIO_SORTIE", "default")
    DUREE_MAX_S    = int(os.getenv("DUREE_MAX_S", "20"))

    # ── Session ───────────────────────────────────────────────────────────
    MAX_QUESTIONS  = int(os.getenv("MAX_QUESTIONS", "10"))
    INACTIVITE_S   = int(os.getenv("INACTIVITE_S", "600"))
    # La réponse reste affichée après avoir été dite : l'usager doit avoir le
    # temps de la lire et de la photographier. C'est la seule trace qu'il
    # emporte — il n'y a ni ticket imprimé ni écran tactile pour revenir en
    # arrière.
    AFFICHAGE_REPONSE_S = int(os.getenv("AFFICHAGE_REPONSE_S", "90"))

    # ── Interface locale ──────────────────────────────────────────────────
    HOTE = os.getenv("HOTE", "127.0.0.1")
    PORT = int(os.getenv("PORT", "8080"))

    # ── Journal ───────────────────────────────────────────────────────────
    LOG_LEVEL   = os.getenv("LOG_LEVEL", "INFO")
    LOG_FILE    = os.getenv("LOG_FILE", str(RACINE / "journal" / "borne.log"))
    LOG_COULEUR = os.getenv("LOG_COULEUR", "auto")

    @property
    def base_url(self) -> str:
        return self.BACKEND_URL if self.MODE == "backend" else self.IA_URL


reglages = Reglages()
