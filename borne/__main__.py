"""Point d'entrée de la borne : python -m borne

    python -m borne              démarre la borne
    python -m borne --verifier   contrôle le matériel et le réseau, puis sort
"""
import argparse
import signal
import sys
import threading
import time

from . import audio, serveur as serveur_local
from .boutons import FRANCAIS, MARCHE, WOLOF
from .config import reglages
from .etat import Borne
from .journal import configurer, journal

_log = journal("borne")


def _verifier() -> int:
    """Contrôles d'avant-démarrage. Une borne muette est pire qu'une borne absente."""
    from .client import Serveur
    echecs = []

    def v(nom, ok, detail=""):
        print(f"  {'✓' if ok else '✗'} {nom}" + (f"\n      {detail}" if detail and not ok else ""))
        if not ok:
            echecs.append(nom)

    print("\nMatériel")
    presents, message = audio.outils_presents()
    v("arecord et aplay installés", presents, message)
    v("organisation renseignée", bool(reglages.ORGANIZATION_ID),
      "ORGANIZATION_ID est vide dans .env — la borne ne saura pas quelle base interroger")

    print("\nRéseau")
    s = Serveur()
    sante = s.sante()
    v(f"serveur joignable ({s.base}, mode {s.mode})", sante["joignable"],
      str(sante.get("detail"))[:160])

    print("\nGPIO")
    from .boutons import Boutons
    b = Boutons()
    v("boutons disponibles", b.disponible or reglages.GPIO_SIMULE,
      "gpiozero absent ou broches inaccessibles — voir MATERIEL.md")
    b.fermer()

    print()
    if echecs:
        print(f"\033[31m{len(echecs)} contrôle(s) en échec\033[0m\n")
        return 1
    print("\033[32mTout est prêt\033[0m\n")
    return 0


def _clavier(borne: Borne) -> None:
    """Faux boutons pour développer sans GPIO : 1 wolof, 2 français, 0 marche.

    Appui et relâchement sont simulés par une frappe : on ne peut pas maintenir
    une touche dans un terminal. La durée d'enregistrement est donc fixée à
    quelques secondes, le temps de dire une phrase.
    """
    touches = {"1": WOLOF, "2": FRANCAIS, "0": MARCHE}
    print("\nGPIO simulé — 1 wolof · 2 français · 0 marche/arrêt · q quitter")
    for ligne in sys.stdin:
        t = ligne.strip().lower()
        if t == "q":
            break
        nom = touches.get(t)
        if not nom:
            continue
        borne.boutons.presser(nom)
        if nom in (WOLOF, FRANCAIS):
            print("   … enregistrement (4 s)")
            time.sleep(4)
            borne.boutons.relacher(nom)


def main() -> int:
    p = argparse.ArgumentParser(prog="borne", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--verifier", action="store_true",
                   help="contrôler le matériel et le réseau, puis sortir")
    args = p.parse_args()

    configurer(reglages.LOG_LEVEL, reglages.LOG_FILE, reglages.LOG_COULEUR)

    if args.verifier:
        return _verifier()

    from .journal import banniere
    print(banniere([
        ("borne",     reglages.BORNE_NOM),
        ("structure", reglages.ORGANIZATION_ID or "— NON RENSEIGNÉE"),
        ("serveur",   f"{reglages.MODE}  →  {reglages.base_url}"),
        ("micro",     reglages.AUDIO_ENTREE),
        ("son",       reglages.AUDIO_SORTIE),
        ("boutons",   "simulés (1 · 2 · 0)" if reglages.GPIO_SIMULE else
                      f"GPIO {reglages.GPIO_BOUTON_WOLOF}·"
                      f"{reglages.GPIO_BOUTON_FRANCAIS}·{reglages.GPIO_BOUTON_MARCHE}"),
        ("présence",  "désactivée" if not reglages.CAPTEUR_ACTIF else
                      "simulée (GPIO_SIMULE)" if reglages.GPIO_SIMULE else
                      f"GPIO trig={reglages.GPIO_CAPTEUR_TRIG}·"
                      f"echo={reglages.GPIO_CAPTEUR_ECHO} · seuil {reglages.SEUIL_DISTANCE_CM} cm"),
        ("écran",     f"http://{reglages.HOTE}:{reglages.PORT}/"),
    ]), flush=True)

    presents, message = audio.outils_presents()
    if not presents:
        if reglages.GPIO_SIMULE:
            # Poste de développement : l'écran, la machine à états et le
            # dialogue réseau se mettent au point sans carte son. Seul
            # l'enregistrement échouera, et il le dira.
            _log.warning("%s — l'audio sera inopérant (GPIO_SIMULE)", message)
        else:
            # Sur une borne, une installation sans ALSA donne un meuble muet
            # devant lequel l'usager attend : on refuse de démarrer.
            _log.error(message)
            return 1
    if not reglages.ORGANIZATION_ID:
        _log.error("ORGANIZATION_ID est vide dans .env — la borne ne saurait pas "
                   "quelle base de connaissances interroger. Arrêt.")
        return 1

    borne = Borne(sur_changement=serveur_local.diffusion.publier)
    serveur_local.demarrer(borne)
    serveur_local.diffusion.publier(borne.instantane())

    arret = threading.Event()

    def _sortir(signum, frame):  # noqa: ARG001
        _log.info("signal reçu — extinction")
        arret.set()

    signal.signal(signal.SIGINT, _sortir)
    signal.signal(signal.SIGTERM, _sortir)

    if reglages.GPIO_SIMULE:
        threading.Thread(target=_clavier, args=(borne,), daemon=True).start()

    try:
        while not arret.is_set():
            arret.wait(1)
    finally:
        borne.fermer()
        _log.info("borne arrêtée")
    return 0


if __name__ == "__main__":
    sys.exit(main())
