# Get Active

A small personal dashboard for getting more active, gradually and safely.

- `garmin_sync.py` pulls your own data from Garmin's official Personal API into CSV files.
- `app.py` is a small Flask dashboard: today's push / normal / take-it-easy call (from resting HR, HRV and sleep),
  this week's active minutes vs. the plan, trends, and a log for strength sessions and how you felt.
- `run_sync.sh` runs the sync and backs the CSVs up to a private data repo (location and account columns removed).
- `setup.sh` sets all of this up on a fresh Ubuntu 24.04 droplet: updates, firewall, swap, Caddy with HTTPS and a login,
  systemd services, and a sync four times a day.

No secrets live in this repo. The Garmin key is stored on the server in `/etc/active/garmin_api_key`,
readable only by root and the app's service user.

## Install (as root on the droplet)

    curl -fsSL https://raw.githubusercontent.com/kdhasty/get-active/main/setup.sh | bash

## Handy commands on the server

    systemctl status active-web           # is the dashboard running?
    systemctl start active-sync           # sync right now
    journalctl -u active-sync -n 30       # last sync's output
    nano /opt/active/app/plan.py          # weekly sessions and strength workouts
    cd /opt/active/app && git pull && systemctl restart active-web   # update the app
