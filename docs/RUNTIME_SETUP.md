# Runtime configuration and cold PLA probing

## Install first, measure later

Use the same Klipper extras symlink described in FIRST_TEST.md. The initial config can be just:

```ini
[cyl_probe_scan]
```

Defaults: point_only=True, fixture_installed=False, cold_probe=True, cold_max_temp=40 C, contact_window=2 mm, conservative probe/axis speeds. No motion is authorized until all required geometry/bounds are supplied and CYL_CHECK/ARM pass. Do not treat missing settings as zero. Configuration can be edited incrementally from the console while disarmed. Example (angle brackets are placeholders, not commands to paste):

```gcode
CYL_CONFIG TRANSITION_X=<x> SHAFT_Y=<y> SHAFT_Z=<z> AXIAL_DIRECTION=-1
CYL_CONFIG RADIUS=<mm> COLLAR_LENGTH=<mm> TAPER_LENGTH=<mm> TAPER_ANGLE=<deg>
CYL_CONFIG X_MIN=<min> X_MAX=<max> Y_MIN=<min> Y_MAX=<max>
CYL_CONFIG CLEARANCE_Z=<z> SAFE_MIN_Z=<z> MAX_PROBE_TRAVEL=<mm> CONTACT_WINDOW=2
CYL_CONFIG POINT_ONLY=0 FIXTURE_INSTALLED=1 ALLOW_FIXTURE_G28=1 CONFIRM=1
CYL_CONFIG_SHOW
CYL_DRY_RUN
```

The center is the shaft center at the collar-to-taper transition. All coordinates are raw machine-frame mm; A is degrees. `axial_direction` is `1` when stations progress toward +X and `-1` when they progress toward -X. `radius`, `collar_length`, `taper_length`, and `taper_angle` define a constant-radius collar followed by a straight linear taper. The scan plan places three collar stations, the transition, and five taper stations as fractions of the configured lengths. This supports different straight-collar/linear-taper mandrels by changing config values; stepped or curved profiles need a different scan plan. `allow_fixture_g28` only permits the existing G28 command when the fixture is declared installed; use it only when the exact installed-fixture homing path and follow-up clearance moves have been physically verified. The scanner still blocks QGL, bed-mesh calibration/profile, print start/end and native unrestricted probes. It does not automatically lift to clearance after G28. Clearance must cover the full fixture, supports, nozzle and toolhead, and every XY/A move; safe_min_z is raw trigger-coordinate lower bound, not contact-coordinate Z. Contact window controls bounded descent using actual z_offset. The scanner rejects out-of-range settings, incomplete settings, active flat-bed mesh and hot heaters. CYL_CONFIG_SHOW prints current settings as cfg text. To persist, copy reviewed values to the included cfg while idle. No automatic file writes. A restart clears homing/arming; use only the verified G28 path if the fixture remains installed.

`CYL_DRY_RUN` is a report-only command. It needs complete rotary geometry values but does not require XYZ homing or A registration and does not move the printer. It prints the XYZ/A extrema, the predicted low/high raw probe endpoints, maximum descent from clearance, and how many points violate configured XY or machine XYZ limits. The five transverse samples at each calibration station are clipped to `y_min..y_max`; set these to the real accessible nozzle range, then rerun the dry run until the numbers match the physical envelope. It cannot verify actual contact, fixture collisions, or Tap behavior.

The scan plan uses one absolute safe Y band and recomputes the fractional offsets at each axial station from that station's radius, so the sample locations adapt as the taper narrows. This is geometric adaptation only; it does not infer heat-block clearance. Operator-confirmed safe bounds are required, and a plausible Tap Z result cannot prove the heater block was clear. `probe_approach_clearance` defaults to 5 mm and starts each bounded probe above the high end of its accepted contact window; `CYL_DRY_RUN` reports the resulting approach Z range and descent travel. The offline fitter checks transverse azimuth coverage after undoing A, and its report includes total material-frame azimuth coverage and minimum span per A angle.

The default scan is 180 points at A=0°, 90°, 180°, and 270°. In native rotary mode, `CYL_CONFIG INTERMEDIATE_ANGLES=1` adds 36 validation points at A=45°, 135°, 225°, and 315°. Each of those angles samples three transverse positions at an existing collar, mid-taper and narrow-end station. Run `CYL_DRY_RUN` again and review the full physical sweep before arming. Set `INTERMEDIATE_ANGLES=0` to return to the four-angle scan. Legacy sequential rotation uses only the default four angles.

Changes require CYL_DISARM; existing samples require explicit RESET=1 (dump first). Changing the physical declaration requires CONFIRM=1. The scanner does not detect the actual fixture, so do not set FIXTURE_INSTALLED=0 unless it has been removed. A mode change is software only, no motion.

## Cold probing

Existing Voron Tap activate_gcode limits a hot target to 150 C; it does not heat a cold nozzle with target 0. Keep that macro unchanged on this printer. Before CYL_CHECK/ARM and throughout probing:
```gcode
TURN_OFF_HEATERS
```
Wait for **both** actual extruder and bed temperatures to be <=40 C (default, configurable 20..45 C). The scanner checks actual and target values before moves/probe and after probe; refuses if target is nonzero. It does not automatically cool the machine or set a warm target. Cold mode is mandatory with fixture installed; it is independently configurable for ordinary flat-bed point testing. Inspect actual Tap activation/deactivation scripts and ensure no heating or motion is introduced. If a future macro actively heats, use printer["cyl_probe_scan"].cold_probe_active in the macro to branch around heating during bounded probe sessions; the ordinary Tap branch must remain intact. This check is not a thermal interlock for arbitrary G-code. PLA can deform from contact force even when cold; check repeatability and rigidity.

## Homing and physical fixture workflow

1. The owner has physically checked and confirmed this printer's installed-fixture route: heaters stay off, G28 ends in absolute mode at X175 Y175 Z10 with Z homed on the magnetic sheet; then `G90`, vertical-only `G0 Z175`, then horizontal-only `G0 X235 Y25` are clear. X235 is approximately the flat-face datum. Z175 is 8 mm above the reported highest fixture point Z167. This validates those exact staged moves.
2. Preserve XYZ homing and motor enable during this route. Do not combine the vertical and horizontal legs into a diagonal move. The scanner now has `allow_fixture_g28`, which must be explicitly enabled with `fixture_installed=1` to permit G28; it does not automate the separate lift and XY move. The center reference X235/Y25/Z167 is not a measured rotary shaft center, and the full angular swept envelope and Tap/probe lower bound remain to be established.
3. When fixture declared, the scanner wraps G28, QUAD_GANTRY_LEVEL, BED_MESH_CALIBRATE, BED_MESH_PROFILE, PRINT_START, PRINT_END, PROBE, PROBE_ACCURACY and PROBE_CALIBRATE. With `allow_fixture_g28=1`, only G28 is passed through; all the other listed commands remain blocked. BED_MESH_CLEAR, emergency stop and cancel commands remain available. This is an explicit software guard, not a comprehensive collision interlock: custom macros, raw G1, PAUSE/CANCEL parking and arbitrary commands can still move. Do not use normal print macros, and review cancel/pause behavior before moving.
4. Measure approximate center and bounds, configure, physically index A at clearance, enable rotary motor, CYL_CHECK, CYL_ARM CONFIRM=1, then CYL_TEST_POINT and incremental scan as described previously. On legacy Klipper, use independent manual_stepper, no G1 A. No printing yet.

For the owner-verified installed-fixture route, `CYL_HOME CONFIRM=1 EXPECTED_Z=<contact Z>` performs G28, Z-only lift to 175, XY-only move to X235/Y25, rotary zero/register, arm and one point test. The helper sets the runtime fixture-installed and cold-probe declarations; it does not save config. It requires an explicit expected contact height, refuses to reset saved-in-memory scan rows, and stops disarmed on any error. Only use it with an operator present after verifying the installed fixture and physical rotary index. The speed values are user-selected finite positive settings without plugin ceilings.

The existing flat-bed workflow is unchanged when the fixture is declared removed, except CYL commands default to cold probing. Do not run QGL on the mounted mandrel. Revisit safe homing/parking with actual dimensions and support positions. Calibration does not correct gross gantry mislevel or mechanical shifts after mounting.

## Shorter calibration

With the updated scanner loaded, select `CYL_CONFIG FAST_SCAN=1` while
disarmed, or set `fast_scan: True` in the scanner section. The default
`FAST_SCAN=0` retains all 180 points. The short plan takes 24 contacts per
cardinal angle, in the original order. It keeps five transverse positions
at the outer two collar stations and the 75/215 taper station. It keeps
both edges and the middle position at the transition seed and the 135/215
and 200/215 taper stations. The optional intermediate pass still adds 36
points, giving 132 total in fast mode. Use `python -m cyl_probe plan` with
`--fast-scan` for the nominal +X layout without machine-specific clipping.

Save any rows before changing settings. Run `CYL_DRY_RUN` for each plan.
The feed-only estimate uses nominal trigger heights and requested speeds.
Machine limits, acceleration, probe synchronization and batching affect
actual time. A smaller `probe_approach_clearance` moves the changeover to
probe speed closer to the same upper trigger bound, subject to the same
clearance cap. Review those heights independently. Follow FIRST_TEST.md,
including cold conditions, the miss test and attended single-point checks,
before batching. Keep the full plan for baseline and repeatability checks.
