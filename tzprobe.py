#!/usr/bin/env python3
"""tzprobe: which time-zone data does each library in this environment actually use?

For every tz-data consumer it can find (Python stdlib zoneinfo, the system zoneinfo,
PyPI tzdata, pytz, dateutil, pandas, Polars, PyArrow, DuckDB, pendulum, Node, Java,
and headless Chromium-family browsers: Chrome, Chromium, Edge),
tzprobe asks for the UTC offset at instants just after recent IANA rule changes
and compares the answer with the latest IANA data. It never trusts version labels:
the "behaves like" column is inferred from the answers alone.

Usage: tzprobe [--json] [--no-browser] [--no-fail] [--only NAME[,NAME...]]
  --only: probe only consumers whose name contains one of the given substrings (case-insensitive)
Set TZPROBE_BROWSER to a Chromium-family binary to probe a browser that is not found automatically.
Canaries cover IANA releases 2022b..2026f. Update CANARIES when a new release changes rules.
"""
import json, os, shutil, subprocess, sys, tempfile

__version__ = "0.1.0"
from datetime import datetime, timezone, timedelta

# [iana_release, zone, utc_instant, new_offset_min, old_offset_min]
CANARIES = [["2022b", "Pacific/Easter", "2022-09-04T23:03:00Z", -360, -300], ["2022b", "Asia/Tehran", "2023-03-23T01:07:00Z", 210, 270], ["2022b", "America/Santiago", "2022-09-05T01:07:00Z", -240, -180], ["2022e", "Asia/Amman", "2022-10-29T01:07:00Z", 180, 120], ["2022e", "Asia/Damascus", "2022-10-29T00:00:00Z", 180, 120], ["2022f", "Pacific/Fiji", "2022-11-14T03:00:00Z", 720, 780], ["2022f", "America/Chihuahua", "2022-10-31T02:03:00Z", -360, -420], ["2022f", "America/Mazatlan", "2023-04-03T03:00:00Z", -420, -360], ["2022f", "America/Bahia_Banderas", "2023-04-03T03:00:00Z", -360, -300], ["2022f", "America/Ojinaga", "2022-11-07T02:03:00Z", -360, -420], ["2022f", "America/Mexico_City", "2023-04-03T03:00:00Z", -360, -300], ["2022f", "America/Merida", "2023-04-03T03:00:00Z", -360, -300], ["2022f", "America/Monterrey", "2023-04-03T03:00:00Z", -360, -300], ["2022g", "America/Godthab", "2023-10-29T23:03:00Z", -120, -180], ["2022g", "America/Nuuk", "2023-10-29T23:03:00Z", -120, -180], ["2022g", "America/Ojinaga", "2023-03-13T03:00:00Z", -300, -360], ["2023a", "Asia/Gaza", "2023-03-26T03:00:00Z", 120, 180], ["2023a", "Asia/Hebron", "2023-03-26T03:00:00Z", 120, 180], ["2023a", "America/Godthab", "2024-04-01T00:00:00Z", -60, -120], ["2023a", "America/Nuuk", "2024-04-01T00:00:00Z", -60, -120], ["2023a", "Africa/Cairo", "2023-04-29T01:07:00Z", 180, 120], ["2023a", "Africa/Casablanca", "2023-04-24T03:00:00Z", 60, 0], ["2023a", "Africa/El_Aaiun", "2023-04-24T03:00:00Z", 60, 0], ["2023c", "Asia/Beirut", "2023-03-27T01:07:00Z", 180, 120], ["2023d", "America/Scoresbysund", "2024-04-01T01:07:00Z", -60, 0], ["2024a", "Asia/Gaza", "2024-04-14T03:00:00Z", 120, 180], ["2024a", "Asia/Qostanay", "2024-03-02T00:00:00Z", 300, 360], ["2024a", "Asia/Almaty", "2024-03-02T00:00:00Z", 300, 360], ["2024a", "Asia/Hebron", "2024-04-14T03:00:00Z", 120, 180], ["2025a", "America/Asuncion", "2025-03-24T00:00:00Z", -180, -240], ["2026b", "America/Vancouver", "2026-11-02T02:03:00Z", -420, -480], ["2026c", "America/Edmonton", "2026-11-02T02:03:00Z", -360, -420], ["2026c", "America/Yellowknife", "2026-11-02T02:03:00Z", -360, -420], ["2026c", "Africa/Casablanca", "2026-09-21T02:03:00Z", 0, 60], ["2026c", "Africa/El_Aaiun", "2026-09-21T02:03:00Z", 0, 60], ["2026d", "America/Inuvik", "2026-11-02T02:03:00Z", -360, -420], ["2026e", "America/Winnipeg", "2026-11-02T02:03:00Z", -300, -360], ["2026e", "America/Rainy_River", "2026-11-02T02:03:00Z", -300, -360], ["2026f", "America/Havana", "2026-11-02T01:07:00Z", -240, -300]]
LATEST = max(c[0] for c in CANARIES)

def utc(s): return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

def score(name, source, claimed, fn):
    """fn(zone, utc_datetime) -> offset in minutes, or raises."""
    res = []
    for rel, zone, t, new, old in CANARIES:
        try: got = fn(zone, utc(t))
        except Exception: got = None
        res.append((rel, zone, got, new, old))
    tested = [r for r in res if r[2] is not None]
    if not tested: return dict(consumer=name, source=source, claimed=claimed, error="could not query")
    fails = [r for r in tested if r[2] != r[3]]
    # behaves-like: newest release R such that every canary with rel <= R passes
    rels = sorted({r[0] for r in tested}); like = "older than " + rels[0]
    for R in rels:
        if all(r[2] == r[3] for r in tested if r[0] <= R): like = R
        else: break
    return dict(consumer=name, source=source, claimed=claimed, passed=len(tested)-len(fails), tested=len(tested),
                behaves_like=like, up_to_date=(not fails),
                wrong=[f"{r[1]} ({r[0]}): {fmt(r[2])}, expected {fmt(r[3])}" for r in fails][:6])

def fmt(m):
    if m is None: return "?"
    s = "-" if m < 0 else "+"; m = abs(m); return f"UTC{s}{m//60:02d}:{m%60:02d}"

def off(dt): return int(dt.utcoffset().total_seconds() // 60)

def probes():
    out = []
    # 1. Python zoneinfo as the program sees it (TZPATH first, then the tzdata package)
    try:
        import zoneinfo
        tzpath = list(zoneinfo.TZPATH)
        src = next((p for p in tzpath if os.path.isdir(p)), None)
        srcdesc = f"system files at {src} (TZPATH wins over the tzdata package)" if src else "PyPI tzdata package (no system zoneinfo on TZPATH)"
        out.append(score("python zoneinfo", srcdesc, sysver(src), lambda z, t: off(t.astimezone(zoneinfo.ZoneInfo(z)))))
    except Exception as e: out.append(dict(consumer="python zoneinfo", error=str(e)))
    # 2. PyPI tzdata package directly
    try:
        import importlib.resources as ir, tzdata, zoneinfo
        def f(z, t):
            with ir.files("tzdata.zoneinfo").joinpath(*z.split("/")).open("rb") as fh:
                return off(t.astimezone(zoneinfo.ZoneInfo.from_file(fh)))
        out.append(score("PyPI tzdata package", "bundled in the tzdata wheel", getattr(tzdata, "IANA_VERSION", tzdata.__version__), f))
    except ImportError: pass
    try:
        import pytz
        out.append(score("pytz", "bundled in pytz", pytz.OLSON_VERSION, lambda z, t: off(t.astimezone(pytz.timezone(z)))))
    except ImportError: pass
    try:
        import dateutil, dateutil.tz
        out.append(score("dateutil.tz.gettz", "system first, bundled fallback", dateutil.__version__, lambda z, t: off(t.astimezone(dateutil.tz.gettz(z)))))
    except ImportError: pass
    try:
        import pandas as pd
        out.append(score("pandas", "via zoneinfo/pytz/dateutil", pd.__version__, lambda z, t: off(pd.Timestamp(t).tz_convert(z))))
    except ImportError: pass
    try:
        import polars as pl
        def f(z, t):
            s = pl.Series([t.replace(tzinfo=None)]).dt.replace_time_zone("UTC").dt.convert_time_zone(z)
            local = s.dt.replace_time_zone(None)[0]
            return int((local - t.replace(tzinfo=None)).total_seconds() // 60)
        out.append(score("polars", "chrono-tz compiled into the wheel", pl.__version__, f))
    except ImportError: pass
    try:
        import pyarrow as pa, pyarrow.compute as pc
        def f(z, t):
            a = pa.array([t], type=pa.timestamp("s", tz=z)); loc = pc.local_timestamp(a).to_pylist()[0]
            return int((loc - t.replace(tzinfo=None)).total_seconds() // 60)
        out.append(score("pyarrow", "system zoneinfo (ignores TZDIR)", pa.__version__, f))
    except ImportError: pass
    try:
        import duckdb
        con = duckdb.connect()
        def f(z, t):
            r = con.execute(f"select timezone('{z}', TIMESTAMPTZ '{t.strftime('%Y-%m-%d %H:%M:%S')}+00')").fetchone()[0]
            return int((r - t.replace(tzinfo=None)).total_seconds() // 60)
        out.append(score("duckdb", "ICU bundled in duckdb", duckdb.__version__, f))
    except ImportError: pass
    try:
        import pendulum
        out.append(score("pendulum", "via zoneinfo/tzdata", __import__("importlib.metadata").metadata.version("pendulum"), lambda z, t: off(pendulum.instance(t).in_timezone(z))))
    except ImportError: pass
    out += ext_node(); out += ext_java()
    if "--no-browser" not in sys.argv: out += ext_browsers()
    return out

def sysver(path):
    if not path: return None
    for f in ("tzdata.zi", "+VERSION"):
        p = os.path.join(path, f)
        if os.path.exists(p):
            line = open(p, errors="ignore").readline().strip()
            return line.replace("# version ", "")
    return None

def ext_node():
    node = shutil.which("node")
    if not node: return []
    js = "const C=" + json.dumps(CANARIES) + r""";
const out=C.map(([r,z,t])=>{try{const d=new Date(t);const p=new Intl.DateTimeFormat('en-US',{timeZone:z,hourCycle:'h23',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).formatToParts(d);const g=k=>+p.find(x=>x.type==k).value;const loc=Date.UTC(g('year'),g('month')-1,g('day'),g('hour')%24,g('minute'));return Math.round((loc-d.getTime())/60000)}catch(e){return null}});
console.log(JSON.stringify({tz:process.versions.tz||null,icu:process.versions.icu||null,ver:process.version,out}))"""
    try:
        r = json.loads(subprocess.run([node, "-e", js], capture_output=True, text=True, timeout=60).stdout)
    except Exception as e: return [dict(consumer="node", error=str(e))]
    answers = dict(((c[1], c[2]), v) for c, v in zip(CANARIES, r["out"]))
    return [score(f"node {r['ver']} (Intl)", f"ICU {r['icu']} bundled in node", r["tz"], lambda z, t: answers[(z, t.strftime('%Y-%m-%dT%H:%M:%SZ'))])]

def ext_java():
    java = shutil.which("java")
    if not java: return []
    rows = ";".join(f'"{c[1]}|{c[2]}"' for c in CANARIES)
    src = """import java.time.*;import java.time.zone.*;
public class TzProbe{public static void main(String[] a){String[] c={""" + rows.replace(";", ",") + """};
StringBuilder sb=new StringBuilder();sb.append(ZoneRulesProvider.getVersions("UTC").lastKey()).append("\\n");
for(String s:c){String[] p=s.split("\\\\|");try{int o=ZoneId.of(p[0]).getRules().getOffset(Instant.parse(p[1])).getTotalSeconds()/60;sb.append(o);}catch(Exception e){sb.append("x");}sb.append("\\n");}
System.out.print(sb);}}"""
    d = tempfile.mkdtemp(); f = os.path.join(d, "TzProbe.java"); open(f, "w").write(src)
    try:
        lines = subprocess.run([java, f], capture_output=True, text=True, timeout=120).stdout.split("\n")
        ver = lines[0]; vals = lines[1:1+len(CANARIES)]
        jv = next((l for l in subprocess.run([java, "-version"], capture_output=True, text=True).stderr.split("\n") if "version" in l), "java")
    except Exception as e: return [dict(consumer="java", error=str(e))]
    answers = {(c[1], c[2]): (int(v) if v not in ("x", "") else None) for c, v in zip(CANARIES, vals)}
    return [score(f"java ({jv.strip()})", "tzdb.dat in the JDK", ver, lambda z, t: answers[(z, t.strftime('%Y-%m-%dT%H:%M:%SZ'))])]

BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome-headless-shell", "microsoft-edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "/opt/pw-browsers/chromium",
            r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"]

def ext_browsers():
    """Probe Intl in headless Chromium-family browsers (each bundles its own ICU copy)."""
    found, seen = [], set()
    for b in ([os.environ["TZPROBE_BROWSER"]] if os.environ.get("TZPROBE_BROWSER") else []) + BROWSERS:
        path = shutil.which(b) or (b if os.path.isfile(b) else None)
        if path and os.path.realpath(path) not in seen: seen.add(os.path.realpath(path)); found.append(path)
    out = []
    page = "<html><body><script>const C=" + json.dumps(CANARIES) + r""";
document.body.textContent=JSON.stringify(C.map(([r,z,t])=>{try{const d=new Date(t);const p=new Intl.DateTimeFormat('en-US',{timeZone:z,hourCycle:'h23',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}).formatToParts(d);const g=k=>+p.find(x=>x.type==k).value;return Math.round((Date.UTC(g('year'),g('month')-1,g('day'),g('hour')%24,g('minute'))-d.getTime())/60000)}catch(e){return null}}));</script></body></html>"""
    d = tempfile.mkdtemp(); f = os.path.join(d, "tzprobe.html"); open(f, "w").write(page)
    vers = set()
    for path in found:
        try:
            ver = subprocess.run([path, "--version"], capture_output=True, text=True, timeout=30).stdout.strip() or os.path.basename(path)
            if ver in vers: continue
            vers.add(ver)
            html = subprocess.run([path, "--headless", "--no-sandbox", "--disable-gpu", "--user-data-dir=" + os.path.join(d, "profile"),
                                   "--dump-dom", "file://" + f], capture_output=True, text=True, timeout=90).stdout
            vals = json.loads(html[html.index("<body>") + 6: html.index("</body>")])
        except Exception as e:
            out.append(dict(consumer=os.path.basename(path), error=str(e)[:80])); continue
        answers = {(c[1], c[2]): v for c, v in zip(CANARIES, vals)}
        out.append(score(ver[:34], "ICU bundled in the browser", "-", lambda z, t: answers[(z, t.strftime('%Y-%m-%dT%H:%M:%SZ'))]))
    return out

def only_filter(res):
    if "--only" not in sys.argv: return res
    i = sys.argv.index("--only")
    if i + 1 >= len(sys.argv): sys.exit("tzprobe: --only needs a comma-separated list of names")
    want = [w.strip().lower() for w in sys.argv[i + 1].split(",") if w.strip()]
    return [r for r in res if any(w in r.get("consumer", "").lower() for w in want)]

def main():
    res = only_filter(probes())
    if "--json" in sys.argv:
        print(json.dumps(res, indent=1)); stale = [r for r in res if not r.get("up_to_date", True)]
        sys.exit(1 if stale and "--no-fail" not in sys.argv else 0)
    print(f"tzprobe: canaries from IANA 2022b..{LATEST}; 'behaves like' is inferred from answers, not labels\n")
    print(f"{'consumer':34} {'label says':12} {'behaves like':13} {'passed':8} source")
    for r in res:
        if "error" in r: print(f"{r['consumer']:34} error: {r['error']}"); continue
        mark = "" if r["up_to_date"] else "  <-- STALE"
        print(f"{r['consumer'][:34]:34} {str(r['claimed'])[:12]:12} {r['behaves_like']:13} {r['passed']:>3}/{r['tested']:<4} {r['source']}{mark}")
        for w in r["wrong"][:3]: print(f"{'':36}wrong: {w}")
    stale = [r for r in res if not r.get("up_to_date", True)]
    print(f"\n{len(stale)} of {len(res)} consumers give wrong local times for rule changes up to {LATEST}.")
    sys.exit(1 if stale and "--no-fail" not in sys.argv else 0)

if __name__ == "__main__": main()
