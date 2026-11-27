# Borne TontumaBot Raspberry Pi 5

> La borne physique : trois boutons, un micro, un haut-parleur, un écran.
> L'usager maintient le bouton de sa langue, parle, relâche, et la borne
> répond — à voix haute et à l'écran.

---

## 1. Ce que c'est, et ce que ce n'est pas

**La borne ne fait tourner aucun modèle.** Elle capte la voix, l'envoie, joue la
réponse et l'affiche. Tout le calcul — transcription, traduction, recherche
documentaire, synthèse vocale — reste sur le serveur.

Ce n'est pas un choix d'architecture, c'est une mesure : les modèles pèsent
6,5 Go, et sans GPU la seule synthèse vocale coûte 5,7 à 6,8 fois la durée de
l'audio produit. Sur le CPU ARM d'un Pi 5, une réponse parlée de quinze secondes
demanderait plusieurs minutes devant un usager debout. Détail dans
[`MATERIEL.md`](MATERIEL.md) §2.

```
   ┌──────────────── Raspberry Pi 5 ────────────────┐
   │                                                 │
   │   3 boutons GPIO ─┐                             │
   │   micro USB ──────┤                             │      ┌──────────┐
   │   capteur ultrason┤                             │      │          │
   │                   ├─▶ démon Python ─── réseau ──┼─────▶│ Backend  │
   │   haut-parleur ◀──┤     (python -m borne)       │      │    ↕     │
   │                   │         │                   │      │    IA    │
   │   écran HDMI ◀── Chromium ◀─┘ SSE local         │      └──────────┘
   │   (non tactile)   kiosque                       │
   └─────────────────────────────────────────────────┘
```

Le navigateur n'a **aucune** logique : ni micro, ni boutons, ni appel au
serveur distant. Les boutons étant sur le GPIO donc côté Python, y mettre aussi
l'audio évite de négocier l'autorisation microphone de Chromium au démarrage
d'une borne sans clavier ni souris — un réglage qui casse à chaque mise à jour
du navigateur.

---

## 2. L'interaction, en trois boutons

L'écran **n'est pas tactile** : les trois boutons et le micro sont les seules
entrées. Il n'y a donc ni clavier à l'écran, ni saisie de texte.

| Geste | Effet |
|---|---|
| **s'approcher** | allume la borne toute seule (capteur ultrason) · joue l'accueil en wolof puis français |
| **⏻** | allume la borne · coupe la parole si elle parle · éteint et libère la borne |
| **WO** maintenu | enregistre en wolof tant que le bouton est tenu |
| **FR** maintenu | enregistre en français tant que le bouton est tenu |
| relâchement | envoie la question |

**L'allumage n'attend plus forcément un appui.** Un capteur ultrason en
façade détecte l'approche d'un usager et allume la borne de lui-même — le
bouton MARCHE reste utile pour rallumer une borne éteinte, couper la parole en
cours, ou l'éteindre. Dans les deux cas, l'allumage joue le même message
d'accueil (wolof puis français) avant d'attendre un appui sur WO ou FR.
Câblage et pont diviseur obligatoire sur le capteur : [`MATERIEL.md`](MATERIEL.md) §6.

**On parle en maintenant le bouton.** Pas de bascule, pas de détection de
silence à régler selon le bruit de la salle. Dans un hall, c'est le seul geste
sans ambiguïté : l'usager voit quand la borne écoute, et rien ne continue à
enregistrer parce qu'il a oublié d'appuyer une seconde fois.

**La réponse reste affichée après avoir été dite**, 90 secondes par défaut
(`AFFICHAGE_REPONSE_S`). Sans ticket imprimé ni écran tactile pour revenir en
arrière, l'écran est la seule chose que l'usager emporte — en le photographiant.
D'où de gros caractères et un fort contraste.

États : `ÉTEINTE → REPOS → ÉCOUTE → TRAITEMENT → RÉPONSE`. Le passage
ÉTEINTE → REPOS se fait par le bouton MARCHE **ou** par le capteur de
présence. La borne n'écoute jamais pendant qu'elle parle : micro et
haut-parleur sont sur la même façade.

---

## 3. Installation sur le Pi

```bash
sudo git clone <dépôt> /opt/tontuma-borne
cd /opt/tontuma-borne
sudo ./scripts/installer.sh
sudo nano .env            # ORGANIZATION_ID et l'adresse du serveur
```

Puis, **avant de visser la borne dans son boîtier** :

```bash
sudo -u tontuma venv/bin/python outils/tester_materiel.py
```

Il vérifie le réseau, le haut-parleur, le micro (avec réécoute et **contrôle
d'écrêtage**) et les trois boutons, un par un. Un micro mal réglé découvert
après le montage coûte un démontage — et l'écrêtage est le seul défaut de
captation qui ruine vraiment la transcription : voir [`arecord.md`](arecord.md).

```bash
sudo systemctl start tontuma-borne
journalctl -u tontuma-borne -f
```

---

## 4. Configuration

Tout est dans `.env` — voir `.env.example`, commenté ligne à ligne. Les trois
réglages qui comptent :

| Réglage | |
|---|---|
| `ORGANIZATION_ID` | **obligatoire.** La borne est installée DANS une structure : son organisation est connue au provisionnement et l'usager ne la choisit jamais. Sans cet UUID la borne refuse de démarrer — mieux vaut ça qu'une borne répondant avec les documents d'une autre mairie. |
| `MODE` | `backend` (cible) ou `ia` (essais sur table). Le service IA ne doit jamais être exposé, pas même sur le réseau local d'une mairie où une borne est un point d'entrée physique. |
| `AUDIO_ENTREE` / `AUDIO_SORTIE` | noms ALSA. `arecord -l` et `aplay -l` donnent les vrais noms des cartes USB. **Le Pi 5 n'a pas de prise jack** : sans carte son USB, aucun son. |

---

## 5. L'affichage

`tontuma-kiosque.service` n'est **pas** activé au démarrage par l'installateur,
et c'est volontaire : sur Raspberry Pi OS Bookworm la session graphique est
Wayland, et le service doit correspondre à la session réelle. L'installateur le
préremplit depuis la session qui lance `sudo` : utilisateur graphique, socket
`wayland-N` présent, et `/run/user/<uid>`. Le navigateur tourne sous cet
utilisateur — le compte de service `tontuma` n'a pas accès au socket Wayland.

Si l'écran reste noir, comparez depuis un terminal du bureau du Pi :

```bash
echo $WAYLAND_DISPLAY    # wayland-0, wayland-1…
echo $XDG_RUNTIME_DIR    # /run/user/1000
```

avec `User=`, `Environment=WAYLAND_DISPLAY=` et `Environment=XDG_RUNTIME_DIR=`
dans `/etc/systemd/system/tontuma-kiosque.service`, puis :

```bash
sudo systemctl daemon-reload
sudo systemctl restart tontuma-kiosque
sudo systemctl enable tontuma-kiosque     # seulement une fois l'écran bon
```

Pendant la mise au point, l'écran se regarde depuis un navigateur sur le Pi :
`http://127.0.0.1:8080/`. Depuis un autre ordinateur, utilisez l'adresse IP du
Pi (`http://192.168.x.y:8080/`) : `127.0.0.1` désigne alors cet ordinateur.

---

## 6. Développer sans matériel

Sur un poste de bureau, sans GPIO ni carte son :

```bash
python3 -m venv venv && ./venv/bin/pip install requests
cp .env.example .env      # GPIO_SIMULE=true, MODE=ia, IA_URL=…
./venv/bin/python -m borne
```

Les boutons se pressent au clavier : `1` wolof, `2` français, `0` marche/arrêt.
L'écran s'ouvre sur `http://127.0.0.1:8080/`.

Sans carte son, l'enregistrement échouera — c'est attendu : la machine à états,
l'écran et le dialogue réseau se testent quand même.

**Le capteur de présence ne se simule pas au clavier.** `GPIO_SIMULE=true`
désactive `capteur.py` (log d'avertissement au démarrage) plutôt que de créer
une quatrième touche pour « s'approcher » : l'allumage automatique se teste
uniquement sur Pi, avec le vrai matériel branché (§3 et [`MATERIEL.md`](MATERIEL.md) §6).
Le bouton `0` (MARCHE) reste disponible pour allumer manuellement en développement.

---

## 7. État réel, vérifié sur une borne qui fonctionne

Tout ce qui suit a été observé sur le Pi 5 réel, pas déduit de la
documentation du backend. Le détail de chaque incident — symptôme, cause,
correctif — est dans [`INCIDENTS.md`](INCIDENTS.md) ; ce qui suit résume l'état
actuel.

**Résolu, à ne pas refaire par erreur :**
- Le chemin vocal backend est confirmé contre leur OpenAPI réelle : `lang` et
  `tts` sont des paramètres de **requête**, pas des champs de formulaire. Une
  régression ici fait retomber les réponses en français quel que soit le
  bouton pressé — silencieusement, sans erreur visible (`INCIDENTS.md` §1).
- La borne est montée, câblée et testée sur le Pi 5 réel : boutons, micro,
  capteur de présence, sortie audio HDMI, réseau, backend, IA.

**Connu et surveillé, pas encore éliminé :**
- **Le backend a des pannes intermittentes** (timeout de connexion, quelques
  secondes à quelques minutes). La borne s'en remet toute seule — session
  rouverte à la prochaine question, allumage jamais bloqué par un backend
  lent (`INCIDENTS.md` §3) — mais ça reste une dépendance hors de notre
  contrôle à surveiller sur le serveur.
- **La sortie audio HDMI entre en contention avec PipeWire** (`Device or
  resource busy`), de façon intermittente, surtout juste après un
  redémarrage du service. `Lecteur` reprend automatiquement jusqu'à 3 fois
  (`INCIDENTS.md` §5) ; ça n'a pas fait échouer un test depuis, mais
  l'origine exacte de la contention n'est pas éliminée, seulement absorbée.
- **`SEUIL_DISTANCE_CM` se règle sur place.** 60 cm est un point de départ,
  pas une valeur validée pour un hall précis — voir MATERIEL.md §6.

**Vrai manque, pas juste non testé :**
- Pas de lecteur de carte ni d'imprimante : la réponse se photographie à
  l'écran.

---

| Document | |
|---|---|
| [`MATERIEL.md`](MATERIEL.md) | liste d'achat, câblage GPIO, placement du micro, **câblage du capteur de présence** |
| [`arecord.md`](arecord.md) | captation audio, choix du périphérique, **réglage du gain** |
| [`INCIDENTS.md`](INCIDENTS.md) | pannes réelles rencontrées sur le Pi : symptôme, cause, correctif |
| `.env.example` | tous les réglages, commentés |
| `outils/tester_materiel.py` | vérification composant par composant |
