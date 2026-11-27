# La captation audio de la borne — ALSA, `arecord`, et le réglage du gain

> Tout ce qui touche à la prise de son sur le Raspberry Pi : le choix des
> outils, le format imposé par le modèle, et **le réglage qui décide de la
> qualité perçue de la borne**.
>
> À lire avant de visser la borne dans son boîtier. Un micro mal réglé
> découvert après le montage coûte un démontage.

---

## 1. Pourquoi `arecord` et `aplay`, et pas une bibliothèque Python

Ils sont livrés avec Raspberry Pi OS, ne se compilent pas, ne dépendent
d'aucune roue Python et acceptent un nom de périphérique ALSA tel quel.

Sur une borne installée par un technicien, sans réseau de développement ni
chaîne de compilation, c'est ce qui a le moins de chances de casser. PortAudio,
`sounddevice` et consorts apportent surtout des occasions de panne au moment de
l'installation — c'est-à-dire sur place, devant le client.

```bash
sudo apt install alsa-utils     # fournit arecord et aplay
```

> **Le Pi 5 n'a pas de prise jack.** Sans carte son USB, il n'y a ni entrée ni
> sortie audio, et aucun message ne le dit : `arecord` échoue simplement.

---

## 2. Le format est imposé par le modèle

**WAV PCM 16 bits · 16 kHz · mono.**

C'est ce sur quoi Wolof-HuBERT-CTC et Whisper ont été entraînés. Envoyer autre
chose oblige le serveur à reconvertir — silencieusement, et parfois mal.

```bash
arecord -D plughw:1,0 -f S16_LE -r 16000 -c 1 -t wav -d 10 essai.wav
```

La borne utilise exactement cette commande ; seul le périphérique change, par
`AUDIO_ENTREE` dans `.env`.

---

## 3. Trouver le bon périphérique

```bash
arecord -l          # cartes de capture
aplay -l            # cartes de restitution
```

```
card 1: Device [USB PnP Sound Device], device 0: USB Audio [USB Audio]
```
→ le périphérique est **`plughw:1,0`** : carte 1, sous-périphérique 0.

Préférez `plughw:` à `hw:` — le premier laisse ALSA convertir la fréquence si
la carte ne gère pas 16 kHz nativement, ce qui est le cas de la plupart des
clés USB bon marché. Avec `hw:`, `arecord` refuse simplement de démarrer.

`default` fonctionne aussi, mais suit le réglage système : il changera le jour
où quelqu'un branchera un autre périphérique. Sur une borne, nommez la carte
explicitement.

```properties
# .env
AUDIO_ENTREE=plughw:1,0
AUDIO_SORTIE=plughw:1,0
```

### L'entrée et la sortie n'ont pas à être la même carte

L'entrée passe forcément par la carte USB : le Pi 5 n'a pas de prise jack. La
sortie, elle, a le choix — la même carte USB, ou l'HDMI de l'écran. Sur la borne
du Tontouma, le micro est en carte 2 et le son sort par l'HDMI :

```properties
AUDIO_ENTREE=plughw:2,0   # micro, carte son USB
AUDIO_SORTIE=plughw:0,0   # haut-parleurs de l'écran, HDMI-0
```

`aplay -l` liste les deux HDMI du Pi 5 (`vc4hdmi0`, `vc4hdmi1`) : celui qui
répond est celui où l'écran est branché ; l'autre rend
`audio open error: Unknown error 524`.

Deux conséquences à peser avant de choisir l'HDMI :

- **Le volume est à deux étages** — celui d'ALSA (`amixer -c 0 sset PCM 100%`)
  et celui de l'écran, avec ses propres boutons. Un son faible vient le plus
  souvent du second.
- **Écran éteint ou en veille, plus de son.** Une carte USB reste indépendante.
  Sur une borne laissée en service sur l'HDMI, désactivez la veille du
  moniteur.

Le bip de retour d'appui suit `AUDIO_SORTIE` comme les réponses : les deux
sortent au même endroit, il n'y a rien à régler séparément.

Pour vérifier ce qui joue réellement, le journal le dit à chaque lecture :

```
lu sur plughw:0,0 : reponse_b_xd6tlo.wav (6.7 s)
```

---

## 4. Réglez le gain BAS, pas fort

C'est le réglage le plus important de toute la borne, et il va contre
l'intuition.

### Les mesures

Transcription d'une captation propre, comparée à celle de captations dégradées,
sur le modèle wolof :

| Captation | WER | Verdict |
|---|---|---|
| Signal faible (−26 dB) + bruit de salle | **0,043** | négligeable |
| Gain simple +20 dB appliqué après coup | 0,043 | n'apporte rien |
| Normalisation dynamique | 0,098 | **aggrave** — elle comprime et déforme |
| Début rogné de 150 à 500 ms | 0,02 – 0,10 | mineur |
| **Signal saturé (+18 dB)** | **0,630** | **la transcription s'effondre** |

### Ce qu'il faut en retenir

**Un micro trop discret ne coûte presque rien.** Le modèle encaisse très bien
un signal faible : à −26 dB, avec du bruit de salle, la transcription reste
quasi identique. Ne cherchez pas à monter le niveau.

**Un micro saturé ruine tout.** C'est le seul défaut de captation vraiment
grave — et il ne s'entend pas forcément à la réécoute, où l'oreille reconstitue
ce que le modèle ne peut pas deviner.

**N'ajoutez ni contrôle automatique de gain, ni normalisation.** Mesurés, ils
n'apportent rien au mieux, et poussent vers l'écrêtage au pire. C'est pour ça
que la borne ne fait aucun traitement du signal : elle enregistre et envoie.

**La latence d'ouverture d'ALSA n'est pas un problème.** Rogner le début de
150 à 500 ms coûte au pire 0,10 de WER. Inutile de compliquer la capture avec
un tampon circulaire pour gagner ça.

### La manœuvre

```bash
alsamixer          # F4 pour passer en capture, flèches pour régler
sudo alsactl store # conserver le réglage au redémarrage — sinon il est perdu
```

Descendez jusqu'à ce que l'outil de vérification n'annonce plus d'écrêtage :

```bash
sudo -u tontuma venv/bin/python outils/tester_materiel.py --micro
```

Il affiche la crête en dB et le taux d'échantillons en butée, et **refuse** de
valider un micro saturé.

---

## 5. La surveillance en service

La borne contrôle chaque enregistrement et journalise un avertissement quand
il est écrêté :

```
21:43:39.189  ▲  ⇅ audio    enregistrement ÉCRÊTÉ (3.4 % des échantillons en
                            butée, crête 0.0 dB) — baissez le gain du micro :
                            `alsamixer` puis F4
```

Sans cette ligne, un micro déréglé se manifeste seulement par des réponses
absurdes, et on cherche du côté du modèle pendant une semaine.

Le seuil est `SEUIL_ECRETAGE` dans `borne/audio.py` : 0,5 % des échantillons.
La mesure se fait sans numpy — `audioop`, qui l'aurait faite en une ligne, a
été retiré de Python 3.13.

---

## 6. Placement du micro

C'est ce qui décidera de la qualité perçue, bien plus que le Pi.

- **Distance.** Un micro électret à 50 cm dans un hall capte surtout le hall.
  Placez-le à hauteur de bouche, à 20–30 cm, orienté vers l'usager.
- **Type.** Un micro USB à deux capsules (type ReSpeaker) filtre nettement
  mieux qu'un électret à 3 €.
- **Larsen.** Haut-parleur et micro sur la même façade se renvoient le son.
  Éloignez-les. La machine à états n'écoute jamais pendant que la borne parle
  (`SPEAKING` ne capte pas), mais la proximité physique reste un risque.

Le wolof est transcrit par un modèle spécialisé, moins tolérant au bruit que
Whisper : une mauvaise captation se paie directement en mauvaises réponses.

---

## 7. Quand ça ne marche pas

| Symptôme | Cause probable | Vérification |
|---|---|---|
| `arecord: command not found` | paquet absent | `sudo apt install alsa-utils` |
| Aucun son en sortie | pas de carte USB — le Pi 5 n'a pas de jack | `aplay -l` |
| `Device or resource busy` | un autre processus tient la carte | `fuser -v /dev/snd/*` |
| `Invalid sample rate` | périphérique en `hw:` au lieu de `plughw:` | changer `AUDIO_ENTREE` |
| Fichier de 44 octets | aucun échantillon capté | mauvais périphérique |
| Transcription absurde, son correct à l'oreille | **écrêtage** | le journal le dit |
| Le réglage disparaît au redémarrage | non conservé | `sudo alsactl store` |

---

## 8. Une piste non explorée : PipeWire

Raspberry Pi OS Bookworm tourne sous **PipeWire**, dont le module
`echo-cancel` embarque la même bibliothèque WebRTC que les navigateurs :
réduction de bruit et annulation d'écho.

Ce serait la vraie façon de récupérer ce que le navigateur offrait
gratuitement sur les pages web — en configuration, sans une ligne de code, et
**sans** le contrôle automatique de gain, dont les mesures du §4 montrent qu'il
serait nuisible ici.

Ça mérite un essai sur le Pi réel. Ce n'est pas fait, et rien dans ce projet ne
s'y appuie.

---

| Document | |
|---|---|
| [`MATERIEL.md`](MATERIEL.md) | liste d'achat, câblage GPIO, brochage |
| `arecord.md` | ce document — captation audio et réglage du gain |
| [`README.md`](README.md) | architecture, installation, développement |
