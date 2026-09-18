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
  chromium-browser \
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

# ── Services ────────────────────────────────────────────────────────────────
info "Services systemd"
sed "s#/opt/tontuma-borne#$RACINE#g; s#User=tontuma#User=$UTILISATEUR#; s#Group=tontuma#Group=$UTILISATEUR#" \
    "$RACINE/scripts/tontuma-borne.service"   > /etc/systemd/system/tontuma-borne.service
sed "s#/opt/tontuma-borne#$RACINE#g; s#User=tontuma#User=$UTILISATEUR#; s#Group=tontuma#Group=$UTILISATEUR#" \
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

  L'affichage (tontuma-kiosque) n'est PAS activé au démarrage : la session
  Wayland de Raspberry Pi OS varie selon l'image, et les deux variables
  d'environnement du service doivent correspondre à la vôtre. Voir README.md §5.

FIN
