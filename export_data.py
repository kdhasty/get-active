"""Copy the Garmin CSVs (and the manual log) into the private data repo,
leaving out location and account-identity columns that aren't needed for coaching."""
import csv, sys, shutil
from pathlib import Path

src, dst = Path(sys.argv[1]), Path(sys.argv[2])
dst.mkdir(parents=True, exist_ok=True)
DROP_WORDS = ("latitude", "longitude", "owner", "profileimage", "userprofilepk", "uuid", "deviceid")

csv.field_size_limit(10**8)
for f in sorted(src.glob("*.csv")):
    with open(f, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        continue
    cols = [c for c in rows[0].keys() if not any(w in c.lower() for w in DROP_WORDS)]
    with open(dst / f.name, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
for name in ("sync_state.json", "hr_zones.json"):
    if (src / name).exists():
        shutil.copy(src / name, dst / name)
