#!/usr/bin/env bash
# One-time setup on the Raspberry Pi (Raspberry Pi OS with desktop, Bookworm or newer).
# Run from the repository folder as the normal desktop user (e.g. "pi"):
#   ./deploy/install.sh
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="${SUDO_USER:-$USER}"
RUN_HOME="$(getent passwd "$RUN_USER" | cut -d: -f6)"
TIMEZONE="${TIMEZONE:-Europe/Berlin}"

if [ "$RUN_USER" = "root" ]; then
  echo "Please run as the desktop user (e.g. pi), not as root." >&2
  exit 1
fi

echo "==> Installing packages"
sudo apt-get update
sudo apt-get install -y python3 python3-requests curl fonts-noto-color-emoji wlr-randr x11-xserver-utils
sudo apt-get install -y chromium || sudo apt-get install -y chromium-browser

echo "==> Time zone: $TIMEZONE"
sudo timedatectl set-timezone "$TIMEZONE"

echo "==> Config"
if [ ! -f "$APP_DIR/config.toml" ]; then
  cp "$APP_DIR/config.example.toml" "$APP_DIR/config.toml"
  echo "    Created config.toml - edit it with your room and Microsoft 365 details!"
fi
chmod 600 "$APP_DIR/config.toml"

echo "==> systemd service (room-monitor)"
sudo tee /etc/systemd/system/room-monitor.service >/dev/null <<EOF
[Unit]
Description=Meeting room availability display (Microsoft Graph)
After=network-online.target
Wants=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$APP_DIR
ExecStart=/usr/bin/python3 -m room_monitor --config $APP_DIR/config.toml
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now room-monitor.service

echo "==> Kiosk autostart"
chmod +x "$APP_DIR/deploy/kiosk.sh"
mkdir -p "$RUN_HOME/.config/autostart"
cat > "$RUN_HOME/.config/autostart/room-monitor-kiosk.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Raumanzeige
Exec=$APP_DIR/deploy/kiosk.sh
X-GNOME-Autostart-enabled=true
EOF

echo "==> Desktop auto-login + no screen blanking"
if command -v raspi-config >/dev/null; then
  sudo raspi-config nonint do_boot_behaviour B4 || true   # desktop, auto-login
  sudo raspi-config nonint do_blanking 1 || true          # 1 = disable blanking
fi

cat <<EOF

Done.
  1. Edit $APP_DIR/config.toml
  2. Test:    python3 -m room_monitor --check
  3. Restart: sudo systemctl restart room-monitor && sudo reboot
EOF
