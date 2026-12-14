#!/usr/bin/env python3
"""
garmin_sync.py - pull your own data from Garmin's official Personal API into CSV files.

Setup (once):
  1. Create a Personal API key in Garmin Connect (web) -> account settings -> Personal API Key.
  2. Save the key in a text file named  garmin_api_key.txt  next to this script
     (just the key, nothing else). Or set the environment variable GARMIN_API_KEY.
  3. Run:  python garmin_sync.py            (first run pulls the last 365 days)
           python garmin_sync.py --days 730 (pull further back on the first run)

Every later run picks up where the last one stopped (and re-checks the last few days,
since Garmin fills some numbers in late). Uses only the Python standard library.

Output (in the  data  folder next to this script):
  daily_summaries.csv  steps, intensity minutes, calories, resting HR, stress, Body Battery...
  sleep.csv            sleep duration, stages, sleep score
  hrv.csv              overnight HRV
  stress.csv           daily stress
  body_battery.csv     daily Body Battery high/low/charged/drained
  activities.csv       every activity (walks, rides, strength...)
  weight.csv           weigh-ins, if you log them
  raw/                 the untouched API responses, in case a column is missing
"""

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://personal.connectapi.garmin.com"
TOKEN_URL = BASE + "/personalapitoken-service/personal-api/personal-api-key/token"

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("GARMIN_DATA_DIR", HERE / "data"))
KEY_FILE = os.environ.get("GARMIN_KEY_FILE", "")
CACHE = DATA / "cache"
RAW = DATA / "raw"
STATE_FILE = DATA / "sync_state.json"

PAUSE_SECONDS = 1.0     # be polite between calls
RECHECK_DAYS = 3        # re-pull the most recent days on every run
CHUNK_DAYS = 28         # date-range size per request
STRESS_CHUNK_DAYS = 7   # stress endpoint rejects long ranges

# name -> (path template, style, chunk size)
#  style "query": ?startDate=..&endDate=..   style "path": {start}/{end} in the URL
DATASETS = {
    "daily_summaries": ("/usersummary-service/v2/dailysummaries", "query", CHUNK_DAYS),
    "sleep":           ("/sleep-service/sleep/dailySleepSummariesByDate", "query", CHUNK_DAYS),
    "hrv":             ("/hrv-service/hrv/daily/{start}/{end}", "path", CHUNK_DAYS),
    "stress":          ("/usersummary-service/stats/stress/daily/{start}/{end}", "path", STRESS_CHUNK_DAYS),
    "body_battery":    ("/wellness-service/wellness/bodyBattery/reports/daily", "query", CHUNK_DAYS),
    "weight":          ("/weight-service/weight/range/{start}/{end}", "path", CHUNK_DAYS),
}

DATE_KEYS = ("calendarDate", "date", "summaryDate", "sleepDate", "summaryDay", "day")


# ---------------------------------------------------------------- helpers

def log(msg):
    print(msg, flush=True)


def read_api_key():
    key = os.environ.get("GARMIN_API_KEY", "").strip()
    if not key and KEY_FILE and Path(KEY_FILE).exists():
        key = Path(KEY_FILE).read_text(encoding="utf-8-sig").strip()
    for name in ("garmin_api_key.txt", "garmin_api_key.txt.txt", "garmin_api_key"):
        key_file = HERE / name
        if not key and key_file.exists():
            key = key_file.read_text(encoding="utf-8-sig").strip()
    if not key:
        sys.exit("No API key found. Put your key in garmin_api_key.txt next to this script "
                 "(or set GARMIN_API_KEY) and run again.")
    return key


def http(method, url, headers, retries=4):
    req = urllib.request.Request(url, method=method, headers=headers)
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return resp.status, resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")[:300]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                wait = 5 * (2 ** attempt)
                log(f"  Garmin says {e.code}; waiting {wait}s and retrying...")
                time.sleep(wait)
                continue
            return e.code, body
        except urllib.error.URLError as e:
            if attempt < retries:
                time.sleep(5 * (2 ** attempt))
                continue
            sys.exit(f"Could not reach Garmin ({e.reason}). Check your internet connection.")
    return 0, ""


def get_token(api_key):
    status, body = http("POST", TOKEN_URL, {"Authorization": f"ApiKey {api_key}",
                                            "Accept": "text/plain, application/json"})
    if status != 200:
        sys.exit(f"Garmin rejected the API key (HTTP {status}). It may be mistyped, deleted "
                 f"or expired - create a new one in Garmin Connect.\n{body}")
    token = body.strip()
    if token.startswith("{"):  # just in case it ever comes back as JSON
        j = json.loads(token)
        token = j.get("access_token") or j.get("accessToken") or j.get("token") or ""
    token = token.strip('"')
    if not token:
        sys.exit("Got an empty token back from Garmin.")
    return token


class Api:
    def __init__(self, token):
        self.token = token

    def get(self, path, params=None):
        url = BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        time.sleep(PAUSE_SECONDS)
        status, body = http("GET", url, {"Authorization": f"Bearer {self.token}",
                                         "Accept": "application/json"})
        if status == 401:
            sys.exit("Garmin returned 401 (not authorized). Your key may have expired.")
        if status == 204 or not body.strip():
            return None
        if status != 200:
            log(f"  ! {path} returned HTTP {status} - skipping this range. {body[:150]}")
            return None
        try:
            return json.loads(body)
        except json.JSONDecodeError:
            log(f"  ! {path} did not return JSON - skipping.")
            return None


def date_chunks(start, end, size):
    cur = start
    while cur <= end:
        stop = min(cur + dt.timedelta(days=size - 1), end)
        yield cur, stop
        cur = stop + dt.timedelta(days=1)


def find_records(payload):
    """Return the list of per-day/per-item dicts inside a response, whatever its wrapper."""
    if payload is None:
        return []
    if isinstance(payload, list):
        if all(isinstance(x, dict) for x in payload):
            return payload
        return []
    if isinstance(payload, dict):
        # prefer the biggest list of dicts found at the top level
        best = []
        for v in payload.values():
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v) and len(v) > len(best):
                best = v
        if best:
            return best
        for v in payload.values():  # one level deeper (e.g. {"data": {"items": [...]}})
            if isinstance(v, dict):
                inner = find_records(v)
                if inner:
                    return inner
        return [payload]
    return []


def flatten(obj, prefix="", out=None):
    """Nested dicts -> dotted columns. Long lists (time series) are dropped; short ones kept as JSON."""
    if out is None:
        out = {}
    for k, v in obj.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            flatten(v, key + ".", out)
        elif isinstance(v, list):
            if len(v) <= 10:
                out[key] = json.dumps(v, separators=(",", ":"))
        else:
            out[key] = v
    return out


def record_key(row, name):
    if name == "activities":
        return str(row.get("activityId") or row.get("summaryId") or json.dumps(row, sort_keys=True)[:200])
    for k in DATE_KEYS:
        if row.get(k):
            return str(row[k])
    # look for a dotted date column, e.g. "dailySleepDTO.calendarDate"
    for k, v in row.items():
        if k.split(".")[-1] in DATE_KEYS and v:
            return str(v)
    return json.dumps(row, sort_keys=True)[:200]


def load_cache(name):
    f = CACHE / f"{name}.json"
    if f.exists():
        return json.loads(f.read_text(encoding="utf-8"))
    return {}


def save_dataset(name, rows):
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{name}.json").write_text(json.dumps(rows), encoding="utf-8")
    if not rows:
        return
    cols = []
    seen = set()
    for r in rows.values():
        for c in r:
            if c not in seen:
                seen.add(c)
                cols.append(c)
    # put date/id-ish columns first
    first = [c for c in cols if c.split(".")[-1] in DATE_KEYS + ("activityId", "activityName", "startTimeLocal")]
    cols = first + [c for c in cols if c not in first]
    out = DATA / f"{name}.csv"
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for k in sorted(rows):
            w.writerow(rows[k])


def save_raw(name, start, end, payload):
    d = RAW / name
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{start}_{end}.json").write_text(json.dumps(payload, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- sync

def sync_range_dataset(api, name, start, end):
    path_t, style, size = DATASETS[name]
    rows = load_cache(name)
    added = 0
    for a, b in date_chunks(start, end, size):
        if style == "query":
            payload = api.get(path_t, {"startDate": a.isoformat(), "endDate": b.isoformat()})
        else:
            payload = api.get(path_t.format(start=a.isoformat(), end=b.isoformat()))
        if payload is None:
            continue
        save_raw(name, a, b, payload)
        for rec in find_records(payload):
            flat = flatten(rec)
            rows[record_key(flat, name)] = flat
            added += 1
    save_dataset(name, rows)
    log(f"  {name}: {added} records this run, {len(rows)} total")


def sync_activities(api, start, end):
    rows = load_cache("activities")
    offset, page, added = 0, 100, 0
    while True:
        payload = api.get("/activitylist-service/activities/search/activities", {
            "startDate": start.isoformat(), "endDate": end.isoformat(),
            "start": offset, "limit": page, "sortOrder": "asc"})
        recs = find_records(payload)
        if not recs:
            break
        save_raw("activities", start, f"{end}_offset{offset}", payload)
        for rec in recs:
            flat = flatten(rec)
            rows[record_key(flat, "activities")] = flat
            added += 1
        if len(recs) < page:
            break
        offset += page
    save_dataset("activities", rows)
    log(f"  activities: {added} records this run, {len(rows)} total")


def main():
    ap = argparse.ArgumentParser(description="Sync your Garmin data to CSV files.")
    ap.add_argument("--days", type=int, default=365,
                    help="how far back to go on the first run (default 365)")
    ap.add_argument("--full", action="store_true",
                    help="ignore the last sync date and re-pull the whole --days window")
    args = ap.parse_args()

    DATA.mkdir(parents=True, exist_ok=True)
    today = dt.date.today()
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}

    if state.get("last_synced") and not args.full:
        start = dt.date.fromisoformat(state["last_synced"]) - dt.timedelta(days=RECHECK_DAYS)
    else:
        start = today - dt.timedelta(days=args.days)
    log(f"Syncing {start} to {today}...")

    api = Api(get_token(read_api_key()))
    for name in DATASETS:
        sync_range_dataset(api, name, start, today)
    sync_activities(api, start, today)
    zones = api.get("/biometric-service/heartRateZones/v2")
    if zones is not None:
        (DATA / "hr_zones.json").write_text(json.dumps(zones, indent=1), encoding="utf-8")
        log("  heart-rate zones saved")

    state["last_synced"] = today.isoformat()
    state["last_run"] = dt.datetime.now().isoformat(timespec="seconds")
    STATE_FILE.write_text(json.dumps(state, indent=1))
    log(f"Done. Files are in: {DATA}")


if __name__ == "__main__":
    main()
