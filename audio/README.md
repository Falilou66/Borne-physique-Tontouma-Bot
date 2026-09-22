# Messages de bienvenue

Déposez ici les deux fichiers joués à l'allumage automatique de la borne
(capteur de présence ou bouton MARCHE), dans cet ordre : wolof, puis français.

| Fichier attendu | Réglage `.env` |
|---|---|
| `bienvenue_wolof.wav` | `AUDIO_BIENVENUE_WOLOF` |
| `bienvenue_francais.wav` | `AUDIO_BIENVENUE_FRANCAIS` |

Même format que les autres audios de la borne : WAV PCM 16 bits, mono. Le
taux d'échantillonnage n'a pas besoin d'être 16 kHz ici — contrairement aux
enregistrements de question envoyés au STT, ces fichiers ne font que passer
par `aplay`, sans transcription.

Un fichier absent est ignoré avec un avertissement au journal — la borne
démarre quand même, elle est juste muette à l'allumage.

Voir [`MATERIEL.md`](../MATERIEL.md) §6 pour le câblage du capteur.
