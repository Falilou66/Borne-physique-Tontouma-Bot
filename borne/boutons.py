"""Boutons et voyants — GPIO du Raspberry Pi 5.

Trois boutons, trois LED, et rien d'autre : l'écran n'étant pas tactile, ce
module est la seule entrée de la borne avec le microphone.

Le Pi 5 et RPi.GPIO
-------------------
RPi.GPIO NE FONCTIONNE PAS sur Pi 5. Le GPIO n'y est plus piloté par le SoC mais
par une puce séparée (RP1), que RPi.GPIO ne connaît pas : il s'importe sans
erreur puis ne lit jamais rien, ce qui donne une borne dont les boutons sont
inertes sans le moindre message. On passe donc par `gpiozero`, qui s'appuie sur
`lgpio` et parle à la bonne puce.

Appui long, pas bascule
-----------------------
On parle EN MAINTENANT le bouton, et on relâche pour envoyer. Dans un hall de
mairie, c'est le seul geste sans ambiguïté : pas de détection de silence à régler,
pas d'enregistrement qui continue parce que personne n'a repensé à appuyer une
seconde fois, et l'usager voit exactement quand la borne écoute.
"""
import threading
import time
from typing import Callable, Optional

from .config import reglages
from .journal import journal

_log = journal("boutons")

WOLOF, FRANCAIS, MARCHE = "wolof", "francais", "marche"


class _FauxBouton:
    """Remplace une LED quand il n'y a pas de GPIO — le code appelant ne change pas."""

    def __init__(self, nom: str):
        self.nom = nom
        self.value = 0

    def on(self):  self.value = 1
    def off(self): self.value = 0
    def blink(self, *a, **k): self.value = 1
    def close(self): pass


class Boutons:
    """Lit les trois boutons et pilote les trois voyants.

    Les rappels reçoivent le nom du bouton (`wolof`, `francais`, `marche`) :

        b = Boutons(sur_appui=..., sur_relache=...)

    `sur_relache` reçoit en plus la durée de l'appui, en secondes — c'est elle
    qui distingue un appui franc d'un frôlement.
    """

    def __init__(self,
                 sur_appui: Optional[Callable[[str], None]] = None,
                 sur_relache: Optional[Callable[[str, float], None]] = None):
        self.sur_appui = sur_appui
        self.sur_relache = sur_relache
        self._depuis: dict[str, float] = {}
        self._verrou = threading.Lock()
        self.disponible = False
        self._boutons: dict = {}
        self.leds: dict = {}

        if reglages.GPIO_SIMULE:
            _log.warning("GPIO simulé : les boutons se pressent au clavier (1, 2, 0)")
            self.leds = {n: _FauxBouton(n) for n in (WOLOF, FRANCAIS, MARCHE)}
            return

        try:
            from gpiozero import Button, LED
        except ImportError as e:
            # Sur un poste de développement, ce n'est pas une panne : on bascule
            # en simulé plutôt que d'empêcher la borne de démarrer.
            _log.warning("gpiozero absent (%s) — bascule en GPIO simulé", e)
            self.leds = {n: _FauxBouton(n) for n in (WOLOF, FRANCAIS, MARCHE)}
            return

        broches = {
            WOLOF:    (reglages.GPIO_BOUTON_WOLOF,    reglages.GPIO_LED_WOLOF),
            FRANCAIS: (reglages.GPIO_BOUTON_FRANCAIS, reglages.GPIO_LED_FRANCAIS),
            MARCHE:   (reglages.GPIO_BOUTON_MARCHE,   reglages.GPIO_LED_MARCHE),
        }
        try:
            for nom, (broche_btn, broche_led) in broches.items():
                # pull_up : le bouton relie la broche à la masse, la résistance
                # de tirage interne fait le reste. Aucun composant externe.
                b = Button(broche_btn, pull_up=True,
                           bounce_time=reglages.ANTIREBOND_MS / 1000)
                b.when_pressed  = lambda n=nom: self._appui(n)
                b.when_released = lambda n=nom: self._relache(n)
                self._boutons[nom] = b
                self.leds[nom] = LED(broche_led)
            self.disponible = True
            _log.info("3 boutons prêts (BCM %d/%d/%d)",
                      reglages.GPIO_BOUTON_WOLOF, reglages.GPIO_BOUTON_FRANCAIS,
                      reglages.GPIO_BOUTON_MARCHE)
        except Exception as e:  # noqa: BLE001
            # Broche déjà prise, permissions, câblage : on le dit fort. Une
            # borne dont les boutons ne répondent pas est inutilisable, et la
            # panne doit être lisible dans le journal, pas devinée.
            _log.error("GPIO indisponible (%s) — boutons inertes. "
                       "Vérifiez le câblage et que l'utilisateur est du groupe gpio.", e)
            self.leds = {n: _FauxBouton(n) for n in (WOLOF, FRANCAIS, MARCHE)}

    # ── Événements ────────────────────────────────────────────────────────

    def _appui(self, nom: str) -> None:
        with self._verrou:
            self._depuis[nom] = time.monotonic()
        _log.debug("%s appuyé", nom)
        if self.sur_appui:
            try:
                self.sur_appui(nom)
            except Exception:  # noqa: BLE001
                _log.exception("rappel d'appui en échec (%s)", nom)

    def _relache(self, nom: str) -> None:
        with self._verrou:
            debut = self._depuis.pop(nom, None)
        duree = (time.monotonic() - debut) if debut else 0.0
        _log.debug("%s relâché après %.0f ms", nom, duree * 1000)
        if self.sur_relache:
            try:
                self.sur_relache(nom, duree)
            except Exception:  # noqa: BLE001
                _log.exception("rappel de relâchement en échec (%s)", nom)

    def presser(self, nom: str) -> None:
        """Simule un appui — utilisé par le clavier en mode GPIO simulé."""
        self._appui(nom)

    def relacher(self, nom: str) -> None:
        self._relache(nom)

    # ── Voyants ───────────────────────────────────────────────────────────

    def voyant(self, nom: str, allume: bool) -> None:
        led = self.leds.get(nom)
        if led:
            led.on() if allume else led.off()

    def clignoter(self, nom: str, periode: float = 0.4) -> None:
        led = self.leds.get(nom)
        if led:
            try:
                led.blink(on_time=periode, off_time=periode)
            except TypeError:
                led.on()

    def eteindre_tout(self) -> None:
        for nom in self.leds:
            self.voyant(nom, False)

    def fermer(self) -> None:
        for b in self._boutons.values():
            try:
                b.close()
            except Exception:  # noqa: BLE001
                pass
        for led in self.leds.values():
            try:
                led.close()
            except Exception:  # noqa: BLE001
                pass
