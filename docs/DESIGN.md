# Design and intent

## Requirements

- Use a known collar radius and taper angle as fixed inputs, and use samples from both regions to locate the transition.
- Recover true shaft centerline (yaw and pitch) in machine coordinates; distinguish from cone offset and tilt on shaft.
- Compensate periodic shape errors and support physical surface-space feed/extrusion. Preserve ordinary Voron operation.
- Horizontal mounting near +X is the first implementation assumption, not a universal requirement. User must establish the actual A direction, clearance, axis limits, index and Z homing method.

## Coordinate convention and fit

Millimeters and degrees at CSV/command boundaries; radians for trigonometry. A is signed right-hand rotation around the shaft pointing toward the narrow end (+X). Establish sign experimentally. A must have a reproducible physical zero for profile reuse. Never modulo the commanded motion coordinate; only wrap periodic lookup.

Use the large-end extreme of the sampled machine X range as a reference during optimization. Fit the shaft Y and Z intercepts and slopes dy/dx and dz/dx. Seed X initializes the transition search. After fitting, export the point on the shaft nearest the fitted transition as the shaft origin. Build an orthonormal basis u (shaft axis), n (machine +Z projected normal to u), b = n cross u. Undo each sample's A rotation around the shaft. In that frame fit the mandrel transition center (axial offset and b/n offsets) and mandrel axis tilt (b/n slopes).

The piecewise radius is R - k max(0,t), where t is distance along the mandrel axis from the transition and R and k are fixed by the collar radius and taper half-angle. The nominal base face is t=-15 mm. Bounded robust nonlinear least squares minimizes radial residuals over the nine pose parameters. The report includes rank and condition number for those nine parameters, RMS and maximum residual, and the fixed shape used by the model. Angle diversity, axial and transverse coverage, collar and taper samples, extent and residual gates all apply. Errors in the supplied shape can bias the fitted pose or cause the residual gates to reject the scan.

Tap only measures upper surface; sample both transverse sides, ideally up to about +/- 0.5 R if nozzle geometry and clearance allow. Nozzle tip edge contact, Tap force and deflection, gantry scale, thermal expansion, surface roughness and angle sign can bias results. Correct nozzle contact geometry or use a spherical tip if required. Fit at multiple A positions (0,90,180,270 initially); use held-out probe points and repeated samples for real validation. Initial fit assumes straight shaft, rigid cone and point contact. The synthetic fixture is not a substitute for ray/contact modeling and physical validation.

## Later surface transform

Virtual coordinates S (distance from nominal large face), A (unwrapped degrees), H (radial height above surface), E (filament length). For concentric geometry, nozzle follows shaft center + projected upward radial vector * (R(S)+H). For eccentric/tilted mandrel, rotate the complete model and solve the actual crown/contact point for each station/angle rather than merely adding a Z offset; distinguish axial station on the material from machine X. A periodic residual map should be evaluated in material coordinates and interpolated across 0/360. Do not double count geometric runout. A crown-only mesh cannot independently identify radius or lateral shifts. Save profiles with schema, geometry, A index, probe/nozzle, temperature and machine reference metadata; invalidate on reassembly/homing inconsistency. First version profile is diagnostic only.

Surface differential for ideal axisymmetric cone: dL^2 = dS^2 + dR^2 + R^2 dtheta^2. Extrusion = bead cross section * L / filament area. Use effective layer radius and split at taper transition; for combined moves subdivide based on metric and interpolation error. For non-axisymmetric models derive actual material-frame contact path; validate numerical integration.

## Klipper integration

Use upstream [manual_stepper](https://github.com/Klipper3d/klipper/blob/master/klippy/extras/manual_stepper.py) GCODE_AXIS=A (rotation_distance=360 with correct gearing). Verify revision and actual angle direction. Native toolhead synchronizes XYZAE. Use native [probe](https://github.com/Klipper3d/klipper/blob/master/klippy/extras/probe.py) for Tap and sampling; current upstream exposes last_probe_position in status. Avoid relying on deprecated last_z_result. Native PROBE may descend to configured Z minimum; a software preflight alone is not a safe lower bound. Establish a per-point bounded probing primitive and verify failure behavior before automatic scanning. Use safe Z clearance above entire swept envelope before XY/A motion, preserve interlocks, ensure machine Z homing is accessible, do not run standard bed macros through addon.

Stock [toolhead](https://github.com/Klipper3d/klipper/blob/master/klippy/toolhead.py) uses XYZ distance for kinematic moves; extra-axis-only moves have distinct semantics. [Extruder](https://github.com/Klipper3d/klipper/blob/master/klippy/kinematics/extruder.py) extrusion checks and pressure advance can depend on XY motion. Confirm installed revision and characterize pure A+E and near-pure A moves before printing. Feed-rate scaling alone does not fix lookahead, acceleration or extrusion safety. Do not globally raise or bypass safety limits. Potential narrow host planner patch: use true deposition distance/direction for timing and junctions, real axis ratios for limits and step generation, preserve ordinary behavior when rotary mode disabled. No firmware/MCU modifications planned.

## Acceptance gates

1. Synthetic recovery (concentric, skewed, eccentric, noise, missing angular/axial coverage, outliers).
2. Read-only native probe capture on installed Klipper; compare captured result against console.
3. Bounded single probe with verified no-trigger behavior, then automated scan with retract-before-rotate and explicit envelope.
4. Physical fit repeatability and held-out residuals; initial target <=0.05 mm RMS and <=0.15 mm max on held-out data, subject to actual nozzle and first-layer requirements.
5. Independent diameter measurement and dial-indicator runout check; repeat after rehome/reinstall.
6. Dry-run XYZ/A transformed paths, no extrusion, then slow test rings and helices; test mixed/pure rotary feed, acceleration and extrusion limits before enabling continuous rotary print.
