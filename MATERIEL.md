# Matériel et câblage

> Liste d'achat, câblage GPIO et vérifications, pour monter une borne
> TontumaBot sur Raspberry Pi 5.

---

## 1. Liste du matériel

| Élément | Précisions | Pourquoi ce choix |
|---|---|---|
| **Raspberry Pi 5** | 4 Go suffisent ; 8 Go confortable | le Pi ne fait tourner aucun modèle — voir §2 |
| Alimentation officielle | **27 W USB-C** | le Pi 5 redémarre en boucle sous-alimenté, et un périphérique USB audio tire du courant |
| Carte microSD | 32 Go, classe A2 | Chromium et le système, rien de plus |
| **Écran HDMI** | non tactile | l'usager ne touche pas l'écran : tout passe par les boutons et la voix |
| Câble **micro-HDMI → HDMI** | le Pi 5 n'a que des micro-HDMI | erreur d'achat la plus fréquente |
| **Carte son USB** | micro + haut-parleur, ou casque-micro USB | le Pi 5 **n'a pas de prise jack** : sans USB, aucun son |
| Micro | électret ou USB à réduction de bruit | un hall de mairie est bruyant ; voir §5 |
| Haut-parleur amplifié | USB ou jack sur la carte son | le niveau doit porter dans une salle d'attente |
| **3 boutons-poussoirs** | momentanés, 12 mm, à visser | montés sur le pupitre, accessibles debout |
| 3 LED + résistances 330 Ω | facultatif mais recommandé | l'usager doit voir quel bouton est actif |
| Câbles Dupont femelle-femelle | une dizaine | |
| Boîtier avec ventilateur | le Pi 5 chauffe | une borne tourne toute la journée |

> **Rien à acheter côté calcul.** Pas d'accélérateur, pas de Coral, pas de clé
> Neural Compute : le Pi ne fait tourner aucun modèle.

---

## 2. Pourquoi le Pi ne fait tourner aucun modèle

Ce n'est pas une préférence d'architecture, c'est une mesure.

Le service IA charge 6,5 Go de modèles — NLLB-600M pour la traduction,
Whisper-small et Wolof-HuBERT pour la transcription, Oolel-Voices pour la
synthèse, un embedder et un reranker. Sur un Mac M1 avec accélération GPU, la
synthèse vocale coûte déjà **deux secondes de calcul par seconde d'audio
produit**. Sans GPU, le même projet mesure **5,7 à 6,8 fois** (voir
`docker-compose.yml` du service IA).

Le CPU ARM du Pi 5 est plus lent encore. Une réponse parlée de quinze secondes
demanderait plusieurs minutes, devant un usager debout. Et les 6,5 Go de
modèles ne tiennent pas en mémoire à côté de Chromium.

**La borne est donc un client** : boutons, micro, haut-parleur, écran, réseau.
Le calcul reste sur une machine capable.

---

## 3. Câblage des boutons

Les boutons sont câblés **entre la broche GPIO et la masse**. Le Pi active ses
résistances de tirage internes : appuyé = 0, relâché = 1. Aucune résistance
externe n'est nécessaire pour les boutons.

```
  Bouton WOLOF      GPIO 17  (broche 11) ─── bouton ─── GND (broche 9)
  Bouton FRANÇAIS   GPIO 27  (broche 13) ─── bouton ─── GND (broche 14)
  Bouton MARCHE     GPIO 22  (broche 15) ─── bouton ─── GND (broche 20)

  LED wolof         GPIO 23  (broche 16) ─── 330 Ω ─── LED ─── GND (broche 6)
  LED français      GPIO 24  (broche 18) ─── 330 Ω ─── LED ─── GND (broche 25)
  LED marche        GPIO 25  (broche 22) ─── 330 Ω ─── LED ─── GND (broche 30)
```

Les numéros de broche se changent dans `.env` — `GPIO_BOUTON_WOLOF`,
`GPIO_LED_WOLOF`, etc. — sans toucher au code.

### Le sens de la LED compte

La patte longue (anode, +) va vers la résistance et le GPIO ; la patte courte
(cathode) vers la masse. Inversée, la LED ne s'allume pas et ne casse rien.

### Ce qui casse, en revanche

**Ne jamais relier un GPIO au 5 V.** Les entrées du Pi sont en 3,3 V et le
5 V détruit le SoC — panne définitive, non réparable. Les boutons ne vont
qu'entre GPIO et GND, jamais vers une alimentation.

---

## 4. Brochage utilisé

```
        3V3  (1) (2)  5V
      GPIO2  (3) (4)  5V
      GPIO3  (5) (6)  GND ←── LED wolof
      GPIO4  (7) (8)  GPIO14
        GND  (9) (10) GPIO15
  ┌── GPIO17 (11) (12) GPIO18
  │   GPIO27 (13) (14) GND ──┐
  │   GPIO22 (15) (16) GPIO23 ── LED wolof
  │     3V3 (17) (18) GPIO24 ── LED français
  │  GPIO10 (19) (20) GND ────┤
  │   GPIO9 (21) (22) GPIO25 ── LED marche
  └── boutons WO / FR / MARCHE
```

---

## 5. Le micro, en conditions réelles

C'est le composant qui décidera de la qualité perçue de la borne, bien plus que
le Pi.

- **Distance** : un micro électret à 50 cm dans un hall bruyant capte surtout le
  hall. Placez-le à hauteur de bouche, à 20–30 cm, orienté vers l'usager.
- **Réduction de bruit** : un micro USB à deux capsules (type ReSpeaker) filtre
  nettement mieux qu'un électret à 3 €.
- **Larsen** : haut-parleur et micro sur la même façade se renvoient le son.
  Éloignez-les, ou coupez la capture pendant que la borne parle — c'est ce que
  fait la machine à états (`SPEAKING` n'écoute pas).

Le wolof est transcrit par un modèle spécialisé moins tolérant au bruit que
Whisper : une mauvaise captation se paie directement en mauvaises réponses.
Testez avec `outils/tester_materiel.py --micro` **avant** de monter la borne.

> ### Le réglage du gain est dans un document à part
>
> Il le mérite : c'est le réglage le plus important de la borne, et il va
> contre l'intuition — **un micro trop discret ne coûte presque rien, un micro
> saturé ruine la transcription** (WER 0,043 contre 0,630, mesurés).
>
> Voir **[`arecord.md`](arecord.md)** : choix du périphérique, mesures,
> manœuvre `alsamixer`, surveillance en service et dépannage.
