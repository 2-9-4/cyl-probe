# Reusable rotary jobs

A `.rotary.gcode` file stores the original axial stations, unwrapped material
angles, radial layer settings, process overrides and temperature targets. It
contains no calibration or precomputed machine moves. You can prepare the
file before probing and start it again after a rescan. Existing fixed XYZA
files keep their original coordinates. Use the source artwork to make a
reusable version.

## Make a file

In the web slicer, select a cylinder path and the usual settings. Set the
temperatures and choose **Download reusable G-code** or **Upload reusable
G-code**. Upload is enabled when Klipper reports `portable_jobs` and only
stores the file. No preview or fit is required. With no saved fit, **Build
preview** uses the scanner's nominal center, radius and taper. The nominal
preview is for inspection only. The web service can also display an older
saved fit. Neither is a fallback calibration at print time.

You can also package a job offline. For example, with a test temperature
and the source file's layer settings, run

```sh
python -m cyl_probe portable examples/grid.cylpath.json --hotend 210 --output grid.rotary.gcode
```

Optional arguments include `--bed`, `--later-hotend`, `--later-bed`,
`--junction` and `--options overrides.json`. The latter takes a JSON object
of effective process overrides, e.g. `{"uniform_speed":true,"flow_ratio":0.98}`.
Use the web slicer to apply a saved browser settings file. CLI packaging
leaves machine and process checks to print start. Blank settings follow
the printer defaults at that start.

**Placement can change with the scan.** The standard auto-placement
algorithm can slide a frustum along the taper to meet the radius tolerance.
Choose **Keep the file's axial position** to fix the material stations and
reject mismatched radii. Review placement, winding, clearance and speeds
again after fixture or calibration changes.

## Start from virtual SD

Use the existing attended fixture procedure and review the full route.
The printer needs homed XYZ, the physically indexed native A axis, enabled
motors, a clear flat-bed mesh and zero XYZ/A offsets. Start the original,
unmodified file from its beginning. Do not stream the lines from a console.

- **Use the selected scan.** Complete the scan or explicitly select a
  registered CSV using `CYL_SCAN_LOAD FILE=...`. Stage at the file's
  clearance Z (including Z offset) and indexed initial A. Run
  `CYL_PRINT_ARM CONFIRM=1`, then start the file. The worker fits the same
  selected rows as a normal `CYL_FIT` using the default gates and axial
  direction. No separate fit command is needed. A diagnostic
  `CYL_FIT FILE=...` or temporary diagnostic overrides do not select a scan.
  After a restart, complete or load a scan again.
- **Scan at start, experimental.** Begin with a fresh cold scanner arm,
  a passed bounded point test, empty scan buffer and physical A0 at scan
  clearance. Check the full sweep including the return to A0 from the final
  scan angle and the path from the final XY to the print. Set
  `initial_a_deg` to 0 in the limits file. Staging and full-clearance moves
  use the scanner's active `clearance_z`. The job's Z offset applies to the
  print path. The limits file's `safe_z_mm` is used for selected-scan jobs
  and standalone previews and exports. Use
  `CYL_PRINT_ARM CONFIRM=1 SCAN_FIRST=1` and start the same file. This
  one-shot arm authorizes the full scan, return and print. The file cannot
  arm itself, discard existing rows, home or set the index. A file and
  settings check runs before the first scan point. Each point uses the
  existing bounded cold probe procedure. Only a successful fit and planner
  check allow the return rotation and print start. Stay at the machine.

The worker stops on incomplete or rejected data, incompatible geometry,
motion limit violations or native planner rejection. Inspect any failure
before recovery. There is no automatic retry or recovery move. Follow the
existing cancel/end procedure for an interrupted print. The checks cannot
detect a slipped fixture, lost physical index or interference with supports.

## Implementation and installation

Keep the scanner symlink into the full checkout. Its companion
`klipper_extras/cyl_job.py` registers `CYL_JOB_BEGIN` and `CYL_JOB_STEP`
through the existing scanner section. No new section or Klipper patch is
needed. The optional `job_limits` setting defaults to
`~/cyl-probe-data/web-limits.json`. Use the same limits as the web service.
The Klipper Python environment needs Python 3.10+, NumPy and SciPy for
the separate worker. A service restart while idle is needed to activate
the staged module.

The file carries an integrity digest and numbered records with base64 JSON
in comments. At start Klipper launches a local worker with the selected rows
and current limits. It recalculates the entire route, crown interpolation,
surface length, feed and extrusion, then runs the native CoreXY planner audit.
Compilation may take minutes on a Pi. The worker timeout is ten minutes.
Avoid concurrent large preview builds on a memory-constrained host.

The worker writes a temporary command stream. The SD dispatcher yields
between commands and repeats a record when the fitted path requires more
subdivisions. File progress approximates command count. Existing
`CYL_PRINT_BEGIN`, `CYL_G1`, normal travel, temperature, fan and
`CYL_PRINT_END` handling apply. The fit stays fixed throughout the print.
Ordinary G1 commands outside the job keep their usual meaning.

On successful completion, the nozzle retracts and lifts to clearance.
`CYL_PRINT_END` waits for that motion, shuts off the heaters and part fan,
restores the rotary planner limits and sends `M18` to disable the motors.
Home the printer and re-establish the physical A index before the next job.

## Mandrel collar purge and heating

The slicer stages XY at clearance over the constant-radius mandrel collar,
waits for arrival with M400 and then issues the bed and nozzle heat waits.
A separate sacrificial turn runs 2 mm toward the large end from the fitted
transition (S=13 mm), at up to 20 mm/s with first-layer cuff flow. The
nozzle lifts to full clearance before moving to the part. Both printed
cuffs retain their complete paths. Single walls and cuffless designs also
get the purge. Designs overlapping the purge strip are rejected.

Verify the full sweep and end clearance. Remove any leftover purge ring
before repeating a job. Regenerate older fixed files. Reusable files pick
up this behavior on their next compilation.
