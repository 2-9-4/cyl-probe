# Continuation / agent handoff

Read README.md, docs/DESIGN.md and docs/COMMISSIONING.md before changing code. This is the source of truth for project intent.

User: building a removable horizontal rotary cone addon for a Voron with Tap and Klipper; user handles electrical integration. Nominal geometry: 230 mm overall, first 15 mm constant radius 60 mm, remaining 215 mm taper 5 degrees. Thin printed shells need to release axially. Measure actual radius, transition, taper and true rotary axis relative to XYZ; don't assume perfect alignment. Use multi-angle probes to separate geometric mandrel axis from rotation axis. Correct surface distance for feed and extrusion. Retain normal printer operation with addon removed.

Architecture: pure numerical package and tests off-printer; thin Klipper extras adapter; explicit commands and opt-in rotary mode; native synchronized additional-axis support; only patch host planner if tests prove necessary. Do not fork MCU or introduce a new kinematics implementation gratuitously. No automatic physical moves until bounded probing and clearance are validated. Do not disable extrusion checks globally or treat probe mesh as collision protection.

Current implementation: numerical joint model, CSV CLI, dry scan plan, synthetic tests, read-only capture adapter. No hardware run has been performed. Check actual upstream Klipper SHA and installed API before integrating. Never claim synthetic data proves physical accuracy. The capture extra is deliberately independent of SciPy.

Next action: clone locally, run pytest, inspect numerical outputs, then qualify Tap result and native A position semantics on machine at safe locations. Record logs, exact Klipper revision and nozzle geometry. Implement the hardware scan only after a bounded downward probe primitive has been verified.

Keep docs updated with decisions, assumptions, actual test results and remaining blockers. Prefer small commits, reproducible fixtures and explicit failure modes. Do not add machine-specific pins, absolute coordinates, or unreviewed motor settings.
