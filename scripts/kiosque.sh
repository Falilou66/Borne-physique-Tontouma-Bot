#!/usr/bin/env bash
# Chromium en mode kiosque sur l'écran de la borne.
#
# Le navigateur n'a AUCUNE logique : ni micro, ni boutons, ni appel au serveur
# distant. Il affiche la page servie par le démon, c'est tout.
set -euo pipefail

URL="http://127.0.0.1:${PORT:-8080}/"

# Attendre que le démon serve la page : au démarrage du Pi, Chromium est prêt
# avant lui, et afficherait une page d'erreur qu'aucun usager ne peut recharger
# — l'écran n'est pas tactile et il n'y a pas de clavier.
for _ in $(seq 1 60); do
  curl -sf "http://127.0.0.1:${PORT:-8080}/sante" >/dev/null && break
  sleep 1
done

# Économiseur d'écran et mise en veille : une borne doit rester allumée.
command -v xset >/dev/null && { xset s off; xset -dpms; xset s noblank; } || true
command -v wlr-randr >/dev/null && wlr-randr --output HDMI-A-1 --on || true

exec chromium-browser \
  --kiosk "$URL" \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --disable-features=TranslateUI,Translate \
  --check-for-update-interval=31536000 \
  --hide-scrollbars \
  --autoplay-policy=no-user-gesture-required \
  --overscroll-history-navigation=0 \
  --disable-pinch \
  --incognito
