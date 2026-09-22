#!/usr/bin/env python3
"""Vérification du matériel de la borne, un composant à la fois.

À passer AVANT de monter la borne dans son boîtier : une fois vissée, un micro
mal placé ou un bouton mal câblé coûte un démontage.

    python outils/tester_materiel.py            tout, dans l'ordre
    python outils/tester_materiel.py --boutons  appuyer sur chaque bouton
    python outils/tester_materiel.py --micro    enregistrer puis réécouter
    python outils/tester_materiel.py --son      jouer une tonalité
    python outils/tester_materiel.py --reseau   joindre le serveur
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from borne import audio                      # noqa: E402
from borne.config import reglages            # noqa: E402
from borne.journal import configurer         # noqa: E402

V, X = "\033[32m✓\033[0m", "\033[31m✗\033[0m"


def titre(t):
    print(f"\n\033[1m── {t} \033[0m" + "─" * max(0, 56 - len(t)))


def tester_boutons() -> bool:
    titre("Boutons et voyants")
    from borne.boutons import Boutons, FRANCAIS, MARCHE, WOLOF

    vus = set()
    attendus = {WOLOF, FRANCAIS, MARCHE}

    def appui(nom):
        vus.add(nom)
        print(f"  {V} {nom} appuyé")
        b.voyant(nom, True)

    def relache(nom, duree):
        print(f"      relâché après {duree * 1000:.0f} ms")
        b.voyant(nom, False)

    b = Boutons(sur_appui=appui, sur_relache=relache)
    if not b.disponible:
        print(f"  {X} GPIO indisponible — voir MATERIEL.md §3")
        b.fermer()
        return False

    print("  Appuyez une fois sur chacun des trois boutons (30 s)…")
    debut = time.monotonic()
    while vus != attendus and time.monotonic() - debut < 30:
        time.sleep(0.2)

    manquants = attendus - vus
    b.eteindre_tout()
    b.fermer()
    if manquants:
        print(f"  {X} jamais vus : {', '.join(sorted(manquants))}")
        print("      Vérifiez : bouton entre GPIO et GND, numéro BCM dans .env,")
        print("      et que l'utilisateur appartient au groupe gpio.")
        return False
    print(f"  {V} les trois boutons répondent")
    return True


def tester_micro() -> bool:
    titre("Microphone")
    presents, message = audio.outils_presents()
    if not presents:
        print(f"  {X} {message}")
        return False

    print(f"  Périphérique : {reglages.AUDIO_ENTREE}")
    print("  Parlez pendant 4 secondes…")
    enr = audio.Enregistreur()
    if not enr.demarrer():
        print(f"  {X} l'enregistrement n'a pas démarré")
        return False
    time.sleep(4)
    chemin = enr.arreter()
    if not chemin:
        print(f"  {X} aucun son capté — vérifiez `arecord -l` et AUDIO_ENTREE")
        return False

    taille = os.path.getsize(chemin)
    n = audio.niveau(chemin)
    print(f"  {V} {taille / 1024:.0f} Ko enregistrés")

    # C'est LE réglage matériel qui compte. Mesuré sur le modèle wolof : un
    # signal faible coûte 0,043 de WER — négligeable — tandis qu'un signal
    # écrêté coûte 0,630. On règle donc le gain bas plutôt que fort.
    if n.get("lisible"):
        print(f"      crête {n['crete_db']} dB · écrêtage {n['ecretage'] * 100:.2f} %")
        if n["sature"]:
            print(f"  {X} SIGNAL ÉCRÊTÉ — c'est le défaut qui ruine la transcription")
            print(f"      Baissez le gain : `alsamixer`, F4 (capture), flèche bas.")
            print(f"      Un micro trop discret ne coûte presque rien ; trop fort,")
            print(f"      la transcription s'effondre (WER 0,63 contre 0,04 mesurés).")
            os.unlink(chemin)
            return False
        if n["crete_db"] < -45:
            print(f"      {X} presque inaudible — rapprochez le micro ou montez un peu")
            print(f"      le gain, mais restez loin de l'écrêtage.")
            os.unlink(chemin)
            return False

    print("  Réécoute…")
    lecteur = audio.Lecteur()
    lecteur.enfiler(chemin)
    lecteur.terminer()
    lecteur.attendre(timeout=15)
    os.unlink(chemin)
    reponse = input("  Vous êtes-vous entendu clairement ? [o/N] ").strip().lower()
    if reponse != "o":
        print("      Rapprochez le micro (20–30 cm, à hauteur de bouche) et")
        print("      éloignez-le du haut-parleur. Voir MATERIEL.md §5.")
        return False
    return True


def tester_son() -> bool:
    titre("Haut-parleur")
    presents, message = audio.outils_presents()
    if not presents:
        print(f"  {X} {message}")
        return False
    print(f"  Périphérique : {reglages.AUDIO_SORTIE}")
    for f in (660, 880, 990):
        audio.bip(f, 220)
        time.sleep(0.35)
    reponse = input("  Avez-vous entendu trois bips ? [o/N] ").strip().lower()
    if reponse != "o":
        print("      `aplay -l` donne les cartes disponibles ; réglez AUDIO_SORTIE")
        print("      sur « plughw:1,0 » par exemple. Le Pi 5 n'a pas de prise jack.")
        return False
    print(f"  {V} son en sortie")
    return True


def tester_reseau() -> bool:
    titre("Serveur")
    from borne.client import Serveur
    s = Serveur()
    print(f"  Mode {s.mode} → {s.base}")
    if not reglages.ORGANIZATION_ID:
        print(f"  {X} ORGANIZATION_ID est vide dans .env")
        return False
    sante = s.sante()
    if not sante["joignable"]:
        print(f"  {X} injoignable : {str(sante['detail'])[:150]}")
        print("      Depuis le Pi : ping l'adresse, puis curl l'URL de santé.")
        return False
    print(f"  {V} serveur joignable")
    return True


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--boutons", action="store_true")
    p.add_argument("--micro", action="store_true")
    p.add_argument("--son", action="store_true")
    p.add_argument("--reseau", action="store_true")
    args = p.parse_args()
    configurer("WARNING", "", "auto")

    tout = not any((args.boutons, args.micro, args.son, args.reseau))
    epreuves = []
    if tout or args.reseau:  epreuves.append(("réseau", tester_reseau))
    if tout or args.son:     epreuves.append(("haut-parleur", tester_son))
    if tout or args.micro:   epreuves.append(("microphone", tester_micro))
    if tout or args.boutons: epreuves.append(("boutons", tester_boutons))

    echecs = [nom for nom, f in epreuves if not f()]
    print()
    if echecs:
        print(f"\033[31m{len(echecs)} composant(s) à revoir : {', '.join(echecs)}\033[0m\n")
        return 1
    print("\033[32mLa borne est prête à être montée.\033[0m\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
