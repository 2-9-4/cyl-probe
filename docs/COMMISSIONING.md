# Hardware commissioning

## Printer review (2026-12-22)

Read-only inspection of the user's printer found:

- Klipper revision: `9ef7a5b018ce7e5c35ea1a5f25ffe332d9bf9247` (working tree clean).
- `probe.py` blob: `b295dac262679e260a0dfc4ad09e3d27bba055eb`.
- `manual_stepper.py` blob: `b32f9148cf8ac98cae3868a93365a410ea9937ec`.
- `toolhead.py` blob: `5f122435660d90e1beb38b3c3c39b80d36d0e419`.
- These match the modern API blobs reviewed in [FIRST_TEST.md](FIRST_TEST.md). The scanner extra is symlinked into the installed Klipper tree, and its SHA-256 matches this checkout (`d9c01d4a6aef165f40093d978f1def5e00b46870d4aededbf48d4dc8366edcb1`).
- The active config includes `cyl_probe.cfg`, with `point_only: True`, `fixture_installed: False`, and cold probing enabled. It has a configured rotary manual stepper, but does not register A at startup. This is consistent with point-only commissioning on the flat bed; it does not establish permission to mount or rotate the fixture.
- The native Tap has zero XY offsets, three-sample median probing, and an activation macro that waits for a hot nozzle threshold only when needed. The installed bounded scanner uses its cold-probe path and checks actual/target temperatures. The printer's homing override sets a temporary Z position and moves before XY homing, then homes Z at a configured XY location; this is not safe to run with the mandrel installed. QGL probe coordinates are commented out in the inspected config.

This initial review confirmed software/API compatibility only. At that time, the config had `point_only: True` and `fixture_installed: False`. The owner supplied the physical layout: narrow end toward -X, cylinder toward -Y, approximate mandrel center Y=25, flat-face datum X=235, highest point Z=167, and Z=175 clearance. The owner then physically checked the exact staged route; see below. Shaft-center coordinates, full angular swept envelope, probe lower bound and rotary index are still not established. Rotary scan is **not ready**.

The owner and assistant physically checked the installed-fixture route: heaters off, G28 ends at X175 Y175 Z10, then a separate Z-only move to Z175 and XY-only move to X235 Y25 are clear. After deploying commit `9733035`, Klipper was restarted and the assistant ran that exact staged route. Klipper is ready, homed, and reports X235 Y25 Z175 in absolute mode. Heater targets are zero and temperatures were below 40 C. The scanner status shows `fixture_installed=True`, `point_only=False`, `allow_fixture_g28=True`, `axial_direction=-1`, no entered geometry/bounds, disarmed, and zero scan points. Rotary A is not registered. No probe or rotary movement was performed. This closes the installed-fixture homing/clearance route only. X235/Y25/Z167 is not a measured rotary shaft center and the whole angular swept envelope has not yet been characterized. The scanner changes allow only G28 through the fixture guards and reverse nominal station X direction; they do not validate probing or rotation. See [RUNTIME_SETUP.md](RUNTIME_SETUP.md) and [FIRST_TEST.md](FIRST_TEST.md).

The user then requested estimated geometry and a report-only dry run. Seeds were populated from the nominal shape: transition (220,25,107), radius 60, collar 15, taper 215 at 5 degrees, direction -X, clearance 175, safe floor 140, maximum probe travel 40, window 2. These are estimates: X=220 is face X235 minus nominal collar length; Z=107 is reported top Z167 minus nominal radius 60. `CYL_DRY_RUN` reported 224 points, X=20..230, Y=-5..55, contact Z=143.808..167, raw trigger window=141.258..168.450 (Tap Z offset -0.550), maximum descent 33.742, and **24 points outside machine XYZ limits** because printer Y minimum is 0. No probe or rotary move occurred. Set `Y_MIN=0` and rerun `CYL_DRY_RUN`; the scan planner then clips its transverse samples to the configured Y range. Klipper was restarted to load the dry-run code, and the report was run afterward. The printer is ready but currently unhomed and A is unregistered. No G28 or motion was sent after that restart.

After the owner set runtime `Y_MIN=0`, the dry run passed with adjusted transverse samples. Owner registered A at zero, armed, and performed the no-trigger test (`EXPECTED_Z=172`), which returned `No trigger on probe after full movement`; this was the expected miss, and scanner disarmed without recovery motion. After manual clearance and rearming, a bounded point at X235 Y25 A0 with `EXPECTED_Z=167` passed at nozzle-contact Z=168.53125. The seed was updated to `SHAFT_Z=108.531`; dry-run and CYL_CHECK passed. A repeated point test returned Z=168.5375. The first `CYL_SCAN_RUN COUNT=1` point at X230 Y0 A0 passed at Z=163.27375. The next single-point command targeted X230 Y9.16875 A0 and Klipper reported contact Z=166.53375, then scanner faulted with `Unexpected XY/A after probe`. Live status after the fault showed X230 Y9.16875 Z165.9825, A0, scanner disarmed, scan index 1; there was no automatic retract. The owner suspects possible heat-block contact; this has not been confirmed. The reported Z is close to the nominal surface prediction, but the old post-probe XY/A consistency failure did not expose actual deltas. Commit `ab446f1` now reports those deltas and uses a 0.02 mm XY result tolerance; all 32 offline tests pass. It is deployed. The owner reported the toolhead at clearance before deployment; Klipper was restarted without any G-code movement. Current Klipper state is ready but XYZ is unhomed and A unregistered. Persistent config now retains `SHAFT_Z=108.531` and `Y_MIN=0`. Do not resume scans until the owner has rehomed and re-registered A at the physical zero.

The owner subsequently rehomed/re-registered and resumed single-point scans. Points X230/A0 at Y=0, 9.16875, 18.33125, 27.5, 36.66875 and 45.83125 returned respectively Z=163.20125, 166.48000, 168.13625, 168.37500, 167.30875 and 165.50875; Y=0 was identified by the owner as heat-block contact, while Y≈9.17..45.83 were accepted. At Y=55 the Tap result was Z=165.82375, outside the expected window; scanner faulted/disarmed at index 6. The six accepted rows were dumped before reset. The live and persistent band was narrowed to Y=12..43; a report-only dry run passes for 224 points. Subsequent scan points at Y=12,17.169,22.331,27.5,32.669,37.831,43 and at X225/Y12 were accepted, but the owner considers Y=43 too far from center/too close to heat-block contact. Current live status: X225 Y12 Z175, A=0, scanner armed at index 8, bounds Y=12..43. Recommendation is disarm, dump those eight rows, set `Y_MAX=35` with `RESET=1`, then rerun dry-run and review before restarting scan. The scan planner already rescales transverse offsets at each taper station to fit absolute Y bounds. The offline fit gate has been changed to use material-frame azimuth coverage across A, so it can evaluate a narrower safe Y band; code is pushed, but the printer's scan limits have not yet been changed to Y_MAX=35.

The original capture extra does not issue moves. The separate experimental scanner does; see [FIRST_TEST.md](FIRST_TEST.md) for its safety gates and installation. This document covers the read-only capture path. The following steps are for an operator familiar with Klipper. Do not use nominal values as motion limits.

1. Record the exact Klipper revision (git -C ~/klipper rev-parse HEAD). Verify Tap normal operation, temperature activation and a Z home location clear of the entire addon. Review QGL, homing, cancel, purge and park macros.
2. Configure a manual_stepper with the user's own pins, gearing and conservative validated speed/acceleration. Confirm actual output rotation against commanded angle; use an index sensor and establish physical A=0. Current upstream supports MANUAL_STEPPER STEPPER=rotary GCODE_AXIS=A; check actual installed command help/source before use. Only register/unregister while stationary; verify the position retained across registration. Never rotate with the nozzle near the cone.
3. Install the capture extra by symlinking klipper_extras/cyl_probe_capture.py into ~/klipper/klippy/extras/ and add [cyl_probe_capture] to printer.cfg. Restart only with the printer idle. This extra does not change motion behavior and does not import numerical dependencies.
4. With the operator in control, establish safe clearance and verify the native PROBE's entire downward travel is safe even if it misses. Do NOT probe if it would hit fixtures or exceed safe travel on a miss. The standard probe may descend to Z position_min. No automated scan is provided yet.
5. Run CYL_CAPTURE_CLEAR to clear the in-memory capture buffer. At each verified location, execute native PROBE, then CYL_CAPTURE A=<actual physical angle>. The command records the latest native probe result, not the current position. The operator must ensure it is fresh, no rotation or XY move intervened, and A is correct. CYL_CAPTURE refuses an identical repeat unless REPEAT=1; a different A does not prove freshness. CYL_CAPTURE_DUMP emits CSV rows to the console; copy only the header and numeric rows into samples.csv. Buffer is volatile across restart. No automatic file writes.
6. Take a few safe transverse points in the collar and taper, verify contact coordinate convention against known gauge geometry, then add axial stations and several A angles. Keep clear of the ends/supports. A printed cone and Tap force may deflect; verify repeatability at each end. Use external fit CLI, independently measure radius and validate held-out points. A profile cannot authorize motion.
7. Disable/remove extra and rotary registration before conventional printing as appropriate. Do not rely on the extra as an interlock.

## Scan fit and approach update (2026-12-23)

The owner completed a 224 point scan after changing to a longer nozzle. Offline fitting with the configured -X axial direction (reflect X and A into the fitter's canonical +X direction) returned radius 61.342 mm, taper 5.556 degrees, RMS 0.0496 mm and maximum residual 0.1291 mm. The diagnostic rejected the result because only 28 points fell on the collar side and they were too close to the fitted transition (X228.66) to satisfy collar coverage. Do not treat these values as an accepted profile. `CYL_FIT` was added to analyze the in-memory buffer without saving an intermediate file, and can also read a saved CSV after restart.

The next planned scan adds one outer collar station at X232.5 for the current X220 transition and 15 mm collar, increasing the plan from 224 to 252 points. This is a software plan update only; X232.5 and its A-swept transverse samples have not been physically reviewed. Run CYL_DRY_RUN and inspect the point list and full swept envelope before scanning. Each point also uses a 5 mm conformal approach margin above the high edge of its accepted probe window. The native one-sample probe call and vertical return to full clearance remain synchronized. The Tap activation script has no unconditional dwell; it only waits if temperature thresholds are exceeded, while scanner cold checks require heaters off and <=40 C. No explicit post-contact G4 was found in the scanner. Apparent pause can include the vertical retract to clearance at configured z_speed.

## Completed 252-point scan and validation

The owner completed the 252-point scan. All rows were recovered from Moonraker console history and the buffered diagnostic was reproduced offline. The fit had rank 11, condition 336, and 84 collar and 168 taper samples. The fitted collar radius was 60.370 mm, the taper was 4.895°, and the in-sample residual was 0.0513 mm RMS and 0.1154 mm maximum. Use this as the initial geometry for offline transform development.

Refitting nine times, each time withholding one whole axial station across all four A angles, produced a pooled 0.0564 mm RMS and 0.1347 mm maximum radial prediction error. The maximum meets the initial 0.15 mm target and the RMS exceeds the 0.05 mm target. This checks axial prediction within one scan. Intermediate A angles, repeatability after rehoming or remounting, independent diameter and indicator runout, and the actual first-layer gap still need validation.

Mean signed residuals at A=0°, 90°, 180°, 270° were −0.051, +0.040, −0.039, and +0.036 mm. A trial correction proportional to cos(2A), fitted separately in each training fold, reduced the pooled held-out axial RMS to 0.0392 mm. The same four A angles were present in each training fold, and sin(2A) is zero at all four. The result motivates checking intermediate angles before adopting a periodic correction. Repeat a few original points in a different A order to check whether the pattern follows angle or scan sequence.

The 252-point scan took 16 min 18 s from the first to the last recorded point, including gaps between batches. Median time between point responses was 3.17 s and ranged by station from about 2.75 s near the collar to 5.69 s near the narrow end. The current scan travels to full clearance between points.

An offline replay keeping both Y endpoints and the three central samples at all nine stations used 180 points. Against the 72 omitted points it gave 0.0511 mm RMS and 0.1080 mm maximum, with fitted radius and taper shifting by +0.018 mm and +0.002°. A six-station replay with five Y points per station retained two collar stations and the existing farthest taper station. It used 120 points and gave 0.0529 mm RMS and 0.1165 mm maximum against omitted points, with radius and taper shifting by +0.023 mm and +0.001°. The three-Y-point replay across all nine stations shifted the fitted radius by −0.149 mm despite similar residuals. Keep five transverse samples in the first shorter-plan trial. The replays share the original scan's systematic errors and sampling angles.

For the next operator-reviewed validation, use a small fixed set at 45°, 135°, 225°, and 315°, spanning the collar, mid-taper and narrow end, plus a few repeats at the original angles. Use the fit to propose locations and contact heights offline, and review the swept path and miss-safe endpoints before probing. Compare those new samples against the existing fit without refitting first. A shorter fixed scan and separate validation set can be evaluated before adding live adaptive point selection. The analysis used read-only printer access and made no scanner or configuration changes.

## Shorter scan and toolpath preview deployment

The scanner now uses five transverse samples at each of the nine axial stations. The optional intermediate-angle pass adds three transverse samples at each of three existing axial stations for each of four additional A angles. On the Voron, both the 180-point and 216-point plans passed numerical dry-run bounds. The intermediate-angle mode was enabled at runtime after the host restart, and the previously active volatile geometry was restored. The scanner was disarmed, XYZ unhomed, A unregistered, and heater targets zero. No printer motion or config-file edits were made. Review and test the new sweeps under operator control before running the added points. With a complete scan, use `CYL_FIT HOLDOUT_INTERMEDIATE=1` to compare them against the fitted cardinal-angle geometry.

At the configured speeds, the previous scan's commanded Z distances account for about 3.6 minutes of approach and retract travel and 5.5 minutes of probe-speed descent at constant speed. These are distance-based estimates. They exclude acceleration, synchronization and other overhead. The conformal approach margin is a candidate for a controlled single-point timing trial because a reviewed reduction trades slow descent for faster approach and preserves the programmed miss endpoint. Validate clearance, trigger behavior and repeatability before changing it. Preserve full clearance between XY/A moves.

PR #6 was merged and the offline compiler was verified on the Pi using the archived physical scan and reverse-X profile. The example compiled into commented G-code, and the independent preview reproduced the same HTML. This verifies the offline workflow. Synchronized rotary deposition and the first layer still require physical qualification.

## 180-point calibration and Pi preview service

The owner completed a new 180-point scan after the shorter-grid deployment. It passed the diagnostic gates with 40 collar and 140 taper samples, 0.0520 mm RMS and 0.1218 mm maximum radial residual. The updated fitter now references the shaft at the projection of the fitted transition and uses seed X only for initialization. Refits with substantially different initial X estimates recovered the same transition within 0.00001 mm for these data. This measures numerical stability on one dataset. Independent angular validation remains pending.

The archived 180-point scan seeded the Pi's active preview profile. The service reads subsequent completed scans through the scanner's Moonraker status and saves accepted fits. At this stage it compiled and uploaded commented dry-run files only. It now also supports operator-started printable uploads. The service was later changed to direct trusted-LAN access on port 8086; see [ROTARY_TOOLPATH.md](ROTARY_TOOLPATH.md) and [OPERATIONS.md](OPERATIONS.md). Klipper restarted without printer motion, and the physical scan settings were preserved. The active 180-point dry run passed its numerical bounds.

Verified saved-scan selection on the Pi using the archived 180-point CSV. `CYL_SCAN_LOAD` reported the source path, `CYL_FIT` accepted the loaded rows, and `CYL_SCAN_DUMP` reported a new absolute path. The saved rows matched the archive numerically, and the preview service selected the loaded scan. XYZ stayed unhomed, A unregistered and heater targets zero.

The owner supplied a 154,415-move cylinder path that exceeded the preview service's original 100,000-move budget. The optimized compiler produced byte-identical commented G-code in a before-and-after comparison. The deployed 300,000-move service generated the preview in 53 seconds on the Pi, with a 5.35 MB compressed response. The test exercised preview and download through the SSH tunnel without submitting a job to Moonraker.

## First-print readiness

The frozen 180-point profile scored 0.0725 mm RMS and 0.1729 mm maximum against the archived 252-point scan. The reverse comparison gave 0.0705 mm RMS and 0.1517 mm maximum. Both exceeded the initial independent validation targets of 0.05 mm RMS and 0.15 mm maximum. The scans share cardinal angles, so intermediate-angle validation and an independent diameter/runout check remain open.

The offline audit used the installed Klipper revision `9ef7a5b018ce7e5c35ea1a5f25ffe332d9bf9247` and a private numeric settings snapshot. The 154,415-record job passed the modeled stock move checks. All 150,618 deposition moves were mixed XYZ/A. Of those, 3,064 exceeded the configured XYZ-equivalent cross-section limit and were accepted under the small-extrusion allowance. The audit estimated 4 hours 5 minutes of motion, over 200 turns of unwrapped A range and approximately 225 turns of total A travel. This checks numerical planner acceptance and timing only. Gap, physical clearance, continuous travel, print-state extrusion behavior and thermal stability are still commissioning gates. See [ROTARY_TOOLPATH.md](ROTARY_TOOLPATH.md#offline-checks-before-the-first-print) for the first-print sequence.

## Web process controls and time estimates

The 154,415-record job contains about 157 m of deposition. The emitted feeds gave 230 minutes before acceleration, including 131 minutes depositing, 59 minutes of Z travel, and 39 minutes of XY travel. Only the preview service was restarted for per-job speed, layer count, flow, and cooling controls. The original settings still produce byte-identical output.

The browser workflow was verified on the Pi with the current fit and a faster diagnostic settings comparison. The output retained all 154,415 records, applied the flow override to deposition, and carried the requested first and later layer fan values as commented commands. The feed-only estimate was 54.5 minutes, and the native Klipper estimate was 104.8 minutes without modeled rejections. At the current configured Z speed limit, the job's full-clearance lifts alone account for about 19.7 minutes before acceleration. None of the comparison settings were applied to the printer.

## Stroke ordering and modeled local travel

With the original ordering and full-clearance travel, layer one raised Z 335 times. Individual rises were 4.1 to 22.6 mm, with a 22.5 mm median. This took 29.6 minutes of feed-only vertical travel at the original preview speed, or 9.9 minutes at the configured machine Z maximum. The earlier nearly 20 minute estimate at the machine maximum covered two layers.

On the same fit and full job, nearby-endpoint ordering with reversals and a 0.5 mm local clearance margin preserved the approximately 157 m deposition path. Typical layer-one rises were about 0.76 mm. In the faster modeled comparison, two-layer Z travel was 1.0 minute feed-only and 1.9 minutes in native lookahead. Total native time was 73.8 minutes, of which 66.5 minutes was deposition. The same travel strategy gave 75.8 minutes at half the proposed surface feed. One optimized layer remained about 37 minutes with the current junction settings. Changing only the modeled A-axis instantaneous corner velocity reduced that one-layer estimate to 23.5, 21.0 and 20.0 minutes at 5, 8 and 10 degrees/s respectively. These values are offline sensitivity tests. The live A settings were preserved, and the model excludes fixture and nozzle-body clearance.

## Multi-MCU probe timeout investigation (2026-12-23)

The 180-point scan faulted on point 70 at X215 Y35 A90 with `Error during homing probe: Communication timeout during homing`. The scanner disarmed after 69 accepted rows, which were saved in the printer's cyl-probe-data directory. Klipper stayed ready; XYZ remained homed, A remained registered at 90°, and heaters were off. The toolhead was left at approximately Z165.568 near the mandrel, so no recovery or retry motion was issued.

The Tap input is on a separate toolhead MCU from the Z stepper MCU, so this operation uses Klipper multi-MCU homing. Klipper documents a 25 ms MCU status watchdog, recommends consistently low latency, and raises this error when a communication delay exceeds the watchdog ([multi-MCU homing](https://github.com/Klipper3d/klipper/blob/master/docs/Multi_MCU_Homing.md)). At the fault, the EBBCan `tx_retries` counter rose from 111 to 114; the interface had no RX errors, and the log showed no MCU disconnect. The host CAN interface also showed cumulative error-warning and error-passive transitions, without a bus-off event. Its transmit queue was configured with 1,024 packets and has been changed live and persistently to 128, matching Klipper's recommendation to limit queueing latency ([CAN bus troubleshooting](https://github.com/Klipper3d/klipper/blob/master/docs/CANBUS_Troubleshooting.md)). The interface remains active and Klipper was not restarted. This change is a likely mitigation, not a confirmed root cause. Validate with one attended probe after operator recovery; do not resume the full scan until that succeeds. If the timeout recurs, capture a CAN log and inspect the CAN wiring, termination, connectors, and moving toolhead harness.

## Large-job slicer update (2026-12-23)

Commit `1d55a4a` was deployed to the Pi and only `cyl-probe-web.service` was restarted. The compact preview data path and bounded equivalent A-coordinate selection were exercised through the live preview API with both supplied files. `b_tool.cylpath.json` compiled to 153,312 moves and `a_tool.cylpath.json` to 152,757 moves, four layers each. Their reported A ranges were respectively −719.403 to +360.000° and −718.804 to 0.000°, within the working window and the declared A limits. The compressed previews were 4.27 MB and 4.26 MB and both passed gzip validation with the typed-array decoder present.

After both compiles, the slicer process reported 287,424 kB high-water RSS and remained active; no OOM event occurred. The available system memory was 385 MiB at that check. Klipper remained active and was not restarted. The jobs were only compiled and previewed; neither file was uploaded to Moonraker and no physical motion occurred. The local offline suite passed 64 tests when excluding the socket-binding web test; the Pi environment does not have `pytest`, so the live API check covers that web integration path instead. This validates compilation and preview handling at this scale, not collision clearance, A-axis endurance, or printable extrusion behavior.

## First-layer anchor, rotary travel, and Z-offset controls (2026-12-23)

The slicer now has separate non-extruding A travel speed and deposition rotary speed controls, a 10°/s default A junction speed, a first-layer theta overtravel control (15° by default), and a machine-Z offset that shifts the full path and clearance. Closed first-layer theta contours repeat their first 15° segment so the tail overlaps the start exactly. The configured retract is emitted before moving between first-layer theta lines even when stroke ordering is enabled. Later-layer loops remain at 360°.

The changes were deployed at commit `270b6ba` by fast-forwarding the Pi code checkout and restarting only `cyl-probe-web.service`. Both supplied jobs were compiled and downloaded through the live slicer API with optimized stroke ordering, 600°/s A travel, 10°/s A junction, 15° overtravel, and a temporary 0.25 mm Z offset. `a_tool.cylpath.json` produced 154,213 moves and 123 first-layer 375° contours; `b_tool.cylpath.json` produced 154,769 moves and 124 such contours. Every consecutive first-layer path had a retract in between. The emitted A-only travel feed was 600°/s, and the start Z included the requested +0.25 mm. Both files remained fully commented and were not uploaded to Moonraker or physically printed.

The preview service remained active after the two large compiles. Klipper PID `11595` remained unchanged, and no kernel OOM log entries appeared during the check. The offline suite excluding the socket-binding web integration test passed 67 tests; the toolpath and non-socket web tests passed 21 tests. These results verify compiler behavior and service handling only; first-layer adhesion, physical gap, toolhead clearance, acceleration and actual printable execution remain unqualified.

## Optimized axial stroke routing correction (2026-12-24)

Read-only inspection of a recent uploaded `a_tool` G-code showed the second layer had 220 axial stroke blocks. Only 93 of 219 block-to-block endpoint gaps were below 2 mm; 124 were over 100 mm and the largest was 190.71 mm. The nearest-endpoint ordering pass had selected a useful stroke direction, but a later A-coordinate bounding pass could override it using A-angle difference alone, ignoring the much larger XYZ travel.

The orientation pass now scores both legal directions using XYZ, A-only travel speed, and required Z travel before choosing an endpoint. The planner's first pass also uses the configured non-extruding A travel speed. The optimized two-stroke regression test now confirms that it keeps the nearby axial endpoint even when the opposite direction has a slightly better A phase.

Commit `9114b12` was deployed by fast-forwarding the Pi checkout and restarting only `cyl-probe-web.service`. A live compile of the supplied `a_tool.cylpath.json` with stroke ordering enabled produced 218 second-layer stroke blocks: 215 of 217 endpoint gaps were under 2 mm, 2 were over 100 mm, and the largest was 190.49 mm. The output was commented-only and was not uploaded to Moonraker or printed. The 68-test offline suite and three non-socket web tests passed; the socket-binding web test was excluded locally. Klipper PID `11595` remained unchanged. This validates the route calculation and preview compiler, not physical layer clearance or deposition quality.

## Surface-rate and flow-rate planner update (2026-12-24)

The compiler's fixed 2 mm / 3 degree deposition subdivision could emit many
short G1 segments even when a calibrated crown contour maps to a straight
machine A/E path. The reviewed Klipper `Move` implementation treats a move
with no XYZ displacement as an extra-axis/extrusion move, which bypasses the
ordinary kinematic junction calculation. The compiler now splits at the
collar and refines only when calibrated XYZ/A midpoint interpolation error
exceeds 0.02 mm / 0.02 degrees. Adjacent collinear artwork points are merged.
Each dry-run deposition record carries its integrated material surface length.

The offline native planner audit now reports target and planned per-move
surface speed and flow distributions, p05/p95, coefficient of variation,
below-90%-target count, and the slowest records. It also samples the exact
Klipper trapezoid acceleration/cruise/deceleration phases to report
time-weighted instantaneous rate as a fraction of the emitted target. A
synthetic pure-A regression models 120 three-degree stop/start moves versus
one full ring: the continuous move's rate coefficient of variation is less
than one quarter of the segmented case, with p05 improving by more than 50
percentage points. A per-job rotary acceleration control defaults to the
registered A limit, rejects larger values, and is restored by
`CYL_PRINT_END` after queued motion completes.

The slicer checks a scanner capability flag before exposing or emitting the
per-job acceleration override. If the web app is updated while the loaded
Klipper module is still old, the setting stays hidden and job output uses the
registered limit instead of sending an unsupported parameter.

Offline checks passed 78 tests with the socket-binding preview-server test
excluded by this workspace's sandbox. The synthetic example grid compiled to
271 deposition moves (406 total records); this is a geometry/compiler check,
not a timing result for either supplied large job. The local environment
could not fetch the exact Klipper checkout, so no live planner audit was run.

Commit `2e48f2e` was deployed to the Pi on 2026-12-24 and only
`cyl-probe-web.service` was restarted. Before deployment, the scanner file
and installed symlink hashes matched, and Klipper PID `11595` was running
that source; there was no earlier deployed-but-unloaded scanner change. The
new scanner source is now on disk at the symlink target, but Klipper PID
`11595` was deliberately left running during an active print. Its in-memory
status still reports `print_accel_override` as unavailable. The restarted
slicer reports that capability as false, hides the per-job A acceleration
field, and keeps generated jobs on the registered Klipper limit. The print
remained in `printing` state after the slicer restart. The new scanner code
will not be loaded until a later operator-controlled Klipper restart after
printing. Actual planned rates for the large jobs, pressure advance,
extrusion response, motion smoothness, first layer and physical clearance
remain unverified.

## Cuff order and axial stroke anchoring (2026-12-24)

For jobs with `anchor_ring_width_mm`, the generated circumference passes at
both ends now run before the other paths on each layer. Axial paths are clipped
to the cuff bands. The slicer's **Cuff anchoring distance** caps how far a
centerline may enter the cuff from its inner edge; the blank setting uses one
bead width, and the value cannot exceed the cuff width. Clipping preserves
existing endpoints when a source stroke does not reach the allowed overlap;
it does not extend artwork paths.

Synthetic regressions confirmed that both cuff bands precede body strokes on
each layer and that a two-layer, two-cuff path with a 1 mm anchoring distance
ends at the expected axial limits. The blank setting clips to one bead width.
The offline suite passed 80 tests; the socket-binding preview-server test was
excluded because the workspace sandbox blocks local listener binding.

Commit `a397c67` was deployed to the Pi on 2026-12-24 by fast-forwarding
`~/cyl-probe` and restarting only `cyl-probe-web.service`. The Pi checkout
reports the full commit SHA, the service is active on port 8086, and its
served page includes the new cuff distance control. The profile endpoint
responded with the accepted 180-point scan. No Klipper restart, printer
configuration edit, or G-code/motion command was sent as part of this
deployment. The centerline overlap setting and cuff ordering have not
been qualified for adhesion, clearance, or physical print quality.

## Cuff preview and theta-path correction (2026-12-24)

Review of the first cuff update found that its preview connected only the
emitted endpoints of long rotary moves, so a full ring appeared as a chord.
That update also clipped axial paths only and left source theta loops inside
the cuff bands. The preview now samples interpolated machine XYZA motion at
1 mm / 5° intervals before reconstructing the material path. All source paths
are clipped at cuff boundaries: axial paths retain the configured overlap,
while other paths stop half a bead width before the cuff edge and theta loops
fully within a cuff are removed.

Regressions now check that source theta loops inside each cuff disappear, a
theta path entering a cuff stops outside the bead-width boundary, and a full
rotary cuff move renders as a sampled contour. The preview sampling changes
only visualization; emitted full-ring G-code stays continuous. The offline
suite passed 88 tests; the socket-binding preview-server test was excluded by
the workspace sandbox. The embedded preview JavaScript passed `node --check`.

Commit `bef8135` was deployed to the Pi on 2026-12-24 by fast-forwarding
`~/cyl-probe` and restarting only `cyl-probe-web.service`. The Pi checkout
reports the deployed commit, the service is active on port 8086, and the page
serves the cuff-distance control. No Klipper restart or printer G-code/motion
command was sent for this correction.

The owner later confirmed Klipper was safe to restart. On 2026-12-24 the
checkout was verified at `5e7f375`, the scanner symlink resolved to the Pi
checkout and its hashes matched, and both Klipper and the preview service were
restarted. Moonraker then reported Klipper `ready` (PID 43791), with
`toolhead.homed_axes` empty. Scanner status is disarmed, 180 points, index 0,
fixture installed, cold probing enabled, fixture G28 allowed, A speed
600°/s, and A acceleration 1200°/s². Extruder and bed targets are 0°C; actual
temperatures were 21.48°C and 22.57°C. No homing or motion command was issued
after restart. A is unregistered and XYZ are unhomed, so the next start must
be operator controlled.

## Reference slicer defaults and planner rejection (2026-12-24)

The supplied `a_tool.cylpath.json` records four 0.2 mm layers, 0.44 mm bead
width, 5 mm cuff bands, 20 mm/s source speed, axial first-layer paths, and
alternating later layers. Its matching dry G-code emits an effective 80 mm/s
surface speed on all layers and approximately 0.98 flow. Its travel feeds are
80 mm/s XY, 30 mm/s Z, and 600°/s A-only; first-layer cuff rings extend 1° past
one turn. Clipped axial strokes enter the cuff bands by one bead width. The
source path order in the emitted file indicates stroke optimization was on.
The slicer page now starts with those recovered values while retaining file
metadata for layer count and geometry, the one-bead cuff overlap, the 10°/s A
junction default, and the registered acceleration limit.

The initial offline Klipper run reproduced 238 `Move exceeds maximum
extrusion` rejections. Near-pure rotary segments carried the correct E for
their material-surface distance, but stock Klipper divided it by the much
shorter XYZ chord. The print export now emits each annotated deposition move
as `CYL_G1 L=<surface_mm>` with a feed converted to surface units. The loaded
scanner extra applies that one-move metric to Klipper's native move ratios,
limits, and lookahead; normal `G1` behavior is unchanged. `CYL_G1` requires an
active `CYL_PRINT_BEGIN` and rejects a claimed distance beyond the configured
rotary-radius envelope.

On the development host, the entire supplied dry G-code (128,090 records,
124,824 deposition moves) was rerun through Klipper revision
`9ef7a5b018ce7e5c35ea1a5f25ffe332d9bf9247` using the supplied profile and a
local planner fixture with the reported 15 mm² cross-section limit, 0.4 mm
nozzle, 1.75 mm filament, and 600°/s A limit. The planner accepted every move;
worst modeled material cross-section was 0.0785 mm². The export conversion
also produced exactly 124,824 guarded `CYL_G1` moves. The full offline suite
passed 92 tests; the existing socket-binding web test was deselected because
the workspace blocks listener binding. No printer motion occurred. The code
has not been deployed to the printer, so runtime loading and physical print
behavior remain unverified.

## Slicer rotary envelope compatibility

The web slicer uses the active scanner radius for both compilation and the
native planner estimate. If the calibrated deposition distance exceeds the
running scanner's per-move envelope, for example on a ring at an effective
radius above the configured 60 mm, the compiler subdivides the material path
and recomputes each segment's distance, feed and extrusion. Rings already
within the envelope retain their existing segmentation. This also keeps the
same guard in effect when the printable output runs on Klipper.

## Cuff junctions and periodic seam

An offline replay of the owner's four-layer LineStudio file and the current
diagnostic fit reproduced low junction speeds within individual cuff rings.
The large cuff's fitted XYZ crown shifts by up to 0.147 mm in Y and Z over a
turn. The compiler therefore retains the calibrated subdivisions and the
rotary-distance guard. The scanner's deposition lookahead adds the signed
circumferential component to the XYZ tangent so small gantry corrections
can reverse without slowing the rotary path. Klipper still checks its native
axis and extrusion limits. At the sample's 80 mm/s target, the offline planner
accepted all 129,318 records with every internal junction across 112 cuff
rings near 80 mm/s. The 178 full-turn body strokes took 740 seconds, down
from 961 seconds with the loaded planner algorithm on the same output.
A-only travel remains capped by the manual stepper acceleration, separate
from the registered limit used by coordinated moves.

The slicer now defaults to zero first-layer overtravel and staggers cuff
starts. The source file had no coincident duplicate segments modulo 360°.
It did split several continuous artwork strokes at the wrap, producing
colocated endpoints and extra start/stop events. For example, the 1-based
paths 116 and 117 meet at S=34.729774 mm and theta 0°/360°. LineStudio can emit
such a stroke as a single polyline with unwrapped theta, shifting the
continuation by a whole turn. This retains the geometry through the seam.
Physical seam appearance and motion have not been validated.

In the active print inspected on 2026-12-25, the executable file already had
zero overtravel. Reconstructing its first-layer axial paths from XYZA yielded
the same stroke counts as the source at all 401 sampled stations within
±5° of the seam. The seam sector contained four to seven crossings per
station, averaging 5.42, within the range of the other angular sectors.
No interior first-layer stroke started within 0.05° of the wrap on this job.
The previously identified source fragments therefore do not establish the
cause of the visible buildup in this print.

The active file alternates axial body paths on layers 1 and 3 with theta body
paths on layers 2 and 4. All four layers start with circumferential cuffs.
Reconstructed paths of the same orientation match between layers to within
0.001 mm in the axial and circumferential coordinates. At the layer-3
boundary the file retains the previous A position, lifts, and commands a
175.982° A-only reposition before the first cuff. It contains no A reset or
re-registration at layer changes. Reported positions represent commanded
coordinates. The inspection could not establish physical A registration
during the print.

The owner requested raising the manual stepper's rotary acceleration from
30 to 1200°/s². The committed private config was deployed with its file hash
verified. The config commit also reconciled existing live probe settings and
rotary current into Git. Klipper remained on the same process and continued
the active print. The on-disk acceleration and staged surface junction
update become active after the owner's service restart. The new travel
acceleration has yet to be tested on the fixture.

## LineStudio spiral and layer temperatures

LineStudio commit `38ac6d5` exports the continuous theta spiral as a
single unwrapped path. The slicer carries its winding through compilation,
clips it at the cuff boundaries, and keeps the cuffs as separate rings.
Both bundled moiré outputs were regenerated at the supplied job's frustum
dimensions and compiled with the captured diagnostic fit. The clipped
spirals deposited for 92.894 and 93.178 turns without travel or retraction
inside either spiral. The offline Klipper planner accepted both files.
This does not qualify the long rotary winding or physical clearance.

Printable upload now accepts separate first-layer and later-layer targets
for the hotend and bed. The first targets are used for startup heating.
Layer 2 sets the subsequent targets without waiting at the cuff. The web
integration test checks the target transition and rejects out-of-range
later-layer temperatures.

## Spiral speed variation (2026-12-25)

The active job requested 80 mm/s on its first layer and 120 mm/s on later
layers, with 100°/s A speed, 300°/s² A acceleration and 5°/s A junction
speed. The running scanner reported 90°/s and lacked the surface-junction
capability. Moonraker reported unity feed and flow overrides.

An offline replay of the active executable with the printer's Klipper
source and the loaded XYZ-only corner behavior found a fifth-percentile
move speed of 11.5 mm/s across the two spirals, with some interior moves
below 8 mm/s. Using the surface junction code already in the checkout
increased the fifth percentile to 69.6 mm/s on the same commands. The
planner accepted both replays. The result predicts commanded motion.

The updated slicer clamps the job's A speed to the scanner-reported limit
and emits one material feed for each continuous multi-turn spiral. In a
separate replay of the bundled 92.894-turn spiral at the same print
settings and calibration, the new slicer emitted approximately 67.6 and
68.2 mm/s on the two spiral layers. With the older corner algorithm the
planned fifth percentiles were still 11.5 and 11.6 mm/s. With the
surface-aware algorithm they matched the emitted feeds to 0.1 mm/s.
The remaining repeated corner braking is in the loaded Klipper module.
104 tests passed, including the native regression and the web integration
test. Physical speed and print quality have not been measured.

## Spiral approach and exit travel

The previous executable included a 5,726° (15.9-turn) reposition around
a spiral. The slicer had centered long paths around the job's initial A
and required short paths to return to that area's compact coordinate
range. The slicer now selects a nearby equivalent A start using the
declared axis limits. Both the approach and exit use the running
unwrapped coordinate, with no A reset.

A before/after replay of the bundled spiral reduced the longest A travel
from 16,680° to 124°. Both 92.894-turn deposition paths were retained
and native lookahead accepted the recompiled moves. Regressions cover
forward and reverse fixtures, optimized and source path ordering, and
failure when the declared limits would force a multi-turn reposition.

## Fast scan replay (2026-12-25)

The 96-point subset was selected by comparing candidate plans on three
existing scans. Rows are indexed by position within each angle group,
so the earlier scan's different station seed is retained. For each angle
keep station indices 0, 1, 3, 6, 7 and 8. At 0, 1 and 6 keep the five
standard transverse samples (indices 0, 2, 3, 4, 6 on a seven-point grid).
Elsewhere keep both ends and the center. Fit the subset with the normal
gates and score every omitted sample against the frozen fit.

| Source | Omitted | RMS mm | Max mm | Radius shift mm | Taper shift ° |
| --- | ---: | ---: | ---: | ---: | ---: |
| Archived 252 | 156 | 0.0527 | 0.1099 | +0.0893 | +0.0429 |
| Archived 180 | 84 | 0.0554 | 0.1272 | +0.0598 | +0.0664 |
| Latest completed 180 (full RMS 0.0429 mm) | 84 | 0.0481 | 0.1198 | +0.0060 | +0.0118 |

All three subset fits passed the fit diagnostics. Both archives exceeded
the 0.05 mm held-out RMS goal. The rows were used to choose the subset,
so these results need independent checks, especially at intermediate angles.
No angular residual correction was inferred from the four cardinal angles.

The updated CYL_DRY_RUN was exercised offline against a status snapshot
and the scanner include during a print. The shorter plan retained the
extremes and miss endpoints and passed numerical bounds. With the latest
recorded contact heights, the configured Z velocity cap and full clearance
between every point, a feed-only replay took 449 s for 180 points, 255 s
for 96, and 237 s for 96 with the approach margin reduced from 5 to 2 mm.
Timing excludes initial staging, acceleration, communication, probing
overhead and pauses. The existing high trigger bound is just 0.038 mm
below clearance. Review the physical sweep and capped approach at the
collar before any scan. No motion or live G-code was used for this replay.

## Continuous deposition and release controls (2026-12-25)

Offline replay used the latest completed fit, a numeric snapshot of the
running printer limits, and Klipper `9ef7a5b018ce7e5c35ea1a5f25ffe332d9bf9247`.
No job was uploaded or started. The inputs used for comparisons below are
experiments, not qualified printer settings.

- A linear helix from S=145 to S=185 over 100 turns at 0.2 mm nozzle
  height exposed a midpoint sampling error. The old transform accepted
  one move. Sampling the interpolated XYZA path at 2° intervals or
  finer gave 0.0366 mm peak radial error against the same fitted model.
  The new default emitted 400 moves with a 0.0053 mm peak. This measures
  interpolation against the model only.
- With the two-layer moiré A file, 0.44 mm bead, 0.21 mm first height,
  0.20 mm later height, 0.94 and 0.98 flow, 0.03 mm extra gap and
  80/120 mm/s requested speeds, separate rings gave 263 deposition runs.
  Spiral cuffs gave 211. Each of four cuffs ran 12 turns without an
  internal retract. The main clipped artwork spiral ran 92.894 turns,
  with a planned fifth percentile of 80 mm/s and 10 interior moves below
  90% of target. Clipping also left six shorter artwork fragments on
  that layer. Native lookahead accepted both versions.
- A single-wall preview at 0.40 mm pitch and 20.44 mm length on the same
  frustum produced one 50-turn run. The native audit found no rejections,
  zero interior moves below 90% of target and 80.0 mm/s at both the fifth
  and 95th percentiles. A local Firefox check covered mode switching,
  preview metrics, native estimate and invalidation after editing.
  The full 190 mm design at this pitch would exceed the available
  one-direction travel from the indexed start. A wider 0.80 mm pitch
  produced 236.95 continuous turns but leaves openings at this bead width.

Actual tracking, contact, adhesion, release and clearance need physical
verification. No heater, homing, print, probing or motion command was sent.

## Deployment with Klipper left running (2026-12-25)

Public code through `44d3b24` was fast-forwarded on the Pi. The installed
scanner symlink and SHA-256 matched the development checkout. The private
config repo first absorbed live-only speed and driver settings. A separate
commit enabled the fast subset and 2 mm approach margin. The live file
was replaced only after its previous hash was rechecked. The installed
hash matches the pushed config. The latest 180-point scan used for replay
was absent from the existing CSV archives. It was saved under the private
data directory as `scan-180-db241e00.csv` and verified against all rows.

Only the idle web service was restarted. Its 180-point profile was retained.
A 50-turn test on the Pi returned one continuous deposition run and 205
fully commented records including travel. A separate Python process on
the Pi ran the staged scanner's dry report against the on-disk config and
reported numerical bounds PASS. Klipper PID 67586 remained unchanged,
printing, with the old 180-point plan in memory. The 96-point plan awaits
the owner's service restart while idle and attended clearance checks.

All 129 local tests passed with the exact Klipper checkout and loopback
integration enabled. CLI simulate, fit, fast plan, compile and preview
generation passed. Browser scripts passed Node syntax checks.

## Four-layer theta registration review (2026-12-25)

The matching source had 201 paths and 67,873 points. Recompiling with
the original compiler and settings reproduced all 135,006 lines of the
completed printable file. The reported final A agreed with the last
command. The file used absolute XYZA throughout, without a reset or
re-registration. The printer log showed no print stalls or increasing
retransmission count during the job.

- The job alternated theta and axial artwork. Comparing layers 1 and 3,
  then 2 and 4, gave the same station and angle order. After subtracting
  a constant 76 revolutions, every corresponding grid A agreed to the
  file's six decimals. Inverse projection onto the calibrated surface
  gave a worst angular difference below 0.000002°. The CLI
  [registration check](ROTARY_TOOLPATH.md#check-theta-registration)
  reproduces the geometry comparison on the private file.
- The largest artwork A step was 1.081° or less. The two large turns
  of 176.8° and 175.6° were lifted travel from the cuffs to the spirals
  on layers 1 and 3. There was no extra turn at a grid crossing. The cuff
  seam pattern intentionally moved about one bead width per layer.
  Each axial layer had 1,641 changes of A direction inside its artwork
  strokes, including small oscillations. Each theta layer had zero.
- An offline replay used Klipper revision `9ef7a5b0`, G-code coordinate
  handling, the rotary move hook, native move checks, lookahead, manual
  stepper trap queue, C step generation and compression. Peak modeled
  endpoint A error was below 0.0084° at unity overrides and 0.0104°
  with the logged overrides. All 66,294 corresponding grid endpoints
  matched within one modeled microstep after removing the 76 turns.
  This calculation assumed nominal MCU frequency, a zero initial step
  phase and 150 ms generation windows. The log supplied approximate SD
  positions for override changes. No actual step or encoder trace was
  available.
- Eight speed and extrusion override commands occurred during layer 2.
  They ended at 200% speed and 140% flow. With these changes, modeled
  peak requested flow reached about 22.7 mm³/s against an 18 mm³/s
  slicing cap. M220 and M221 change timing and E. The absolute A
  targets remained intact.

The endpoint optimizer compared the previous unwrapped point against
the original input angle when estimating whether a hop was needed. It
now scores the actual equivalent turn. Replaying this change in isolation
altered some ring directions and whole-turn offsets. Matched artwork
still aligned. This was a routing defect with no evidence of a phase reset.

In a second offline slice with a 3 mm link limit, fixed cuff seams,
independent 0.85 cuff and 0.98 grid flow and uniform speed, each axial
layer joined 200 strokes into one run using 199 arcs. The longest arc
was 1.927 mm or less. The 12 cuff rings stayed separate on each layer.
Native lookahead accepted all moves. These ratios are test inputs.
All 144 tests passed with the exact Klipper tree and loopback enabled.
Firefox checks covered settings paste, download, file import, invalid
values, preview invalidation, recompilation and the single-wall estimate.

For an attended comparison, hold both printer overrides at 100% and
compare matching layer types. Keep track of the relative alignment of
shaft, mandrel and shell with separate witness marks. A hypothetical
0.01% scale error over 76 turns amounts to 2.736°. A shift correlated
with direction changes instead warrants checking backlash and load.
The software replay cannot establish physical tracking, effective
gearing, grip, thermal movement or bead placement.

## Slicer deployment after the four-layer job (2026-12-25)

Before the web update, Moonraker already reported a different Klipper
process with the 96-point scanner loaded. The Pi checkout fast-forwarded
through `a201b91`. The changed modules and installed scanner symlink matched
the development hashes. Only the idle web service was restarted. Klipper
kept the same PID across that deployment. The LAN page exposed the new
controls. A two-layer preview on the Pi returned 301 moves, four links with
a 2.065 mm upper bound and the requested four flow ratios in the commented
download. The saved 180-point fit remained active.

At verification the printer was in standby, XYZ unhomed, both heater targets
zero, both overrides at 100% and the scanner disarmed at index zero. No
print upload, G-code command, heater change or motion was issued. The
operator still needs to verify clearance and establish homing and physical
rotary registration before use.

## Scan-independent rotary jobs (2026-12-26)

The new [reusable job](REUSABLE_JOBS.md) stores material artwork and
process settings. A companion loaded by the scanner runs the existing
compiler and native planner audit in a separate process before print
heating. Print startup uses the selected scan rows. A saved web preview
cannot supply missing calibration.

The same byte-identical two-layer moiré A file was replayed with the
current numeric planner snapshot and Klipper revision
`9ef7a5b018ce7e5c35ea1a5f25ffe332d9bf9247`. Both runs passed native
lookahead without rejections.

| Scan | Fit RMS mm | Axial shift mm | Deposition moves |
| --- | ---: | ---: | ---: |
| Current 96 | 0.0479 | 0.000 | 64,318 |
| Archived 180 | 0.0520 | 14.276 | 64,276 |

The fitted radii differed enough to trigger automatic placement on the
older scan. Lock the file's axial stations if a shift would be unacceptable.
A separate four-layer 180-point replay passed with 128,548 deposition
moves. These are simulated commands. The fit residuals are in-sample.

All 162 tests passed locally, including the exact Klipper virtual SD work
loop, G-code dispatch and coordinate handling, real worker process and
native planner with simulated hardware. Cases include failed probing,
interruption, corruption, partial scans, cancellation and wrong staging.
Firefox exercised the reusable download, preview and settings round trip.
Physical scan-to-print clearance, the return sweep to A0, first-layer
contact, throughput and print quality need attended validation.

## Large-end purge (2026-12-26)

166 tests passed, including both axial directions, separate and spiral
cuffs, single-turn coverage, surface speed and virtual SD startup order.
A two-layer 96-point replay passed the native audit with 64,318 deposition
moves. Its first XY traverse finished at clearance before heater waits,
and the purge began at 20 mm/s. Physical priming remains unverified.

## Mandrel collar correction (2026-12-26)

The dedicated purge now occupies the mandrel collar, independent of the
printed cuff. All 167 tests passed. Replaying the two-layer job with the
latest 96-point scan (0.0334 mm fit RMS) passed the native planner with
64,216 deposition moves. The initial clearance move ended 2 mm into the
constant-radius region before heater waits. The purge is followed by a
full lift. Physical adhesion, removal and clearance remain unverified.

## Fixed-geometry pose calibration (2026-12-29)

Replayed the latest 96-point scan from console history and matched its
previous free-geometry fit to the saved preview profile. Replayed that scan
and the archived 180- and 252-point scans with the configured 60.4 mm collar
radius and 5° taper held fixed. All three passed the fit gates with rank 9.

| Scan | Free-geometry RMS (mm) | Fixed-geometry RMS (mm) | Free-geometry holdout RMS (mm) | Fixed-geometry holdout RMS (mm) |
| --- | ---: | ---: | ---: | ---: |
| 96 | 0.0460 | 0.0465 | 0.0607 | 0.0601 |
| 180 | 0.0429 | 0.0430 | 0.0577 | 0.0573 |
| 252 | 0.0513 | 0.0515 | 0.0470 | 0.0470 |

Each holdout omits one interior taper station at a time. On the 96-point
scan the scaled pose fit condition number was 41 with fixed dimensions.
The earlier free-geometry fit had a condition number of 338. Station
holdouts reuse the same physical scans and leave independent pose accuracy
unverified.

## Theta spiral clipping and cuff starts (2026-12-29)

The slicer can discard clipped remnants or add short cuff extensions to
every retained theta spiral piece. Both spiral cuffs now wind from the
outer rim toward the artwork. An inward jog at each start meets the next
turn and stays within the cuff band.

All 179 tests passed, including the offline native planner and web tests.
First-layer previews of the saved moiré A and B files each produced four
deposition runs in **Keep only the main spiral** mode. The anchor mode
preserved one extra piece in A and two in B. The offline previews used
the archived diagnostic profile. Cuff adhesion and surface buildup
still need a physical print check.
