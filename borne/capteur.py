"""Détection de présence — capteur ultrason HC-SR04.

Permet à la borne de s'allumer d'elle-même quand un usager s'approche, sans
qu'il ait à chercher le bouton MARCHE. Câblage et pont diviseur : voir
MATERIEL.md §6 — c'est là, pas ici, qu'est le point qui peut détruire le GPIO.
"""
import threading
from typing import Callable, Optional

from .config import reglages
from .journal import journal

_log = journal("capteur")


class CapteurPresence:
    """Émet `sur_approche()` quand quelqu'un passe sous le seuil de distance.

    `gpiozero.DistanceSensor` fait tourner sa propre boucle de mesure dans un
    fil séparé et n'appelle `when_in_range` qu'au FRANCHISSEMENT du seuil, pas
    en continu : pas besoin de ré-implémenter un anti-rebond ici.
    """

    def __init__(self, sur_approche: Optional[Callable[[], None]] = None):
        self.sur_approche = sur_approche
        self.disponible = False
        self._capteur = None

        if not reglages.CAPTEUR_ACTIF:
            _log.info("capteur de présence désactivé (CAPTEUR_ACTIF=false)")
            return

        if reglages.GPIO_SIMULE:
            _log.warning("GPIO simulé : capteur de présence inactif "
                          "(pas de proximité à simuler au clavier)")
            return

        try:
            from gpiozero import DistanceSensor
        except ImportError as e:
            _log.warning("gpiozero absent (%s) — capteur de présence inactif", e)
            return

        try:
            self._capteur = DistanceSensor(
                echo=reglages.GPIO_CAPTEUR_ECHO,
                trigger=reglages.GPIO_CAPTEUR_TRIG,
                max_distance=2,
                threshold_distance=reglages.SEUIL_DISTANCE_CM / 100)
            self._capteur.when_in_range = self._approche
            self.disponible = True
            _log.info("capteur de présence prêt (BCM trig=%d, echo=%d, seuil=%d cm)",
                      reglages.GPIO_CAPTEUR_TRIG, reglages.GPIO_CAPTEUR_ECHO,
                      reglages.SEUIL_DISTANCE_CM)
        except Exception as e:  # noqa: BLE001
            # Broche prise, pont diviseur absent (le capteur reste alors à 0
            # ou sature), câblage inversé : on le dit fort plutôt que de
            # laisser une borne qui ne s'allume jamais toute seule sans
            # explication.
            _log.error("capteur de présence indisponible (%s) — vérifiez le "
                       "câblage et le pont diviseur sur ECHO (MATERIEL.md §6)", e)

    def _approche(self) -> None:
        _log.debug("présence détectée sous le seuil")
        if self.sur_approche:
            try:
                self.sur_approche()
            except Exception:  # noqa: BLE001
                _log.exception("rappel de présence en échec")

    def fermer(self) -> None:
        if self._capteur:
            try:
                self._capteur.close()
            except Exception:  # noqa: BLE001
                pass
