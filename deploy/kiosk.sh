#!/usr/bin/env bash
# Starts the full-screen display on the Raspberry Pi desktop.
# Both HDMI outputs are mirrored so each door screen shows the same page.
#   MIRROR=0 deploy/kiosk.sh   -> don't touch the display layout
set -u

URL="${URL:-http://127.0.0.1:8080/}"
MIRROR="${MIRROR:-1}"

log() { echo "[kiosk] $*"; }

# 1. Wait until the local room-monitor service answers (max ~2 min).
for _ in $(seq 1 60); do
  curl -fs "${URL%/}/healthz" >/dev/null 2>&1 && break
  sleep 2
done

# 2. Mirror the two screens.
if [ "$MIRROR" = "1" ]; then
  if [ -n "${WAYLAND_DISPLAY:-}" ] && command -v wlr-randr >/dev/null; then
    # Wayland (Raspberry Pi OS Bookworm / Trixie): put every output at 0,0 with
    # the first output's resolution -> both screens show the same content.
    mapfile -t OUTPUTS < <(wlr-randr | awk '/^[^ ]/ {print $1}')
    MODE=$(wlr-randr | awk -v o="${OUTPUTS[0]:-}" '
      /^[^ ]/ {cur=($1==o)} cur && /current/ {print $1; exit}')
    for out in "${OUTPUTS[@]}"; do
      log "output $out -> pos 0,0 mode ${MODE:-auto}"
      if [ -n "$MODE" ]; then
        wlr-randr --output "$out" --on --pos 0,0 --mode "$MODE" \
          || wlr-randr --output "$out" --on --pos 0,0
      else
        wlr-randr --output "$out" --on --pos 0,0
      fi
    done
  elif [ -n "${DISPLAY:-}" ] && command -v xrandr >/dev/null; then
    # X11
    mapfile -t OUTPUTS < <(xrandr | awk '/ connected/ {print $1}')
    for out in "${OUTPUTS[@]:1}"; do
      log "output $out -> same as ${OUTPUTS[0]}"
      xrandr --output "$out" --auto --same-as "${OUTPUTS[0]}"
    done
    xset s off; xset -dpms; xset s noblank
  fi
fi

# 3. Start Chromium in kiosk mode (restart it if it ever crashes).
BROWSER=$(command -v chromium-browser || command -v chromium)
if [ -z "$BROWSER" ]; then
  log "Chromium not found (sudo apt install chromium)"; exit 1
fi
PROFILE="$HOME/.cache/room-monitor-chromium"

while true; do
  # Remove "Chromium didn't shut down correctly" bubble after power loss.
  sed -i 's/"exited_cleanly":false/"exited_cleanly":true/; s/"exit_type":"Crashed"/"exit_type":"Normal"/' \
    "$PROFILE/Default/Preferences" 2>/dev/null || true
  "$BROWSER" \
    --kiosk --noerrdialogs --disable-infobars --no-first-run \
    --disable-pinch --touch-events=enabled \
    --disable-session-crashed-bubble --disable-translate \
    --disable-features=Translate,TouchpadOverscrollHistoryNavigation \
    --check-for-update-interval=31536000 --overscroll-history-navigation=0 \
    --ozone-platform-hint=auto --lang=de \
    --user-data-dir="$PROFILE" \
    "$URL"
  log "Chromium exited, restarting in 5 s"
  sleep 5
done
