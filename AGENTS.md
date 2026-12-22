# Continuation / agent handoff

Read README.md, docs/DESIGN.md and docs/COMMISSIONING.md before changing code. This is the source of truth for project intent.

User: building a removable horizontal rotary cone addon for a Voron with Tap and Klipper; user handles electrical integration. Nominal geometry: 230 mm overall, first 15 mm constant radius 60 mm, remaining 215 mm taper 5 degrees. Thin printed shells need to release axially. Measure actual radius, transition, taper and true rotary axis relative to XYZ; don't assume perfect alignment. Use multi-angle probes to separate geometric mandrel axis from rotation axis. Correct surface distance for feed and extrusion. Retain normal printer operation with addon removed.

Architecture: pure numerical package and tests off-printer; thin Klipper extras adapter; explicit commands and opt-in rotary mode; native synchronized additional-axis support; only patch host planner if tests prove necessary. Do not fork MCU or introduce a new kinematics implementation gratuitously. No automatic physical moves until bounded probing and clearance are validated. Do not disable extrusion checks globally or treat probe mesh as collision protection.

Current implementation: numerical joint model, CSV CLI, dry scan plan, synthetic tests, read-only capture adapter and experimental bounded native Tap scan adapter. Installed printer API has been reviewed; the staged installed-fixture G28 → Z175 → X235/Y25 route was physically checked. No probe or rotary scan has been performed. Scanner supports `axial_direction=-1` and explicitly opted-in installed-fixture G28; geometry/bounds remain unset, so CYL_CHECK/ARM cannot proceed. Read docs/FIRST_TEST.md before proceeding. Never claim synthetic data proves physical accuracy. The capture extra is deliberately independent of SciPy.

Next action: measure/establish shaft centerline, collar transition seed, full swept envelope, probe trigger floor/window and physical rotary index. Keep A unregistered and do not probe or scan until these are reviewed and CYL_CHECK passes. Then perform bounded successful point and safe no-trigger qualification, followed by operator-supervised single-step scan points. Do not skip physical gates or enable printing yet.

Keep docs updated with decisions, assumptions, actual test results and remaining blockers. Prefer small commits, reproducible fixtures and explicit failure modes. Do not add machine-specific pins, absolute coordinates, or unreviewed motor settings.

Compatibility update: legacy Klipper commit 0532a41c752df66f149cf55d779072f420ee1b6a is supported for bounded probing and sequential calibration rotation (not synchronized printing). Point-only mode allows safe commissioning without a rotary stepper. See docs/LEGACY_AND_POINT_TEST.md. Never publish private machine config or credentials.

Runtime setup: user confirmed QGL cannot run after mounting and PLA mandrel requires cold probing. Installed config declares fixture installed, cold probing, reverse-X stations and explicit safe G28 allowance; scanner leaves QGL/mesh/print/native probe guards active. G28 ends at X175 Y175 Z10; separately verified moves Z175 then X235 Y25. Runtime values are volatile until manually copied into config; persistent machine config is not stored in this repository.
