#!/usr/bin/env bash
# Installation de la borne sur un Raspberry Pi 5 (Raspberry Pi OS Bookworm).
#
#   git clone <dépôt> /opt/tontuma-borne
#   cd /opt/tontuma-borne && sudo ./scripts/installer.sh
#
# Idempotent : relançable sans rien casser.
set -euo pipefail

RACINE="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UTILISATEUR="${UTILISATEUR:-tontuma}"

info() { printf '\033[1m▸ %s\033[0m\n' "$*"; }
avert() { printf '\033[33m⚠ %s\033[0m\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "À lancer avec sudo."; exit 1; }

# ── Le modèle de Pi décide de tout ──────────────────────────────────────────
MODELE="$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo inconnu)"
info "Machine : $MODELE"
case "$MODELE" in
  *"Raspberry Pi 5"*) ;;
  *"Raspberry Pi"*)
     avert "Ce projet vise le Pi 5. Sur un modèle antérieur le GPIO diffère et"
     avert "gpiozero n'utilisera pas le même pilote — à vérifier." ;;
  *) avert "Machine non reconnue : le GPIO sera probablement indisponible." ;;
esac

# ── Paquets système ─────────────────────────────────────────────────────────
info "Paquets système"
apt-get update -qq
apt-get install -y -qq \
  python3 python3-venv python3-pip \
  alsa-utils \
  chromium \
  curl \
  python3-lgpio

# ── Utilisateur de service ──────────────────────────────────────────────────
if ! id "$UTILISATEUR" >/dev/null 2>&1; then
  info "Création de l'utilisateur $UTILISATEUR"
  useradd --system --create-home --shell /usr/sbin/nologin "$UTILISATEUR"
fi
# audio pour ALSA, gpio pour les boutons, video/render pour l'écran.
usermod -aG audio,gpio,video,render "$UTILISATEUR"

# ── Environnement Python ────────────────────────────────────────────────────
info "Environnement Python"
if [ ! -d "$RACINE/venv" ]; then
  # --system-site-packages : python3-lgpio vient du système, le compiler dans
  # un venv échoue sur un Pi sans chaîne de compilation.
  python3 -m venv --system-site-packages "$RACINE/venv"
fi
"$RACINE/venv/bin/pip" install --quiet --upgrade pip
"$RACINE/venv/bin/pip" install --quiet -r "$RACINE/requirements.txt"

# ── Configuration ───────────────────────────────────────────────────────────
if [ ! -f "$RACINE/.env" ]; then
  cp "$RACINE/.env.example" "$RACINE/.env"
  avert "Fichier .env créé. RENSEIGNEZ ORGANIZATION_ID et l'adresse du serveur"
  avert "avant de démarrer : la borne refusera de se lancer sans organisation."
fi
mkdir -p "$RACINE/journal"
chown -R "$UTILISATEUR:$UTILISATEUR" "$RACINE"

# ── Veille de l'écran ───────────────────────────────────────────────────────
# Une borne doit rester allumée, et ce n'est plus seulement une question
# d'image : quand le son sort par l'HDMI, un écran en veille rend la borne
# MUETTE. Le symptôme est pénible — tout fonctionne, les journaux sont
# propres, mais personne n'entend rien.
#
# `xset` ne convient pas ici. Pi OS récent tourne sous Wayland (labwc), où il
# n'agit que sur les clients Xwayland, pas sur le compositeur — il rend 0 et
# ne fait rien. La veille y est portée par `swayidle`, lancé depuis
# l'autostart de labwc.
#
# `raspi-config` connaît les trois cas (wayfire, labwc, X11) et pose le
# réglage au bon endroit. On passe par lui plutôt que d'éditer nous-mêmes un
# fichier de configuration dont l'emplacement change d'une version à l'autre.
if command -v raspi-config >/dev/null; then
  if [ "$(raspi-config nonint get_blanking)" = "0" ]; then
    info "Désactivation de la veille de l'écran"
    raspi-config nonint do_blanking 1
    avert "Un redémarrage est nécessaire pour que la veille soit vraiment coupée."
  else
    info "Veille de l'écran déjà désactivée"
  fi
else
  avert "raspi-config absent : vérifiez vous-même que l'écran ne se met pas en veille."
fi

# ── Services ────────────────────────────────────────────────────────────────
info "Services systemd"

# Le navigateur doit s'exécuter sous l'utilisateur connecté au bureau : le
# socket Wayland appartient à cet utilisateur, pas au compte de service.
# L'installateur est lancé avec sudo depuis cette session, donc SUDO_USER le
# désigne ; UTILISATEUR_GRAPHIQUE permet de forcer un autre choix.
GRAPHIQUE="${UTILISATEUR_GRAPHIQUE:-${SUDO_USER:-}}"
if [ -z "$GRAPHIQUE" ] || ! id "$GRAPHIQUE" >/dev/null 2>&1; then
  avert "Session graphique non détectée — vérifiez User et Environment= dans"
  avert "$RACINE/scripts/tontuma-kiosque.service si l'écran reste noir."
  GRAPHIQUE="$UTILISATEUR"
fi
UID_GRAPHIQUE="$(id -u "$GRAPHIQUE")"
WAYLAND="${WAYLAND_DISPLAY:-}"
if [ -z "$WAYLAND" ]; then
  for socket in "/run/user/$UID_GRAPHIQUE"/wayland-[0-9]*; do
    if [ -S "$socket" ]; then
      WAYLAND="$(basename "$socket")"
      break
    fi
  done
fi
WAYLAND="${WAYLAND:-wayland-0}"
info "Kiosque : $GRAPHIQUE · $WAYLAND · /run/user/$UID_GRAPHIQUE"

sed "s#/opt/tontuma-borne#$RACINE#g; s#User=tontuma#User=$UTILISATEUR#; s#Group=tontuma#Group=$UTILISATEUR#" \
    "$RACINE/scripts/tontuma-borne.service"   > /etc/systemd/system/tontuma-borne.service
sed -e "s#/opt/tontuma-borne#$RACINE#g" \
    -e "s#^User=.*#User=$GRAPHIQUE#" \
    -e "s#^Group=.*#Group=$GRAPHIQUE#" \
    -e "s#^Environment=WAYLAND_DISPLAY=.*#Environment=WAYLAND_DISPLAY=$WAYLAND#" \
    -e "s#^Environment=XDG_RUNTIME_DIR=.*#Environment=XDG_RUNTIME_DIR=/run/user/$UID_GRAPHIQUE#" \
    "$RACINE/scripts/tontuma-kiosque.service" > /etc/systemd/system/tontuma-kiosque.service
systemctl daemon-reload
systemctl enable tontuma-borne.service >/dev/null

cat <<FIN

  Installé dans $RACINE

  1. Renseignez la configuration :   sudo nano $RACINE/.env
     — ORGANIZATION_ID  (l'UUID de la structure, donné par le backend)
     — BACKEND_URL      (l'adresse du serveur)
     — AUDIO_ENTREE / AUDIO_SORTIE   (arecord -l  et  aplay -l)

  2. Vérifiez le matériel AVANT de monter la borne :
        sudo -u $UTILISATEUR $RACINE/venv/bin/python $RACINE/outils/tester_materiel.py

  3. Démarrez :
        sudo systemctl start tontuma-borne
        sudo systemctl start tontuma-kiosque     (une fois la session graphique vérifiée)

  4. Suivez le journal :
        journalctl -u tontuma-borne -f

  L'affichage (tontuma-kiosque) n'est PAS activé au démarrage. Le service a
  été prérempli depuis la session graphique détectée ; si l'écran reste noir,
  vérifiez User et Environment=WAYLAND_DISPLAY/XDG_RUNTIME_DIR dans
  /etc/systemd/system/tontuma-kiosque.service (README.md §5).

FIN
