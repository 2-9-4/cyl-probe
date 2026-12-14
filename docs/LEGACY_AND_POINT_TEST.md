# Legacy Klipper and point-only commissioning

## Compatibility

Reviewed Klipper revision 0532a41c752df66f149cf55d779072f420ee1b6a:
- probe.py blob c467e181e4d54e3c656e57897912cef2c7459baa: ProbeSessionHelper.z_position sets the descent endpoint. Native session returns raw trigger XYZ; subtract z_offset from trigger Z for nozzle contact coordinate. LegacyBound adapts that endpoint to the common scoped restoration path.
- manual_stepper.py blob 40db4a50316ec2746b0f392644d9cb141d25659c: independent do_move(position,speed,accel,sync=True); no GCODE_AXIS=A. Query commanded position from get_position()[0]. Wait for toolhead queue before/after rotation. Scan restricted to 0..270 degrees; old manual_stepper has no independent min/max enforcement. Rotation only at clearance. Never use simultaneous XYZAE commands on this revision.
- Native homing, stepper enable callbacks and toolhead manual_move APIs reviewed; no source changes required for calibration.
- Modern path remains supported by reviewed probe blob and registered A axis. Do not assume capture.py (legacy read-only path) can recover XYZ from old probe status; use bounded point command instead.

## Point-only mode

Use this with the ordinary flat bed, **no rotary fixture installed**. No rotary configuration is required. The only permitted physical motion commands in this mode are a bounded Z probe at current XY and successful vertical retract. Automated scanning is rejected. Point output A=0 is a dummy and not a rotary measurement. The operator performs normal homing and leveling, clears bed mesh, and positions nozzle at reviewed clearance and an accessible clean area.

Install: symlink klipper_extras/cyl_probe_scan.py to ~/klipper/klippy/extras/cyl_probe_scan.py. Copy config/cyl_probe_point.cfg.example into printer config directory and fill in all placeholders. Include it from printer.cfg (before SAVE_CONFIG block); restart when idle. Review nozzle/Tap travel and offset; safe_min_z is a raw trigger-coordinate lower bound, NOT contact-coordinate Z. Use expected nozzle contact Z, with lower endpoint = expected_Z + z_offset - contact_window. Verify physical safety if probe fails at that endpoint. No changes to original homing or probe config required for ordinary flat-bed test.

1. Home/level with flat bed only; BED_MESH_CLEAR; use absolute positioning and verified safe clearance. CYL_CHECK and CYL_ARM CONFIRM=1. The latter asserts operator-verified clearance and envelope; A zero is dummy in point-only mode.
2. First choose an EXPECTED_Z above the real bed such that the entire descent and lower endpoint are above the bed and all obstacles. Run CYL_TEST_POINT EXPECTED_Z=<value>. This intentionally misses: native error, no automatic retract, scanner disarmed. Inspect actual position and CYL_SCAN_STATUS. Recover upward manually after inspection.
3. Return to clearance. CYL_ARM CONFIRM=1. Choose EXPECTED_Z equal to measured nozzle-contact Z near the clean bed. Only proceed if the computed lower endpoint is independently safe even on failure (check available Tap overtravel and mechanical clearance). CYL_TEST_POINT EXPECTED_Z=<value>. Verify reported contact Z, native raw trigger Z, return to clearance, and repeatability. Nozzle should be clean; honor Tap's existing temperature macro. Compare with native PROBE only where the native unrestricted descent is safe.
4. CYL_DISARM. Save console output and relevant klippy.log excerpt. Disable/remove point-only section before switching to rotary configuration.

## Legacy rotary scan

Once hardware is installed, measure actual axis location and swept envelope. Establish a collision-free XYZ home/level procedure; ordinary flat-bed homing, QGL, mesh, park and purge macros must not traverse the attachment. Use a physically indexed rotary and configured degree units (rotation_distance 360 with correct gear ratio). On this revision home/index using native MANUAL_STEPPER while stationary and at clearance, then SET_POSITION=0 after confirming physical index. Explicitly enable motor. Do NOT register GCODE_AXIS or send G1 A. The scanner issues sequential independent moves; the operator must ensure the entire 0..270 arc is safe. Use rotary config template, not point-only. Proceed with CYL_CHECK, ARM, mandatory point test, and single-step scan. Review actual endstop/driver wiring and motion limits before commands.

## Printing

Legacy independent A motion is sufficient for calibration, not coordinated printing. For the latter, plan either an upgrade to a verified newer upstream Klipper with extra axes or a carefully scoped host backport. Neither is required for the first calibration test. Even modern synchronized A needs surface-aware planner work, especially extrusion limits and lookahead. Keep original configuration and firmware backup before upgrading.

Updated setup: see [RUNTIME_SETUP.md](RUNTIME_SETUP.md). Geometry can now be configured without restart. Use fixture declaration and cold probing checks for PLA; existing flat-bed homing must be completed before mounting unless a separate verified homing procedure is implemented.
