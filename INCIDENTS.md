# Incidents réels — symptôme, cause, correctif

> Ce document existe pour une seule raison : que personne ne reperde le temps
> déjà perdu une fois. Chaque entrée a été observée sur le Pi 5 réel, pas
> déduite en lisant le code. Datées, pour situer ce qui est stable depuis
> longtemps de ce qui vient d'être corrigé.
>
> Ordre : du plus structurant au plus anecdotique. Pas chronologique.

---

## 1. Le wolof était transcrit, mais la réponse revenait en français

**Symptôme.** Le bouton WO affichait bien « Waxal ci wolof… », l'usager
parlait wolof, la borne répondait en français — un message plausible, pas une
erreur visible. Personne ne soupçonnait un bug réseau : on a d'abord cherché
du côté du micro, du gain, du placement.

**Cause.** `_demander_backend` (`client.py`) envoyait la langue comme champ de
formulaire :

```python
data={"language": langue}
```

L'OpenAPI réelle du backend (`/v3/api-docs`, vérifiée le 21/09) attend `lang`
en **paramètre de requête**, pas `language` en form-data. Le backend recevait
donc une requête sans langue reconnaissable et retombait sur son défaut
(français) — sans jamais renvoyer d'erreur, puisque la requête était
syntaxiquement valide.

Le motif fautif venait de `_demander_ia` (le mode direct, sans backend), où
`data={"language": ...}` est correct — ce chemin-là accepte bien un champ de
formulaire. Copié tel quel vers `_demander_backend`, il devenait faux sur le
nom ET sur l'emplacement.

**Correctif** (21/09, mesuré à 11:48) :

```python
params={"lang": langue, "tts": True}
```

**Leçon.** Un contrat d'API « à valider contre le service réel » (comme le
disait l'ancien commentaire de `_demander_backend`) doit être revalidé après
CHAQUE changement de endpoint, pas seulement à l'écriture initiale. Un champ
mal placé ne casse rien de visible : il dégrade silencieusement vers un
comportement par défaut plausible.

---

## 2. La borne s'éteignait au lieu de répondre

**Symptôme.** Le texte de la réponse s'affichait, puis un appui sur MARCHE —
pour couper la parole ou relancer — éteignait la borne au lieu d'agir sur la
réponse en cours. Relevé le 21/09 : réponse affichée à 14:16:44, borne
éteinte à 14:17:18, audio jamais joué.

**Cause.** Le texte arrive du serveur bien avant l'audio : la synthèse prend
une vingtaine de secondes de plus. Pendant cette fenêtre, `lecteur.parle` est
encore faux (rien ne joue), donc `_appui` tombait dans le `else` de la
branche MARCHE — celle qui éteint.

**Correctif** (`etat.py`) : un compteur de génération (`_generation`). Chaque
échange retient son numéro et vérifie qu'il est toujours le courant avant de
toucher à l'écran ou au son ; `_echange_en_cours()` détecte la fenêtre texte-
affiché-mais-pas-encore-parlé via le fil `_traiter` (`_fil.is_alive()`),
indépendamment de l'état affiché. Un appui dans cette fenêtre appelle
`_interrompre()` au lieu d'`eteindre()`.

**Leçon.** L'état affiché (`REPONSE`) et l'activité réelle (le fil qui parle
encore) sont deux choses différentes dès qu'un flux réseau est en jeu. Un
drapeau booléen partagé ne suffit pas non plus : un nouvel échange le
remettrait à zéro pendant que l'ancien tourne encore, qui se croirait de
nouveau légitime.

---

## 3. Le capteur de présence attendait 5 secondes avant de réagir

**Symptôme.** Le capteur détectait bien une approche, mais le bip et le
message de bienvenue arrivaient jusqu'à 5 secondes plus tard — un délai
insupportable pour un geste censé être un réflexe. Mesuré le 22/09 :
présence détectée à 11:16:14, accueil à 11:16:19.

**Cause.** `allumer()` appelait `self.serveur.nouvelle_session()` en tout
premier, AVANT le bip. Cet appel HTTP attend jusqu'à `TIMEOUT_CONNEXION`
(5 s par défaut) avant d'abandonner si le backend est lent ou injoignable —
ce qui était le cas au moment du test (voir §... backend, plus bas). Le
bouton MARCHE avait le même défaut, juste moins visible : personne n'attend
un allumage instantané d'un bouton qu'on vient de presser soi-même, mais on
l'attend d'un capteur.

**Correctif** (`etat.py`, `allumer()`) : le bip et `_aller(REPOS, "Bienvenue…")`
passent en premier ; `nouvelle_session()` part dans un fil séparé. Si la
session n'est pas prête au moment où l'usager parle, `_demander_backend`
(`client.py`) en rouvre une à la volée — rien n'est perdu, seulement
déplacé hors du chemin critique de l'allumage.

**Leçon.** Un appel réseau bloquant dans un chemin qui doit réagir vite se
voit d'autant plus qu'il est déclenché par un geste automatique (capteur)
que par un geste volontaire (bouton) — le même code peut être « acceptable »
et « inacceptable » selon qui l'appelle.

---

## 4. Le gain du micro : discret ne coûte rien, saturé ruine tout

Traité en détail dans [`arecord.md`](arecord.md) — pas dupliqué ici. Un seul
chiffre à retenir pour ne pas y retourner : un signal saturé fait passer le
WER du modèle wolof de **0,043 à 0,630**. Un micro trop bas ne coûte presque
rien. On règle donc le gain BAS, jamais fort, et on surveille l'écrêtage au
journal plutôt que d'ajouter un contrôle automatique de gain — mesuré comme
aggravant (§4 d'`arecord.md`).

---

## 5. La sortie audio HDMI entre en contention avec PipeWire

**Symptôme.** `aplay` échouait avec `Device or resource busy` sur
`plughw:0,0` (HDMI), de façon intermittente — surtout dans la première
seconde après un redémarrage du service. Observé le 22/09 : les deux
messages de bienvenue avaient échoué ainsi à l'allumage, sans jouer.

**Cause probable.** Raspberry Pi OS Bookworm tourne sous PipeWire
(`wireplumber` tient le contrôle des cartes ALSA pour la session graphique).
Juste après un démarrage, ou pendant une sonde du navigateur kiosque, la
carte HDMI peut être brièvement retenue avant de se libérer. Un appel `aplay`
qui tombe pile sur cette fenêtre échoue, alors qu'un appel une fraction de
seconde plus tard réussirait sans rien changer d'autre — confirmé : un test
manuel juste après l'échec du service a fonctionné du premier coup.

**Correctif** (`audio.py`, `Lecteur._jouer`) : jusqu'à 3 tentatives, avec
300 ms d'attente entre chacune, mais **seulement** si le message d'erreur
contient « busy ». Une vraie coupure (bouton MARCHE pressé pendant la
lecture, par exemple) ne déclenche pas de reprise : `aplay` y échoue avec
`Interrupted system call`, pas `busy`, et c'est un arrêt voulu, pas une
contention à ignorer.

**Statut : absorbé, pas éliminé.** La reprise automatique a suffi à chaque
test depuis. La cause exacte de la contention (quel processus, quel
déclencheur précis) n'a pas été isolée plus finement — voir §8
d'`arecord.md` sur PipeWire, jamais exploré pour de vrai.

---

## 6. `.env` : un caractère invisible peut casser une requête sans erreur claire

**Symptôme.** Chaque tentative d'ouverture de conversation échouait avec
`400 Bad Request`, message générique (`"Requête invalide."`), sans indication
du champ en cause.

**Cause.** `ORGANIZATION_ID` contenait un caractère parasite (`§`) collé à la
fin de l'UUID, invisible à la lecture rapide d'un fichier `.env`. Confirmé en
rejouant la même requête avec et sans le caractère : `400` contre `201`.

**Leçon.** Un test qui ne vérifie que la JOIGNABILITÉ du serveur
(`/actuator/health`, utilisé par `outils/tester_materiel.py --reseau`) ne
détecte pas un identifiant corrompu — celui-ci n'est utilisé que lors d'un
VRAI appel métier (`POST .../conversations`). Un `.env` qui « passe » le test
réseau n'est pas nécessairement un `.env` correct de bout en bout.

---

## 7. Un `.env` réécrit à la main peut changer un chiffre sans qu'on le voie

**Symptôme.** Après une reconfiguration du service IA, le backend échouait
avec `connection timed out after 5000 ms: /192.162.2.108:8008`.

**Cause.** Coquille dans l'adresse IP : `192.16`**`2`**`.2.108` au lieu de
`192.16`**`8`**`.2.108`. Confirmé par ping : l'adresse fautive ne répondait
pas du tout, la bonne répondait en 5–6 ms.

**Leçon.** Une IP mal tapée ne donne presque jamais une erreur qui nomme le
problème — elle donne un timeout générique, identique à celui d'un vrai
service éteint. Devant un timeout réseau, comparer l'adresse configurée
caractère par caractère avant de chercher plus loin.

---

## 8. Le service systemd ne démarrait jamais, sans rapport avec le code

**Symptôme.** `tontuma-borne.service` restait en `activating (auto-restart)`
en boucle, `status=200/CHDIR`.

**Cause.** Le projet avait été déplacé sous `/home/raspberry/Desktop/...`,
mais `/home/raspberry` était en `700` (`drwx------`) : l'utilisateur système
`tontuma`, sous lequel tourne le service, n'avait aucun droit de TRAVERSER ce
dossier pour atteindre le projet — même si le dossier du projet lui-même
était grand ouvert.

**Correctif** : `chmod o+x /home/raspberry` — un bit d'exécution suffit à
traverser un dossier sans en lister le contenu ; ça n'expose donc pas les
fichiers personnels de `raspberry`, seulement le passage vers un sous-dossier
dont `tontuma` connaît déjà le chemin exact.

**Leçon.** L'installateur (`installer.sh`) suppose un déploiement sous
`/opt/tontuma-borne` (voir sa version dans le dépôt) où ce problème ne se
pose pas. Un déploiement ailleurs — comme ici, sur le bureau d'un compte de
développement — doit vérifier toute la chaîne de permissions jusqu'à `/`,
pas seulement le dossier du projet.

---

| Document | |
|---|---|
| [`README.md`](README.md) | architecture, installation, état actuel du projet |
| [`MATERIEL.md`](MATERIEL.md) | câblage, liste d'achat |
| [`arecord.md`](arecord.md) | captation audio, réglage du gain (détail de l'incident §4 ci-dessus) |
