#!/usr/bin/env bash
# One-shot bootstrap for a fresh Raspberry Pi OS install.
#
# What it does:
#  - installs system deps (python3, build tools, sqlite, libgpiod for blinka)
#  - installs `uv` for the greenhouse service user
#  - creates the `greenhouse` system user with gpio/spi/i2c access
#  - clones (or pulls) the repo into /opt/greenhouse
#  - runs `uv sync` to materialise the venv
#  - installs and enables the systemd unit
#
# Usage on the Pi (as a sudoer user, NOT as root):
#   curl -fsSL https://raw.githubusercontent.com/<org>/greenhouse/main/deploy/bootstrap.sh | bash
# or, after cloning:
#   sudo bash deploy/bootstrap.sh

set -euo pipefail

REPO_URL="${GREENHOUSE_REPO_URL:-https://github.com/firstone/greenhouse.git}"
INSTALL_DIR="${GREENHOUSE_INSTALL_DIR:-/opt/greenhouse}"
SERVICE_USER="greenhouse"
DB_DIR="/var/lib/greenhouse"
UNIT_NAME="greenhouse.service"

log() { printf "\033[1;32m[bootstrap]\033[0m %s\n" "$*"; }
err() { printf "\033[1;31m[bootstrap]\033[0m %s\n" "$*" >&2; }

if [[ $EUID -ne 0 ]]; then
    err "Re-run with sudo: sudo bash deploy/bootstrap.sh"
    exit 1
fi

log "Updating apt and installing system deps"
apt-get update -y
apt-get install -y --no-install-recommends \
    python3 python3-venv python3-dev \
    build-essential pkg-config \
    git curl ca-certificates \
    sqlite3 \
    libgpiod-dev \
    i2c-tools

# Enable SPI for the MCP3008 if it isn't already. raspi-config keeps state in
# /boot/firmware/config.txt on bookworm, /boot/config.txt on older images.
CONFIG_TXT=""
for candidate in /boot/firmware/config.txt /boot/config.txt; do
    if [[ -f $candidate ]]; then
        CONFIG_TXT=$candidate
        break
    fi
done
if [[ -n $CONFIG_TXT ]]; then
    if ! grep -q '^dtparam=spi=on' "$CONFIG_TXT"; then
        log "Enabling SPI in $CONFIG_TXT (reboot required)"
        echo 'dtparam=spi=on' >> "$CONFIG_TXT"
    fi
fi

log "Creating service user '$SERVICE_USER'"
if ! id -u "$SERVICE_USER" >/dev/null 2>&1; then
    useradd --system --create-home --shell /usr/sbin/nologin "$SERVICE_USER"
fi
# Add to the hardware-access groups. These exist on Raspberry Pi OS.
for grp in gpio spi i2c; do
    if getent group "$grp" >/dev/null; then
        usermod -aG "$grp" "$SERVICE_USER"
    fi
done

log "Installing uv"
if ! command -v uv >/dev/null 2>&1; then
    curl -LsSf https://astral.sh/uv/install.sh | UV_INSTALL_DIR=/usr/local/bin sh
fi
command -v uv >/dev/null || { err "uv install failed"; exit 1; }

log "Cloning or updating repo at $INSTALL_DIR"
if [[ -d $INSTALL_DIR/.git ]]; then
    git -C "$INSTALL_DIR" pull --ff-only
else
    git clone "$REPO_URL" "$INSTALL_DIR"
fi
chown -R "$SERVICE_USER:$SERVICE_USER" "$INSTALL_DIR"

log "Preparing database directory at $DB_DIR"
mkdir -p "$DB_DIR"
chown "$SERVICE_USER:$SERVICE_USER" "$DB_DIR"

log "Materialising venv with uv sync"
sudo -u "$SERVICE_USER" sh -c "cd $INSTALL_DIR && uv sync"

log "Installing systemd unit"
install -m 0644 "$INSTALL_DIR/deploy/greenhouse.service" "/etc/systemd/system/$UNIT_NAME"
systemctl daemon-reload
systemctl enable "$UNIT_NAME"
systemctl restart "$UNIT_NAME"

log "Status:"
systemctl --no-pager --full status "$UNIT_NAME" || true

log "Done. Logs: journalctl -u $UNIT_NAME -f"
log "If SPI was just enabled for the first time, reboot the Pi: sudo reboot"
