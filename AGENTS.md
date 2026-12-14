# Continuation / agent handoff

Read README.md, docs/DESIGN.md and docs/COMMISSIONING.md before changing code. This is the source of truth for project intent.

User: building a removable horizontal rotary cone addon for a Voron with Tap and Klipper; user handles electrical integration. Nominal geometry: 230 mm overall, first 15 mm constant radius 60 mm, remaining 215 mm taper 5 degrees. Thin printed shells need to release axially. Measure actual radius, transition, taper and true rotary axis relative to XYZ; don't assume perfect alignment. Use multi-angle probes to separate geometric mandrel axis from rotation axis. Correct surface distance for feed and extrusion. Retain normal printer operation with addon removed.

Architecture: pure numerical package and tests off-printer; thin Klipper extras adapter; explicit commands and opt-in rotary mode; native synchronized additional-axis support; only patch host planner if tests prove necessary. Do not fork MCU or introduce a new kinematics implementation gratuitously. No automatic physical moves until bounded probing and clearance are validated. Do not disable extrusion checks globally or treat probe mesh as collision protection.

Current implementation: numerical joint model, CSV CLI, dry scan plan, synthetic tests, read-only capture adapter and experimental bounded native Tap scan adapter. Read docs/FIRST_TEST.md before proceeding. No hardware run has been performed. Check actual upstream Klipper SHA and installed API before integrating. Never claim synthetic data proves physical accuracy. The capture extra is deliberately independent of SciPy.

Next action: request installed Klipper revision, probe.py blob hash, relevant printer configs and measured envelope. Review compatibility and config before installing the scanner. Qualify native A/Tap, successful bounded point probe and safe no-trigger behavior, then single-step the scan. Do not skip physical gates or enable printing yet.

Keep docs updated with decisions, assumptions, actual test results and remaining blockers. Prefer small commits, reproducible fixtures and explicit failure modes. Do not add machine-specific pins, absolute coordinates, or unreviewed motor settings.

Compatibility update: legacy Klipper commit 0532a41c752df66f149cf55d779072f420ee1b6a is supported for bounded probing and sequential calibration rotation (not synchronized printing). Point-only mode allows safe commissioning without a rotary stepper. See docs/LEGACY_AND_POINT_TEST.md. Never publish private machine config or credentials.

Runtime setup: user confirmed QGL cannot run after mounting, PLA mandrel requires cold probing, and shaft coordinates will be measured after installation. See docs/RUNTIME_SETUP.md. Do not invent machine dimensions or assume the existing center Z home is safe. Current implementation locks conventional G28/QGL/bed mesh and native unrestricted probes when fixture_installed is declared; separate safe installed-fixture homing remains to be designed. Runtime values are volatile until manually copied into the config.
