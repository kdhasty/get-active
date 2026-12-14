"""
The 12-week base plan and the two strength workouts.

Everything here is a starting point. Easy effort means you can talk in full sentences;
the heart-rate cap is a guardrail on top of that, not a goal to hit.
"""

PLAN_VERSION = 2
PLAN_START = "2026-12-14"   # a Monday
EASY_HR_CAP = 130           # refine later from Garmin's heart-rate zones

EASY = f"Easy: can talk in full sentences, HR under {EASY_HR_CAP}"
STEADY = "Include 3 × 5 min steady (HR 130–145, breathing harder but in control), easy spin between"


def _week(label, walks, rides, strength_min, sets, easy=False, steady_ride=False, note=""):
    sessions = []
    for i, m in enumerate(walks, 1):
        sessions.append({"key": f"walk-{i}", "kind": "walk", "title": "Walk", "minutes": m, "how": EASY})
    for i, m in enumerate(rides, 1):
        how = STEADY if (steady_ride and i == 1) else EASY
        sessions.append({"key": f"ride-{i}", "kind": "ride", "title": "Ride", "minutes": m, "how": how})
    for w in ("A", "B"):
        sessions.append({"key": f"strength-{w}", "kind": "strength", "title": f"Strength {w}",
                         "minutes": strength_min, "how": f"{sets} — see the workout below", "workout": w})
    total = sum(s["minutes"] for s in sessions)
    return {"label": label, "minutes": total, "easy": easy, "sets": sets, "sessions": sessions, "note": note}


ONE = "1 set of each"
TWO = "2 sets of each"
THREE = "2–3 sets of each"

WEEKS = [
    _week("Hold steady", [25, 25, 25], [25, 25], 20, ONE,
          note="Same amount as last week, spread out evenly. Stop when the boxes are checked."),
    _week("Hold steady", [25, 25, 25], [25, 25], 20, ONE,
          note="Holiday week. If plans get in the way, a short walk still counts."),
    _week("Build", [30, 30, 30], [30, 30], 20, TWO),
    _week("Easy week", [25, 25, 25], [25], 20, TWO, easy=True,
          note="Planned step-back. Doing less this week is the point."),
    _week("Build", [30, 30, 30], [35, 35], 25, TWO),
    _week("Build", [35, 35, 35], [35, 35], 25, TWO),
    _week("Build", [35, 35, 35], [45, 45], 25, TWO),
    _week("Easy week", [30, 30, 30], [35], 25, TWO, easy=True,
          note="Planned step-back before the first harder efforts."),
    _week("Build + first steady efforts", [40, 40, 40], [45, 45], 25, THREE, steady_ride=True,
          note="One ride now has short steady efforts. Everything else stays easy."),
    _week("Build", [40, 40, 40], [50, 50], 25, THREE, steady_ride=True),
    _week("Build", [45, 45, 45], [50, 50], 25, THREE, steady_ride=True),
    _week("Easy week", [35, 35, 35], [45], 25, THREE, easy=True,
          note="End of the 12-week base. Time to look back at your numbers and plan the next block."),
]

STRENGTH_RULES = [
    "Warm up first (5 min): march in place, arm circles, 10 hip hinges, 10 sit-to-stands.",
    "Stop every set with 2–3 reps still in the tank. The first sessions should feel too easy.",
    "Muscle soreness for a day or two is normal. Sharp or joint pain means stop that exercise.",
    "When all sets feel easy two sessions in a row, make that exercise a little harder (see 'harder').",
]

STRENGTH = {
    "A": [
        {"id": "squat", "name": "Sit-to-stand → goblet squat", "reps": "8–10",
         "how": "Stand up from a chair and sit back down with control, chest tall, knees in line with toes.",
         "easier": "Higher chair, or push off your thighs.",
         "harder": "Hold one dumbbell at your chest; later, a lower chair."},
        {"id": "trx-row", "name": "TRX row", "reps": "8–10",
         "how": "Hold the handles, lean back with a straight body, pull your chest to your hands, squeeze shoulder blades.",
         "easier": "Stand more upright (step back).",
         "harder": "Walk your feet forward so you lean back further."},
        {"id": "pushup", "name": "Incline push-up", "reps": "6–10",
         "how": "Hands on the kitchen counter, body in a straight line, lower your chest to the edge and press away.",
         "easier": "Hands on a wall.",
         "harder": "Hands on a lower surface (table, then sturdy bench)."},
        {"id": "bridge", "name": "Glute bridge", "reps": "10–12",
         "how": "On your back, knees bent, push through heels to lift hips, squeeze 2 seconds at the top.",
         "easier": "Smaller lift.",
         "harder": "Rest a dumbbell across your hips."},
        {"id": "deadbug", "name": "Dead bug", "reps": "6–8 per side",
         "how": "On your back, arms up, knees over hips. Slowly lower opposite arm and leg while keeping your low back on the floor.",
         "easier": "Move only the legs.",
         "harder": "Move slower, reach further."},
        {"id": "carry", "name": "Farmer carry", "reps": "30–40 sec walk",
         "how": "A dumbbell in each hand, stand tall, shoulders down, walk slowly around the room.",
         "easier": "Lighter dumbbells or one at a time.",
         "harder": "Heavier dumbbells or longer walk."},
    ],
    "B": [
        {"id": "lunge", "name": "TRX-assisted reverse lunge", "reps": "6–8 per side",
         "how": "Hold the TRX handles for balance, step one foot back and lower a few inches, push back up.",
         "easier": "Shorter step, smaller dip.",
         "harder": "Lower further; later, use less help from the straps."},
        {"id": "rdl", "name": "Dumbbell Romanian deadlift", "reps": "8–10",
         "how": "Light dumbbells, soft knees, push hips back with a flat back until you feel the hamstrings, then stand tall.",
         "easier": "No weights; hands slide down your thighs.",
         "harder": "Heavier dumbbells."},
        {"id": "trx-press", "name": "TRX chest press", "reps": "8–10",
         "how": "Face away from the anchor, arms out front, lower your chest between your hands and press back.",
         "easier": "Stand more upright.",
         "harder": "Step back so you lean further forward."},
        {"id": "press", "name": "Seated dumbbell shoulder press", "reps": "8–10",
         "how": "Sit tall, light dumbbells at shoulder height, press up only as high as is comfortable.",
         "easier": "One arm at a time, or lighter weights.",
         "harder": "Slightly heavier, or stand up."},
        {"id": "birddog", "name": "Bird dog", "reps": "6–8 per side",
         "how": "On hands and knees, reach one arm forward and the opposite leg back, hold 2 seconds, keep hips level.",
         "easier": "Arms only, then legs only.",
         "harder": "Hold 5 seconds."},
        {"id": "sideplank", "name": "Side plank from knees", "reps": "15–20 sec per side",
         "how": "On your side, elbow under shoulder, knees bent, lift hips into a straight line.",
         "easier": "Shorter hold.",
         "harder": "Longer hold; later, from the feet."},
        {"id": "calf", "name": "Calf raises", "reps": "12–15",
         "how": "Hold the counter lightly, rise onto your toes, lower slowly.",
         "easier": "Smaller range.",
         "harder": "Hold a dumbbell, or one leg at a time."},
    ],
}
