import threading
import unittest
from unittest.mock import patch

from borne.boutons import FRANCAIS, WOLOF
from borne.etat import Borne, ECOUTE, REPOS


class _Enregistreur:
    def __init__(self, disponible=True):
        self.disponible = disponible
        self.demarrages = 0
        self.arrets = 0

    def demarrer(self):
        self.demarrages += 1
        return self.disponible

    def arreter(self):
        self.arrets += 1
        return "/tmp/question.wav"


class _Boutons:
    def voyant(self, nom, allume):
        pass


class _Lecteur:
    parle = False


class _Fil:
    def __init__(self, *, target, args, daemon):
        self.target = target
        self.args = args
        self.daemon = daemon
        self.demarre = False

    def start(self):
        self.demarre = True


class _Minuteur:
    def __init__(self, delai, function, args):
        self.delai = delai
        self.function = function
        self.args = args
        self.daemon = False
        self.demarre = False
        self.annule = False

    def start(self):
        self.demarre = True

    def cancel(self):
        self.annule = True


class BoutonEcouteTests(unittest.TestCase):
    def creer_borne(self):
        borne = Borne.__new__(Borne)
        borne.etat = REPOS
        borne.langue = WOLOF
        borne.question_texte = ""
        borne.reponse_texte = ""
        borne.qr_code = ""
        borne.message = ""
        borne.erreur = ""
        borne._derniere_activite = 0
        borne._fil = None
        borne._verrou_bouton_audio = threading.Lock()
        borne._bouton_ecoute = None
        borne._minuteur_ecoute = None
        borne.enregistreur = _Enregistreur()
        borne.boutons = _Boutons()
        borne.lecteur = _Lecteur()
        borne.sur_changement = None
        return borne

    @patch("borne.etat.audio.bip")
    @patch("borne.etat.threading.Thread", _Fil)
    @patch("borne.etat.threading.Timer", _Minuteur)
    def test_press_hold_and_release_submits_in_pressed_language(self, _bip=None):
        borne = self.creer_borne()

        borne._appui(FRANCAIS)
        self.assertEqual(borne.etat, ECOUTE)
        self.assertEqual(borne.enregistreur.demarrages, 1)

        borne._appui(WOLOF)
        borne._relache(WOLOF, 1.0)
        self.assertEqual(borne.langue, FRANCAIS)
        self.assertEqual(borne.enregistreur.demarrages, 1)
        self.assertEqual(borne.enregistreur.arrets, 0)
        self.assertEqual(borne.etat, ECOUTE)

        borne._relache(FRANCAIS, 1.0)
        self.assertEqual(borne.enregistreur.arrets, 1)
        self.assertEqual(borne.etat, "traitement")
        self.assertEqual(borne._fil.args, ("/tmp/question.wav", "fr"))
        self.assertTrue(borne._fil.demarre)

    @patch("borne.etat.audio.bip")
    @patch("borne.etat.threading.Timer", _Minuteur)
    def test_short_release_does_not_submit(self, _bip=None):
        borne = self.creer_borne()

        borne._appui(WOLOF)
        borne._relache(WOLOF, 0.1)

        self.assertEqual(borne.enregistreur.arrets, 1)
        self.assertIsNone(borne._bouton_ecoute)
        self.assertEqual(borne.etat, REPOS)
        self.assertIsNone(borne._fil)

    @patch("borne.etat.audio.bip")
    @patch("borne.etat.threading.Thread", _Fil)
    @patch("borne.etat.threading.Timer", _Minuteur)
    def test_maximum_hold_stops_recording_and_submits(self, _bip=None):
        borne = self.creer_borne()

        borne._appui(WOLOF)
        minuteur = borne._minuteur_ecoute
        minuteur.function(*minuteur.args)

        self.assertEqual(borne.enregistreur.arrets, 1)
        self.assertIsNone(borne._bouton_ecoute)
        self.assertEqual(borne.etat, "traitement")
        self.assertEqual(borne._fil.args, ("/tmp/question.wav", "wo"))

    @patch("borne.etat.audio.bip")
    def test_unavailable_microphone_returns_to_idle_with_error(self, _bip=None):
        borne = self.creer_borne()
        borne.enregistreur = _Enregistreur(disponible=False)

        borne._appui(FRANCAIS)

        self.assertEqual(borne.etat, REPOS)
        self.assertIn("Microphone indisponible", borne.erreur)
        self.assertIsNone(borne._minuteur_ecoute)


if __name__ == "__main__":
    unittest.main()
