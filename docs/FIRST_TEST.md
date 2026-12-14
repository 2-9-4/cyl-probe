# First hardware test: bounded point probe, then scan

**Experimental, not hardware qualified.** No printing yet. Keep the operator at the printer with emergency stop available. Do not run the entire scan until a safe single-point test and no-trigger test pass. A software endpoint is not a mechanical interlock; stopping distance and flex still exist.

## What was inspected

For legacy compatibility and a test without the mandrel, see [LEGACY_AND_POINT_TEST.md](LEGACY_AND_POINT_TEST.md). The modern path below is not the legacy rotary registration procedure.

Upstream Klipper probe.py git blob b295dac262679e260a0dfc4ad09e3d27bba055eb: standard PrinterProbe -> ProbeEndstopWrapper -> DescendToEndstopHelper.descend_until_trigger uses z_min_position as the homing target. The extension temporarily replaces that field within native start/run/pull/end session; restores in finally, including errors. This keeps Tap activate/deactivate scripts and normal native homing/endstop logic. Upstream manual_stepper.py blob b32f9148cf8ac98cae3868a93365a410ea9937ec and toolhead.py blob 5f122435660d90e1beb38b3c3c39b80d36d0e419: registered extra axes appear at their physical position indices via get_extra_axes; manual_move updates G-code state through event and pure A speed is degrees/s. Klipper manual_probe.py returns bed_z=test_z-z_offset; window limits are therefore trigger coordinates expected contact + z_offset. No MCU or Klipper source modification required. The exact probe blob is a deliberate compatibility gate, not a promise other versions are unsafe. Other APIs are checked structurally and need installed-version review.

## Send before the first test

- git -C ~/klipper rev-parse HEAD; git -C ~/klipper status --short; git -C ~/klipper hash-object klippy/extras/probe.py
- printer.cfg and included files that define printer, stepper_x/y/z, probe/Tap, safe_z_home/homing_override, QGL, bed_mesh, axis_twist_compensation, macros for homing/activation/cancel, rotary driver and manual_stepper if present. Remove credentials/tokens, unrelated macros and network secrets.
- Physical shaft orientation, approximate collar transition X, shaft Y and Z in machine coordinates, fixture swept envelope, safe Z clearance, actual index/gear ratio, available X/Y/Z and angular travel, and known nozzle tip geometry. Tell us if narrow end is toward -X; current scanner requires +X.
- If rotary has not been installed, first qualify only the numerical and native Tap portions; do not fabricate coordinates.

## Install and configure after review

Clone repo, symlink klipper_extras/cyl_probe_scan.py into ~/klipper/klippy/extras/cyl_probe_scan.py, use config/cyl_probe_scan.cfg.example as a template; replace EVERY placeholder with verified machine coordinates, include it from printer.cfg. Restart idle. Stock standard [probe] only, zero XY offsets. On reviewed legacy revisions, use independent manual stepper instead of A registration; see legacy instructions. Disable active mesh and axis twist correction; inspect Tap activation/deactivation macros for any motion, especially A. Do not change z_offset just for this test. Home XYZ using a verified safe procedure and physically index rotary using native manual_stepper while unregistered. Register A with conservative explicit LIMIT_VELOCITY and LIMIT_ACCEL; set actual output index to zero BEFORE registration. Do not assume motor-off retains angle. Inspect limits and nozzle clearance at every position including the full 360-degree sweep. Use G-code/manual movement to safe clearance with operator oversight.

CYL_CHECK validates API and all 224 nominal points against configured numerical bounds without motion; it requires XYZ homed, A registered and nozzle already above clearance. It cannot know whether supports obstruct the sweep. Check each predicted contact window vs geometry. A single global safe_min_z is a backstop, not clearance of every fixture. The lower endpoint of each point must be independently physically safe even on a miss.

## Controlled sequence

1. At known collar crown (XY), physically indexed A=0, clearance Z, run CYL_CHECK. If incompatible, stop and share logs/version. CYL_ARM CONFIRM=1 asserts verified envelope and physical index zero. This command does not move. Do not use RESET=1 without saving existing CSV.
2. CYL_TEST_POINT EXPECTED_Z=<measured nominal nozzle-contact Z> probes at current XY/A only, one sample, no retries. On valid contact, retracts vertically to clearance. No XY/A motion. Compare result against normal Tap probing and repeatability. Expected Z is contact Z (not raw trigger Z).
3. Deliberate safe no-trigger test: use an empty, independently verified safe location within the approved XY envelope, choose a contact window whose lower endpoint is above any obstruction/bed. Re-index/rearm as required. Confirm native no-trigger error, no further movement, disarmed status, restored native endpoint (inspect log/behavior). Do not test a miss by deliberately probing into the fixture. Recover manually only after inspection; no automatic retract after failure.
4. Return to A=0 and clearance, rearm after reviewing results, and complete another successful CYL_TEST_POINT (mandatory per arm). CYL_SCAN_RUN COUNT=1 executes the first nominal point (retract/clearance, rotary, XY, bounded descent, successful vertical retract). Inspect actual location and contact. Repeat individual points to validate both ends and each rotary orientation before using multiple points. CYL_SCAN_RUN COUNT=7 CONFIRM=1 is a batch of seven points. Full scan is 224 points; avoid unattended execution. No automated resume after a fault; dump rows before resetting. Any home/motor-off event and watched individual XYZ/A motor disable callback disarms; skipped steps, physical slip or external driver power loss may not be detectable. Operator must disarm and reindex if uncertain.
5. CYL_SCAN_DUMP outputs x,y,z,a CSV; save to file; use offline fitter. CYL_SCAN_STATUS shows arm/fault/progress. CYL_DISARM issues no movement. Return to normal mode only after manual clearance and rotary unregistration. Record klippy.log and actual independent diameter/runout measurements.

## Limitations

Scanner uses nominal sampling at four angles, fixed x stations relative to transition seed, assumes small skew and known approximate collar location. If the seed is off, collar samples may be lost and fit rejected. Does not search blindly for edges. No angular encoder feedback, no automatic home, no automatic fit on Pi, no saved profiles or print transform. Explicit operator assertion required for initial index and clearance. No automatic recovery movement, no claim of hardware safety. Tests exercise scoped restoration, dry plan, numeric bounds, mandatory point test, ordered fake motion and no recovery motion on error; full integration with real Klipper hardware remains unverified.

Updated setup: use [RUNTIME_SETUP.md](RUNTIME_SETUP.md) for adjustable live coordinates, mandatory PLA cold-probe checks and fixture declaration. Earlier installation and homing examples must be read in that context. Do not run conventional G28 with the fixture installed.
