"""Check every canary against the newest PyPI tzdata (pip install -U tzdata first)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import zoneinfo, tzprobe
zoneinfo.reset_tzpath([])  # use only the tzdata package
bad = 0
for rel, zone, t, new, old in tzprobe.CANARIES:
    got = tzprobe.off(tzprobe.utc(t).astimezone(zoneinfo.ZoneInfo(zone)))
    if got != new: bad += 1; print("mismatch", rel, zone, t, "tzdata says", got, "canary says", new)
print(f"{len(tzprobe.CANARIES) - bad}/{len(tzprobe.CANARIES)} canaries agree with tzdata"); sys.exit(1 if bad else 0)
