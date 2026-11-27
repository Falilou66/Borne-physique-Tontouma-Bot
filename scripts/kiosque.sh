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

# Au boot, le service peut démarrer avant la session graphique : sans socket
# Wayland, Chromium s'ouvrait en X11 ou n'apparaissait pas du tout.
if [ -n "${WAYLAND_DISPLAY:-}" ] && [ -n "${XDG_RUNTIME_DIR:-}" ]; then
  for _ in $(seq 1 60); do
    [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ] && break
    sleep 1
  done
fi

# Veille de l'écran : une borne doit rester allumée — et depuis que le son
# peut sortir par l'HDMI, un écran endormi la rend aussi MUETTE.
#
# Le réglage durable est posé par l'installeur, via `raspi-config`. Ici on ne
# fait que ce qui a du sens à chaque démarrage.
#
# `xset` ne vaut que pour une session X11 : sous Wayland (labwc sur Pi OS
# récent) il n'agit que sur les clients Xwayland, pas sur le compositeur.
# L'appeler inconditionnellement donnait l'illusion que la veille était
# traitée alors qu'il ne se passait rien.
if [ "${XDG_SESSION_TYPE:-}" = "x11" ]; then
  xset s off; xset -dpms; xset s noblank
fi

# Sous labwc, c'est `swayidle` qui éteint l'écran. S'il tourne, le réglage n'a
# pas été posé — on le dit, plutôt que de laisser l'écran s'éteindre en
# service sans que personne ne sache pourquoi.
if pgrep -x swayidle >/dev/null 2>&1; then
  echo "kiosque : swayidle tourne — l'écran finira par s'éteindre, et le son" >&2
  echo "          avec lui si la sortie est l'HDMI. Corriger avec :" >&2
  echo "          sudo raspi-config nonint do_blanking 1  puis redémarrer." >&2
fi

# Rallumer la sortie au cas où elle serait déjà éteinte au lancement.
command -v wlr-randr >/dev/null && wlr-randr --output HDMI-A-1 --on || true

# Sur Bookworm, `chromium-browser` est devenu un paquet de transition : il peut
# être installé sans fournir le binaire du même nom, seul `chromium` existe
# alors. Un `exec chromium-browser` direct rendait le service en boucle sur
# `status=127`, sans que l'écran n'affiche jamais la borne.
CHROMIUM=""
for candidat in chromium-browser chromium; do
  if command -v "$candidat" >/dev/null 2>&1; then
    CHROMIUM="$(command -v "$candidat")"
    break
  fi
done
if [ -z "$CHROMIUM" ]; then
  echo "kiosque : Chromium introuvable — installez le paquet chromium" >&2
  exit 1
fi

# Chromium démarre sur X11 par défaut. Sans XDG_SESSION_TYPE ni indication
# Ozone dans l'environnement du service, il échouait avec « Missing X server
# or $DISPLAY » alors que le socket Wayland était pourtant bien accessible.
OPTIONS=()
if [ -n "${WAYLAND_DISPLAY:-}" ] && [ -n "${XDG_RUNTIME_DIR:-}" ] \
   && [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ]; then
  export XDG_SESSION_TYPE=wayland
  OPTIONS+=(--ozone-platform=wayland)
fi

# Profil dédié, remis à zéro à CHAQUE lancement : un profil conservé d'une
# session précédente rouvrait la fenêtre en ~960 px au lieu du plein écran,
# même avec `--kiosk` (mesuré sur la borne).
PROFIL="${XDG_RUNTIME_DIR:-/tmp}/tontuma-kiosk"
rm -rf "$PROFIL"
mkdir -p "$PROFIL"

exec "$CHROMIUM" "${OPTIONS[@]}" \
  --user-data-dir="$PROFIL" \
  --no-first-run \
  --no-default-browser-check \
  --start-fullscreen \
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
