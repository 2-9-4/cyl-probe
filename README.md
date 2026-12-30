# cyl-probe

[Reusable rotary jobs](docs/REUSABLE_JOBS.md) can be prepared before scanning.
The Klipper companion fits the selected scan and checks the complete
machine path at each start. Fixed XYZA exports remain available.

Experimental rotary mandrel calibration and printing support for a removable Voron/CoreXY addon running Klipper. The goal is to print thin shells directly onto a tapered mandrel so they can slide off intact. Preserve normal XYZ/E printing; use upstream synchronized extra-axis support for printing rather than rewrite MCU firmware. Older Klipper versions can use independent manual stepper motion for calibration.

## Current status

The bounded Tap scanner supports a full 180-point plan, a shorter
96-point plan and a separate intermediate-angle pass. See the
[scan controls](docs/RUNTIME_SETUP.md#shorter-calibration) and
[first hardware test](docs/FIRST_TEST.md) before enabling motion.
The slicer can preserve LineStudio artwork, wind each cuff continuously
or generate a [single helical wall](docs/ROTARY_TOOLPATH.md#continuous-paths-and-release-tests).
The web service can prepare operator-started print files. Calibration,
clearance, adhesion, release and rotary motion still require physical review.
See the [design](docs/DESIGN.md), [handoff](AGENTS.md) and
[commissioning record](docs/COMMISSIONING.md).

## Geometry

The reference mandrel has a 60 mm radius, a 15 mm cylindrical collar and a 5 degree half-angle taper to s=230 mm (radius 41.190 mm). Calibration holds the radius and taper fixed. It estimates the collar-to-taper transition location, shaft yaw and pitch, and mandrel eccentricity and tilt relative to the shaft. The printer uses its configured radius and taper. For offline fitting, override the reference dimensions with `--radius-mm` and `--taper-deg`.

## Offline usage (Python 3.10+)

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[test]'
pytest -q
python -m cyl_probe simulate --output samples.csv --seed 7
python -m cyl_probe fit samples.csv --seed-center 115 150 75 --output profile.json
python -m cyl_probe plan --seed-center 115 150 75 --output plan.csv
```

Seed center is an approximate XYZ **shaft center at the collar/taper transition**, not the crown or large-end face. Sample CSV columns: x,y,z,a (mm, mm, mm, physical A degrees). XYZ are nozzle contact coordinates in a stable machine frame, corrected for known probe offsets. The planner generates nominal coordinates only; verify machine envelope, support geometry and actual orientation. The simulator uses a skewed shaft and eccentric/tilted mandrel with small measurement noise.

The fit prints a residual/conditioning report and refuses to export an unobservable or poor fit. The profile is an offline diagnostic, not a motion authorization.

## Klipper capture

See [first test](docs/FIRST_TEST.md) for the bounded scanner and [commissioning](docs/COMMISSIONING.md) for installing the optional read-only extra and recording the result of native PROBE commands. The offline package requires NumPy/SciPy; the capture extra does not. No dependencies are installed into Klipper's Python environment by default.

## Repository roadmap

1. Offline geometric recovery and synthetic tests.
2. Qualify native A registration, index homing, Tap capture and bounded probing on the actual Klipper revision.
3. Implement collision-checked automated scan and independent validation.
4. Periodic runout map, profile management and virtual S/A/H transforms.
5. Stock planner feasibility tests; then conditional surface-space planner changes if needed.
6. Toolpath generation and thin-shell printing.

The intent, coordinate definitions, non-goals, safety gates and continuation instructions live in the repository, not in a chat transcript.

For web access, scan-fit refresh, code deployment and the Klipper restart
boundary, see the [operations guide](docs/OPERATIONS.md). The Pi preview
service listens on port 8086; use the printer's private IP or `voron.local`
from the trusted LAN.

## Verified baseline

GitHub Actions [run 49222168219](https://github.com/2-9-4/cyl-probe/actions/runs/49222168219) passed on Python 3.10 and 3.12 (commit df2ab5806b475d5d8497df89e0321799137c42ff): pytest plus simulate/fit/plan CLI smoke tests. This is synthetic/offline validation only. See [commissioning](docs/COMMISSIONING.md) for physical results.

Ordered continuation: [#1 native A/Tap qualification](https://github.com/2-9-4/cyl-probe/issues/1) → [#2 bounded probing](https://github.com/2-9-4/cyl-probe/issues/2) → [#3 physical calibration and mesh](https://github.com/2-9-4/cyl-probe/issues/3) → [#4 transforms and motion planner](https://github.com/2-9-4/cyl-probe/issues/4) → [#5 toolpath and shell printing](https://github.com/2-9-4/cyl-probe/issues/5).

## Runtime setup and PLA commissioning

See [RUNTIME_SETUP.md](docs/RUNTIME_SETUP.md). Install with only `[cyl_probe_scan]`, then fill in geometry and safety limits from the console using `CYL_CONFIG`. No motion is allowed with incomplete settings. Cold probing defaults to on; declare a mounted fixture explicitly to lock out conventional homing, QGL, bed mesh and unrestricted probing. Persist reviewed settings manually in printer.cfg or an included cfg; runtime changes are deliberately not persisted automatically.

## Offline multilayer rotary grid export

See [ROTARY_TOOLPATH.md](docs/ROTARY_TOOLPATH.md). Compile LineStudio
`.cylpath.json` grid centerlines with a fitted diagnostic profile and
explicit limits, then inspect the reconstructed material/machine G-code
paths in a standalone HTML viewer. Supports repeated radial layers,
unwrapped winding and skew/eccentricity-aware crown mapping.
**Offline compilation produces fully commented G-code.**
The compiler now preserves straight crown contours as long moves, refines
curved transforms against a 0.01 mm / 0.02° default midpoint tolerance, and records
surface distance so the native planner audit can report per-move and
time-weighted instantaneous surface/flow rates. Rotary acceleration can be
lowered per job within the registered Klipper limit.

## Pi-hosted toolpath preview

The [preview service](docs/ROTARY_TOOLPATH.md#pi-hosted-preview) accepts a
`.cylpath.json` file and uses the latest accepted completed scan. Inspect
the preview, then download the commented G-code or upload it to Moonraker.
The separate printable upload checks the current profile and native planner,
and stores an executable job for manual start. Neither upload starts a print.
