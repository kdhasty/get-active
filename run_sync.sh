#!/bin/bash
# Pull new Garmin data, then back it up to the private data repo (if one is set up).
# Runs as the 'active' user, from the systemd timer or the dashboard's "Sync now" button.
set -uo pipefail
APP=/opt/active/app
STATE=/var/lib/active
LOCK=$STATE/sync.lock
exec 9>"$LOCK"
flock -n 9 || { echo "A sync is already running."; exit 0; }

export GARMIN_DATA_DIR=$STATE/garmin
export GARMIN_KEY_FILE=/etc/active/garmin_api_key
/opt/active/venv/bin/python "$APP/garmin_sync.py" "$@" || exit 1

REPO=$STATE/data-repo
if [ -d "$REPO/.git" ]; then
  /opt/active/venv/bin/python "$APP/export_data.py" "$GARMIN_DATA_DIR" "$REPO"
  cd "$REPO"
  git add -A
  if ! git diff --cached --quiet; then
    git commit -qm "Sync $(date '+%Y-%m-%d %H:%M')"
    git push -q origin HEAD || echo "Warning: could not push to GitHub."
  fi
fi
echo "Sync finished $(date '+%Y-%m-%d %H:%M')"
