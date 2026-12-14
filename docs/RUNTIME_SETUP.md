# Runtime configuration and cold PLA probing

## Install first, measure later

Use the same Klipper extras symlink described in FIRST_TEST.md. The initial config can be just:

```ini
[cyl_probe_scan]
```

Defaults: point_only=True, fixture_installed=False, cold_probe=True, cold_max_temp=40 C, contact_window=2 mm, conservative probe/axis speeds. No motion is authorized until all required geometry/bounds are supplied and CYL_CHECK/ARM pass. Do not treat missing settings as zero. Configuration can be edited incrementally from the console while disarmed. Example (angle brackets are placeholders, not commands to paste):

```gcode
CYL_CONFIG TRANSITION_X=<x> SHAFT_Y=<y> SHAFT_Z=<z>
CYL_CONFIG X_MIN=<min> X_MAX=<max> Y_MIN=<min> Y_MAX=<max>
CYL_CONFIG CLEARANCE_Z=<z> SAFE_MIN_Z=<z> MAX_PROBE_TRAVEL=<mm> CONTACT_WINDOW=2
CYL_CONFIG POINT_ONLY=0 FIXTURE_INSTALLED=1 CONFIRM=1
CYL_CONFIG_SHOW
```

The center is shaft center at collar-to-taper transition. All coordinates are raw machine frame, mm; A degrees. +X orientation still required. Clearance must cover full fixture, supports, nozzle and toolhead, and every XY/A move; safe_min_z is raw trigger coordinate, not contact coordinate. Contact window controls bounded descent using actual z_offset. The scanner rejects out-of-range settings, incomplete settings, active flat-bed mesh and hot heaters. CYL_CONFIG_SHOW prints the current settings as cfg text. To persist, copy reviewed values to the included cfg while idle, **especially fixture_installed: True if physically mounted at restart**. No automatic file writes. Restart loses live values and homing. Do not restart with fixture installed until a safe homing/removal procedure exists. Ordinary flat-bed defaults permit conventional commands when fixture is not declared, so set the physical declaration correctly.

Changes require CYL_DISARM; existing samples require explicit RESET=1 (dump first). Changing the physical declaration requires CONFIRM=1. The scanner does not detect the actual fixture, so do not set FIXTURE_INSTALLED=0 unless it has been removed. A mode change is software only, no motion.

## Cold probing

Existing Voron Tap activate_gcode limits a hot target to 150 C; it does not heat a cold nozzle with target 0. Keep that macro unchanged on this printer. Before CYL_CHECK/ARM and throughout probing:
```gcode
TURN_OFF_HEATERS
```
Wait for **both** actual extruder and bed temperatures to be <=40 C (default, configurable 20..45 C). The scanner checks actual and target values before moves/probe and after probe; refuses if target is nonzero. It does not automatically cool the machine or set a warm target. Cold mode is mandatory with fixture installed; it is independently configurable for ordinary flat-bed point testing. Inspect actual Tap activation/deactivation scripts and ensure no heating or motion is introduced. If a future macro actively heats, use printer["cyl_probe_scan"].cold_probe_active in the macro to branch around heating during bounded probe sessions; the ordinary Tap branch must remain intact. This check is not a thermal interlock for arbitrary G-code. PLA can deform from contact force even when cold; check repeatability and rigidity.

## Homing and physical fixture workflow

1. With fixture removed, perform normal G28 and QGL, then G28 Z, BED_MESH_CLEAR, heaters off, cool completely. The existing G28 override artificially sets Z=1 and moves before sensorless XY homing; never assume it is safe when the cone is present. X175 Y175 may be a usable Z datum only if the entire nozzle/toolhead path and vertical descent to the ordinary bed are clear.
2. Raise to a physically verified installation height before mounting. Preserve XYZ homing, motor enable and gantry alignment. Install only if accessible safely without disturbing motor/gantry reference. Declare fixture_installed=1 (CONFIRM=1) and point_only=0 before rotary operation. If installation cannot be done safely with motors enabled, remove the fixture and redesign a safe homing sequence; do not fake XYZ homing with SET_KINEMATIC_POSITION.
3. When fixture declared, the scanner wraps G28, QUAD_GANTRY_LEVEL, BED_MESH_CALIBRATE, BED_MESH_PROFILE, PRINT_START, PRINT_END, PROBE, PROBE_ACCURACY and PROBE_CALIBRATE to reject them. BED_MESH_CLEAR, emergency stop and cancel commands remain available. This is an explicit software guard, not a comprehensive collision interlock: custom macros, raw G1, PAUSE/CANCEL parking and arbitrary commands can still move. Do not use normal print macros, and review cancel/pause behavior before moving. Never bypass guard by pretending fixture was removed. After motor-off/restart, remove fixture to rehome until a separate safe installed-fixture homing sequence exists.
4. Measure approximate center and bounds, configure, physically index A at clearance, enable rotary motor, CYL_CHECK, CYL_ARM CONFIRM=1, then CYL_TEST_POINT and incremental scan as described previously. On legacy Klipper, use independent manual_stepper, no G1 A. No printing yet.

The existing flat-bed workflow is unchanged when the fixture is declared removed, except CYL commands default to cold probing. Do not run QGL on the mounted mandrel. Revisit safe homing/parking with actual dimensions and support positions. Calibration does not correct gross gantry mislevel or mechanical shifts after mounting.
