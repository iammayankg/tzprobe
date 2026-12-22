# tzprobe

**Which time-zone data does your process actually use?**

Installing fresh tz data often changes nothing: Node, Electron, Chrome and DuckDB read the ICU copy bundled in their own binary, Polars reads the chrono-tz copy compiled into its wheel, Java reads `tzdb.dat` in the JDK, and Python's `zoneinfo` prefers a stale system copy over a fresh `tzdata` package. tzprobe asks every consumer it can find for UTC offsets just after recent IANA rule changes (39 canaries, 2022b to 2026f), compares the answers with IANA 2026f, and reports the release each one *behaves like*, whatever its version label says.

```
pip install git+https://github.com/iammayankg/tzprobe   # or just download tzprobe.py
tzprobe                 # table; exit code 1 if any consumer is stale
tzprobe --json          # machine-readable
tzprobe --no-browser    # skip headless browsers
tzprobe --no-fail       # always exit 0 (for reports in CI)
```

Real output on Ubuntu 24.04 (system tzdata 2026e, PyPI tzdata 2026f installed), 20 Dec 2026:

```
tzprobe: canaries from IANA 2022b..2026f; 'behaves like' is inferred from answers, not labels

consumer                           label says   behaves like  passed   source
python zoneinfo                    2026e        2026e          38/39   system files at /usr/share/zoneinfo (TZPATH wins over the tzdata package)  <-- STALE
                                    wrong: America/Havana (2026f): UTC-05:00, expected UTC-04:00
PyPI tzdata package                2026f        2026f          39/39   bundled in the tzdata wheel
dateutil.tz.gettz                  4.0.0        2026e          38/39   system first, bundled fallback  <-- STALE
                                    wrong: America/Havana (2026f): UTC-05:00, expected UTC-04:00
pandas                             3.1.2        2026e          38/39   via zoneinfo/pytz/dateutil  <-- STALE
                                    wrong: America/Havana (2026f): UTC-05:00, expected UTC-04:00
polars                             2.2.0        2025a          30/39   chrono-tz compiled into the wheel  <-- STALE
                                    wrong: America/Vancouver (2026b): UTC-08:00, expected UTC-07:00
                                    wrong: America/Edmonton (2026c): UTC-07:00, expected UTC-06:00
                                    wrong: America/Yellowknife (2026c): UTC-07:00, expected UTC-06:00
pyarrow                            26.0.1       2026e          36/37   system zoneinfo (ignores TZDIR)  <-- STALE
                                    wrong: America/Havana (2026f): UTC-05:00, expected UTC-04:00
duckdb                             2.0.1        2026f          39/39   ICU bundled in duckdb
pendulum                           3.3.0        2026e          38/39   via zoneinfo/tzdata  <-- STALE
                                    wrong: America/Havana (2026f): UTC-05:00, expected UTC-04:00
node v22.23.5 (Intl)               2026e        2026e          38/39   ICU 78.3 bundled in node  <-- STALE
                                    wrong: America/Havana (2026f): UTC-05:00, expected UTC-04:00
java (openjdk version "21.0.13.1"  2026f        2026f          39/39   tzdb.dat in the JDK

7 of 10 consumers give wrong local times for rule changes up to 2026f.
```

No dependencies beyond Python 3.9+ (CI tests 3.10 to 3.13). Optional consumers are probed only when installed or on `PATH`.

## Use it in CI

Run `tzprobe` in the image you ship. A non-zero exit tells you some layer in that image will show wrong local times for a zone whose rules changed.

```yaml
- run: python3 tzprobe.py
```

## Where each consumer gets its data (observed 20 Dec 2026)

| Consumer | Data source, in precedence order | Trap |
| --- | --- | --- |
| Python `zoneinfo` | `zoneinfo.TZPATH` (system /usr/share/zoneinfo), then the PyPI `tzdata` package | A fresh `tzdata` wheel is ignored when a stale system copy exists |
| pandas, pendulum | Through zoneinfo (and pytz/dateutil when passed those objects) | Inherit the system-copy trap |
| dateutil `tz.gettz` | System files, then a copy bundled in dateutil | Same trap; the bundled copy was frozen at 2021a for 2.5 years (2.8.2) |
| pytz | Its own bundled copy | Fixed by upgrading pytz, not tzdata |
| Polars | chrono-tz compiled into the wheel | Ignores system and PyPI data; only a new Polars release helps |
| PyArrow | System zoneinfo; ignores `TZDIR` | Cannot be redirected to fresh data |
| DuckDB | ICU bundled in the wheel | Fresh only if the DuckDB release is recent |
| Node `Intl` | ICU bundled in the node binary (`process.versions.tz`) | System tzdata is irrelevant; needs a Node release (none shipped 2026f by 20 Dec) |
| Chrome, Edge, Chromium (`Intl`) | ICU bundled in the browser | Updated only with browser milestones; Chrome 158 still had 2026e (Cuba wrong) until 159 reached stable on 8 Dec 2026 |
| Java `java.time` | `lib/tzdb.dat` in the JDK | Updated only with JDK releases (quarterly), or the TZUpdater tool |
| Rust (chrono-tz) | Compiled into each binary | Every dependent must re-release |
| Go | System zoneinfo, then `$GOROOT/lib/time/zoneinfo.zip`, or embedded with `time/tzdata` | The embedded copy changes only in Go minor releases |

## Known limits
- Canaries are cross-checked against PyPI tzdata 2026f.
- "Behaves like" is a lower bound when a release changed no tested rule (for example 2025b).
- Browsers: Chromium-family browsers (Chrome, Chromium, Edge) are probed headless with `--dump-dom`; set `TZPROBE_BROWSER` for one in an unusual place, or pass `--no-browser` to skip. Firefox and Safari are not probed yet.

## When IANA ships a new release

Add canaries to `CANARIES` in `tzprobe.py`: `[release, zone, utc_instant, new_offset_min, old_offset_min]`, with an instant just after the change takes effect. Check each new row against the newest PyPI `tzdata` with `python tests/check_canaries.py`.

## Background

tzprobe comes out of a study of how fast IANA tz releases reach 13 software distribution channels (2016-2026). Citation details are in `CITATION.cff`.

## License

MIT

## Use in continuous integration

tzprobe exits with status 1 when any probed consumer is stale, so it can gate a build. Run it inside the image you
ship, and use `--only` to check just the consumers your service uses:

```yaml
- name: Check time-zone data
  run: docker run --rm my-service:${{ github.sha }} python tzprobe.py --no-browser --only zoneinfo,pandas
```

Example (Ubuntu 24.04 with system tzdata 2026e and PyPI tzdata 2026f installed, 22 Dec 2026). The check fails because
`zoneinfo` reads the stale system copy and ignores the newer package:

```
python zoneinfo   2026e   2026e   38/39   system files at /usr/share/zoneinfo  <-- STALE
pandas            3.1.2   2026e   38/39   via zoneinfo/pytz/dateutil  <-- STALE
2 of 2 consumers give wrong local times for rule changes up to 2026f.      (exit 1)
```

Pointing Python at the package copy (`PYTHONTZPATH=$(python -c "import tzdata,os;print(os.path.join(os.path.dirname(tzdata.__file__),'zoneinfo'))")`),
or updating the system package, fixes it:

```
python zoneinfo   2026f   2026f   39/39
pandas            3.1.2   2026f   39/39
0 of 2 consumers give wrong local times for rule changes up to 2026f.      (exit 0)
```
