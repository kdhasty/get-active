#!/bin/bash
# Get Active - one-time server setup for a fresh Ubuntu 24.04 droplet.
# Run as root:   curl -fsSL https://raw.githubusercontent.com/GH_USER/get-active/main/setup.sh | bash
# Safe to run again: it keeps your data and skips steps that are already done.
set -euo pipefail

GH_USER="${GH_USER:-__GH_USER__}"
CODE_REPO="https://github.com/${GH_USER}/get-active.git"
DATA_REPO_NAME="get-active-data"
TZ_NAME="America/Los_Angeles"

APP=/opt/active/app
VENV=/opt/active/venv
STATE=/var/lib/active
ETC=/etc/active

say()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\n\033[1;33m!!  %s\033[0m\n' "$*"; }
ask()  { local p="$1" d="${2:-}" a; read -r -p "$p${d:+ [$d]}: " a </dev/tty; echo "${a:-$d}"; }
ask_secret() { local a; read -r -s -p "$1: " a </dev/tty; echo >&2; echo "$a"; }

[ "$(id -u)" -eq 0 ] || { echo "Please run this as root."; exit 1; }

# ------------------------------------------------------------------ questions
say "A few questions first"
DOMAIN=$(ask "Website address for the dashboard" "dontbehasty.net")
WEB_USER=$(ask "Dashboard login name" "kelly")

if [ ! -s "$ETC/caddy_hash" ]; then
  while :; do
    PW1=$(ask_secret "Choose a dashboard password (typing is hidden)")
    PW2=$(ask_secret "Type it again")
    [ -n "$PW1" ] && [ "$PW1" = "$PW2" ] && break
    echo "Passwords were empty or didn't match - try again."
  done
fi

if [ ! -s "$ETC/garmin_api_key" ]; then
  GKEY=$(ask_secret "Paste your Garmin Personal API key (typing is hidden)")
  [ -n "$GKEY" ] || { echo "No key entered."; exit 1; }
fi

# ------------------------------------------------------------------ system
say "Updating Ubuntu (this can take a few minutes)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get -y -q -o Dpkg::Options::="--force-confdef" -o Dpkg::Options::="--force-confold" upgrade
apt-get -y -q install python3-venv git caddy ufw unattended-upgrades curl

timedatectl set-timezone "$TZ_NAME"
dpkg-reconfigure -f noninteractive unattended-upgrades >/dev/null 2>&1 || true

# The n8n welcome script from the old image, if any is left, would run on every login.
rm -f /etc/profile.d/*n8n* /etc/update-motd.d/*n8n* 2>/dev/null || true

if ! swapon --show | grep -q .; then
  say "Adding 1 GB of swap (helps on a 1 GB droplet)"
  fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

say "Turning on the firewall (SSH and web only)"
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443 >/dev/null
ufw --force enable >/dev/null

# ------------------------------------------------------------------ app
say "Installing the app"
id active >/dev/null 2>&1 || useradd --system --create-home --home-dir "$STATE" --shell /bin/bash active
mkdir -p /opt/active "$STATE/garmin" "$ETC"
if [ -d "$APP/.git" ]; then
  git -C "$APP" pull -q
else
  git clone -q "$CODE_REPO" "$APP"
fi
chmod +x "$APP/run_sync.sh"
[ -d "$VENV" ] || python3 -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q flask gunicorn
chown -R active:active "$STATE"

if [ -n "${GKEY:-}" ]; then
  printf '%s\n' "$GKEY" > "$ETC/garmin_api_key"
fi
chown root:active "$ETC/garmin_api_key"
chmod 640 "$ETC/garmin_api_key"

# ------------------------------------------------------------------ services
cat > /etc/systemd/system/active-web.service <<EOF
[Unit]
Description=Get Active dashboard
After=network.target

[Service]
User=active
WorkingDirectory=$APP
Environment=GARMIN_DATA_DIR=$STATE/garmin
Environment=ACTIVE_STATE_DIR=$STATE
ExecStart=$VENV/bin/gunicorn --workers 1 --threads 4 --bind 127.0.0.1:8000 app:app
Restart=always

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/active-sync.service <<EOF
[Unit]
Description=Get Active - pull Garmin data
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=active
ExecStart=$APP/run_sync.sh
EOF

cat > /etc/systemd/system/active-sync.timer <<EOF
[Unit]
Description=Get Active - pull Garmin data a few times a day

[Timer]
OnCalendar=*-*-* 06:00,12:00,18:00,22:00
Persistent=true
RandomizedDelaySec=10min

[Install]
WantedBy=timers.target
EOF

# ------------------------------------------------------------------ web server + login
if [ -n "${PW1:-}" ]; then
  caddy hash-password --plaintext "$PW1" > "$ETC/caddy_hash"
  chmod 600 "$ETC/caddy_hash"
fi
HASH=$(cat "$ETC/caddy_hash")
cat > /etc/caddy/Caddyfile <<EOF
$DOMAIN, www.$DOMAIN {
	basicauth {
		$WEB_USER $HASH
	}
	encode gzip
	reverse_proxy 127.0.0.1:8000
}
EOF

systemctl daemon-reload
systemctl enable --now active-web.service >/dev/null
systemctl enable --now active-sync.timer >/dev/null
systemctl restart caddy

# ------------------------------------------------------------------ private data repo
if [ ! -d "$STATE/data-repo/.git" ]; then
  say "Connecting the private GitHub data repo"
  sudo -H -u active mkdir -p "$STATE/.ssh"
  [ -f "$STATE/.ssh/id_ed25519" ] || sudo -H -u active ssh-keygen -q -t ed25519 -N "" -C "get-active@$DOMAIN" -f "$STATE/.ssh/id_ed25519"
  sudo -H -u active bash -c "ssh-keyscan -t ed25519 github.com >> '$STATE/.ssh/known_hosts' 2>/dev/null"
  echo
  echo "In GitHub, open your private repo  ${GH_USER}/${DATA_REPO_NAME}"
  echo "  -> Settings -> Deploy keys -> Add deploy key"
  echo "  Title: droplet     Key: the line below     Tick 'Allow write access'"
  echo
  cat "$STATE/.ssh/id_ed25519.pub"
  echo
  read -r -p "Press Enter once the deploy key is added (or type 'skip' to do this later): " ans </dev/tty
  if [ "$ans" != "skip" ]; then
    if sudo -H -u active git clone -q "git@github.com:${GH_USER}/${DATA_REPO_NAME}.git" "$STATE/data-repo"; then
      sudo -H -u active git -C "$STATE/data-repo" config user.name "get-active droplet"
      sudo -H -u active git -C "$STATE/data-repo" config user.email "get-active@$DOMAIN"
      sudo -H -u active git -C "$STATE/data-repo" checkout -q -B main
    else
      warn "Couldn't reach the data repo. Check the deploy key, then run this setup again."
    fi
  fi
fi

# ------------------------------------------------------------------ first sync
say "Pulling your Garmin data (first run takes a minute or two)"
if [ -f "$STATE/garmin/sync_state.json" ]; then
  sudo -H -u active "$APP/run_sync.sh"
else
  sudo -H -u active "$APP/run_sync.sh" --days 365
fi

# ------------------------------------------------------------------ done
MYIP=$(curl -s --max-time 5 http://169.254.169.254/metadata/v1/interfaces/public/0/ipv4/address || true)
DNSIP=$(getent ahostsv4 "$DOMAIN" | awk 'NR==1{print $1}')
say "All set"
echo "Dashboard:  https://$DOMAIN   (login: $WEB_USER)"
echo "Data syncs at 6am, noon, 6pm and 10pm Pacific, or use the Sync now button."
if [ -n "$MYIP" ] && [ "$DNSIP" != "$MYIP" ]; then
  warn "$DOMAIN points to '${DNSIP:-nothing}', but this server is $MYIP."
  warn "Update the domain's A record to $MYIP; the secure certificate will follow automatically."
fi
