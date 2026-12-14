"""
Get Active - a small personal dashboard on top of the Garmin sync data.

Reads the CSVs that garmin_sync.py writes, plus a little SQLite log for things
Garmin doesn't capture (strength sessions, how you felt). Login is handled by
Caddy in front of this app, so the app itself listens on localhost only.
"""

import csv
import datetime as dt
import json
import os
import sqlite3
import statistics
import subprocess
from pathlib import Path

from flask import Flask, redirect, render_template, request, url_for

DATA = Path(os.environ.get("GARMIN_DATA_DIR", Path(__file__).parent / "data"))
STATE = Path(os.environ.get("ACTIVE_STATE_DIR", DATA.parent))
DB = STATE / "log.db"

app = Flask(__name__)

# ------------------------------------------------------------------ plan

import plan as P

WALK_TYPES = {"walking", "hiking", "casual_walking", "speed_walking"}
RIDE_TYPES = {"cycling", "indoor_cycling", "virtual_ride", "road_biking", "mountain_biking",
              "gravel_cycling", "e_bike_fitness", "e_bike_mountain"}
STRENGTH_TYPES = {"strength_training"}


def week_start(d):
    return d - dt.timedelta(days=d.weekday())


def plan_week(monday):
    """Return (index, week) for the plan week starting on this Monday, or (None, None)."""
    start = dt.date.fromisoformat(P.PLAN_START)
    i = (monday - start).days // 7
    if 0 <= i < len(P.WEEKS):
        return i, P.WEEKS[i]
    return None, None


def checks_for(monday):
    with db() as con:
        return {k for (k,) in con.execute("select key from checks where week=? and done=1", (monday.isoformat(),))}


def week_status(monday, acts):
    """Checklist for one plan week: which sessions are done (from Garmin or ticked by hand)."""
    idx, wk = plan_week(monday)
    if wk is None:
        return None
    days = {(monday + dt.timedelta(days=i)).isoformat() for i in range(7)}
    garmin = [a for a in acts if a["day"] in days and a["source"] == "garmin" and a["minutes"] >= 10]
    counts = {
        "walk": sorted([a for a in garmin if a["type"] in WALK_TYPES], key=lambda a: a["day"]),
        "ride": sorted([a for a in garmin if a["type"] in RIDE_TYPES], key=lambda a: a["day"]),
        "strength": sorted([a for a in garmin if a["type"] in STRENGTH_TYPES], key=lambda a: a["day"]),
    }
    ticked = checks_for(monday)
    used = {"walk": 0, "ride": 0, "strength": 0}
    sessions, credit = [], 0
    for s in wk["sessions"]:
        item = dict(s)
        kind = s["kind"]
        if s["kind"] == "strength":
            ex_ids = [e["id"] for e in P.STRENGTH[s["workout"]]]
            done_ex = [e for e in ex_ids if f"ex-{s['workout']}-{e}" in ticked]
            item["ex_done"], item["ex_total"] = len(done_ex), len(ex_ids)
        if used[kind] < len(counts[kind]):
            g = counts[kind][used[kind]]
            used[kind] += 1
            item["done"], item["by"] = True, f"Garmin {g['day'][5:]} · {g['minutes']} min"
        elif s["key"] in ticked or (kind == "strength" and item["ex_done"] == item["ex_total"]):
            item["done"], item["by"] = True, "checked"
            credit += s["minutes"]          # not recorded by Garmin, so count the planned time
        else:
            item["done"], item["by"] = False, ""
        sessions.append(item)
    return {"index": idx, "number": idx + 1, "of": len(P.WEEKS), "week": wk, "sessions": sessions,
            "credit": credit, "done_count": sum(1 for x in sessions if x["done"]), "ticked": ticked}


def target_for(monday):
    _, wk = plan_week(monday)
    return wk["minutes"] if wk else None


# ------------------------------------------------------------------ data

def read_csv(name):
    f = DATA / f"{name}.csv"
    if not f.exists():
        return []
    with open(f, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def num(v):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def by_date(rows, key="calendarDate"):
    out = {}
    for r in rows:
        if r.get(key):
            out[r[key][:10]] = r
    return out


def db():
    con = sqlite3.connect(DB)
    con.execute("""create table if not exists log(
        id integer primary key, day text, kind text, minutes integer,
        energy integer, mood integer, note text, created text)""")
    con.execute("""create table if not exists checks(
        week text, key text, done integer, updated text, primary key(week, key))""")
    return con


def load_activities():
    acts = []
    for r in read_csv("activities"):
        start = r.get("startTimeLocal") or ""
        if not start:
            continue
        acts.append({
            "day": start[:10],
            "time": start[11:16],
            "name": r.get("activityName") or r.get("activityType.typeKey") or "Activity",
            "type": r.get("activityType.typeKey", ""),
            "minutes": round((num(r.get("duration")) or 0) / 60),
            "avg_hr": num(r.get("averageHR")),
            "max_hr": num(r.get("maxHR")),
            "te": num(r.get("aerobicTrainingEffect")),
            "source": "garmin",
        })
    with db() as con:
        for day, kind, minutes, note in con.execute(
                "select day, kind, minutes, note from log where minutes > 0"):
            acts.append({"day": day, "time": "", "name": kind.title(), "type": kind,
                         "minutes": minutes or 0, "avg_hr": None, "max_hr": None,
                         "te": None, "source": "log", "note": note})
    return sorted(acts, key=lambda a: (a["day"], a["time"]))


# ------------------------------------------------------------------ today's call

def median_of(values):
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if len(vals) >= 5 else None


def todays_call(today, daily, sleep, hrv, acts, week_minutes, target):
    """Simple, conservative readiness call. Not medical advice - a nudge."""
    window = [(today - dt.timedelta(days=i)).isoformat() for i in range(1, 29)]
    rhr_med = median_of([num(daily.get(d, {}).get("heartRate.restingValue")) for d in window])
    hrv_med = median_of([num(hrv.get(d, {}).get("lastNightAvg")) for d in window])

    t = today.isoformat()
    # today's resting HR may not be final yet; fall back to yesterday's
    rhr = num(daily.get(t, {}).get("heartRate.restingValue")) or \
        num(daily.get((today - dt.timedelta(days=1)).isoformat(), {}).get("heartRate.restingValue"))
    hrv_now = num(hrv.get(t, {}).get("lastNightAvg"))
    sleep_score = num(sleep.get(t, {}).get("sleepScores.overall.value"))

    flags, notes = 0, []
    if rhr and rhr_med:
        if rhr >= rhr_med + 5:
            flags += 2; notes.append(f"Resting HR {rhr:.0f} is well above your usual {rhr_med:.0f}")
        elif rhr >= rhr_med + 3:
            flags += 1; notes.append(f"Resting HR {rhr:.0f} is a bit above your usual {rhr_med:.0f}")
    if hrv_now and hrv_med:
        if hrv_now <= hrv_med * 0.85:
            flags += 2; notes.append(f"HRV {hrv_now:.0f} is well below your usual {hrv_med:.0f}")
        elif hrv_now <= hrv_med * 0.92:
            flags += 1; notes.append(f"HRV {hrv_now:.0f} is a little below your usual {hrv_med:.0f}")
    if sleep_score is not None:
        if sleep_score < 50:
            flags += 2; notes.append(f"Sleep score was low ({sleep_score:.0f})")
        elif sleep_score < 60:
            flags += 1; notes.append(f"Sleep score was so-so ({sleep_score:.0f})")

    recent = [a for a in acts if a["day"] in
              ((today - dt.timedelta(days=1)).isoformat(), (today - dt.timedelta(days=2)).isoformat())]
    if any((a["te"] or 0) >= 3.5 or a["minutes"] >= 90 for a in recent):
        flags += 1; notes.append("You had a big session in the last two days")

    if flags >= 2:
        call = ("easy", "Take it easy today",
                "An easy walk or some stretching. Rest is part of the plan.")
    elif flags == 1:
        call = ("normal", "Normal day, keep it gentle",
                "A usual session is fine. Keep it conversational and don't add extra.")
    else:
        call = ("go", "Good to go",
                "Your body looks recovered. Do your planned session at an easy, chatty effort.")

    if target and week_minutes >= target:
        notes.append("You've already hit this week's target. Anything more is optional and should be easy.")
    if not notes:
        notes.append("Resting HR, HRV and sleep all look normal for you.")
    return {"level": call[0], "title": call[1], "advice": call[2], "notes": notes,
            "rhr": rhr, "rhr_med": rhr_med, "hrv": hrv_now, "hrv_med": hrv_med,
            "sleep_score": sleep_score}


# ------------------------------------------------------------------ routes

@app.route("/")
def index():
    today = dt.date.today()
    daily = by_date(read_csv("daily_summaries"))
    sleep = by_date(read_csv("sleep"))
    hrv = by_date(read_csv("hrv"))
    acts = load_activities()

    monday = week_start(today)
    week_days = [(monday + dt.timedelta(days=i)).isoformat() for i in range(7)]
    this_week = [a for a in acts if a["day"] in week_days]

    status = week_status(monday, acts)
    preview = None
    if status is None and today < dt.date.fromisoformat(P.PLAN_START):
        preview = week_status(dt.date.fromisoformat(P.PLAN_START), acts)
    week_minutes = sum(a["minutes"] for a in this_week) + (status["credit"] if status else 0)
    target = status["week"]["minutes"] if status else None

    steps_this_week = [num(daily.get(d, {}).get("movement.steps.value")) for d in week_days if d <= today.isoformat()]
    steps_this_week = [s for s in steps_this_week if s]

    # 12-week history
    weeks = []
    for i in range(11, -1, -1):
        m = monday - dt.timedelta(weeks=i)
        days = [(m + dt.timedelta(days=j)).isoformat() for j in range(7)]
        st = week_status(m, acts)
        mins = sum(a["minutes"] for a in acts if a["day"] in days) + (st["credit"] if st else 0)
        steps = [num(daily.get(d, {}).get("movement.steps.value")) for d in days]
        steps = [s for s in steps if s]
        weeks.append({"label": m.strftime("%b %d"), "minutes": mins, "target": target_for(m),
                      "steps": round(sum(steps) / len(steps)) if steps else None})

    # 56-day daily trends
    trend_days = [(today - dt.timedelta(days=i)).isoformat() for i in range(55, -1, -1)]
    trends = {
        "labels": [d[5:] for d in trend_days],
        "rhr": [num(daily.get(d, {}).get("heartRate.restingValue")) for d in trend_days],
        "hrv": [num(hrv.get(d, {}).get("lastNightAvg")) for d in trend_days],
        "sleep": [num(sleep.get(d, {}).get("sleepScores.overall.value")) for d in trend_days],
        "steps": [num(daily.get(d, {}).get("movement.steps.value")) for d in trend_days],
    }

    with db() as con:
        log = con.execute("select day, kind, minutes, energy, mood, note from log "
                          "order by day desc, id desc limit 10").fetchall()

    last_sync = None
    stf = DATA / "sync_state.json"
    if stf.exists():
        last_sync = json.loads(stf.read_text()).get("last_run")

    shown = status or preview
    return render_template(
        "index.html", today=today, call=todays_call(today, daily, sleep, hrv, acts, week_minutes, target),
        week_minutes=week_minutes, target=target, status=status, preview=preview, shown=shown,
        monday=monday, days_left=6 - today.weekday(),
        steps_avg=round(sum(steps_this_week) / len(steps_this_week)) if steps_this_week else None,
        weeks=weeks, trends=json.dumps(trends), log=log, last_sync=last_sync,
        recent=list(reversed(acts[-8:])), syncing=request.args.get("syncing"),
        strength=P.STRENGTH, strength_rules=P.STRENGTH_RULES, hr_cap=P.EASY_HR_CAP,
        ticked=(shown or {}).get("ticked", set()),
        preview_monday=dt.date.fromisoformat(P.PLAN_START),
        preview_date=dt.date.fromisoformat(P.PLAN_START).strftime("%b %d"))


@app.route("/check", methods=["POST"])
def check():
    data = request.get_json(silent=True) or request.form
    week, key = data.get("week", ""), data.get("key", "")
    done = 1 if str(data.get("done")).lower() in ("1", "true", "on") else 0
    try:
        monday = dt.date.fromisoformat(week)
    except ValueError:
        return {"ok": False}, 400
    if monday.weekday() != 0 or not key or len(key) > 60:
        return {"ok": False}, 400
    with db() as con:
        con.execute("insert into checks(week, key, done, updated) values (?,?,?,?) "
                    "on conflict(week, key) do update set done=excluded.done, updated=excluded.updated",
                    (week, key, done, dt.datetime.now().isoformat(timespec="seconds")))
    export_log()
    return {"ok": True}


@app.route("/sync", methods=["POST"])
def sync_now():
    script = Path(__file__).parent / "run_sync.sh"
    if script.exists():
        subprocess.Popen([str(script)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    return redirect(url_for("index", syncing=1))


@app.route("/log", methods=["POST"])
def add_log():
    f = request.form
    def as_int(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None
    with db() as con:
        con.execute("insert into log(day, kind, minutes, energy, mood, note, created) values (?,?,?,?,?,?,?)",
                    (f.get("day") or dt.date.today().isoformat(), (f.get("kind") or "note").strip().lower(),
                     as_int(f.get("minutes")) or 0, as_int(f.get("energy")), as_int(f.get("mood")),
                     (f.get("note") or "").strip()[:500], dt.datetime.now().isoformat(timespec="seconds")))
    export_log()
    return redirect(url_for("index"))


def export_log():
    """Write the log to CSV next to the Garmin data so it is included in the data backup."""
    with db() as con:
        rows = con.execute("select day, kind, minutes, energy, mood, note, created from log order by day, id").fetchall()
    with open(DATA / "my_log.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["day", "kind", "minutes", "energy_1to5", "mood_1to5", "note", "created"])
        w.writerows(rows)
    with db() as con:
        checks = con.execute("select week, key, done, updated from checks order by week, key").fetchall()
    with open(DATA / "my_checks.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["week_starting", "item", "done", "updated"])
        w.writerows(checks)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=True)
