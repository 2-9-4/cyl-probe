# Continuation / agent handoff

Read README.md, docs/DESIGN.md and docs/COMMISSIONING.md before changing code. This is the source of truth for project intent.

User: building a removable horizontal rotary cone addon for a Voron with Tap and Klipper; user handles electrical integration. Nominal geometry: 230 mm overall, first 15 mm constant radius 60 mm, remaining 215 mm taper 5 degrees. Thin printed shells need to release axially. Measure actual radius, transition, taper and true rotary axis relative to XYZ; don't assume perfect alignment. Use multi-angle probes to separate geometric mandrel axis from rotation axis. Correct surface distance for feed and extrusion. Retain normal printer operation with addon removed.

Architecture: pure numerical package and tests off-printer; thin Klipper extras adapter; explicit commands and opt-in rotary mode; native synchronized additional-axis support; only patch host planner if tests prove necessary. Do not fork MCU or introduce a new kinematics implementation gratuitously. No automatic physical moves until bounded probing and clearance are validated. Do not disable extrusion checks globally or treat probe mesh as collision protection.

Current implementation: numerical joint model, CSV CLI, dry scan plan, synthetic tests, read-only capture adapter, bounded native Tap scan adapter, in-memory `CYL_FIT`, and per-point conformal probe approach. Scanner supports `axial_direction=-1` and explicitly opted-in installed-fixture G28. Read docs/FIRST_TEST.md before hardware changes. Never claim synthetic data proves physical accuracy. The capture extra is deliberately independent of SciPy.

Commissioning state: the owner completed a 252-point scan after the earlier 224-point scan was rejected for insufficient collar coverage. The new scan passed the diagnostic gates. Axial holdouts from that scan gave 0.0564 mm RMS and 0.1347 mm maximum radial error. See docs/COMMISSIONING.md for the measured angular pattern, shorter-scan replay and proposed independent validation. Do not change `transition_x` just to move an outer scan station. Probeable end limits and the physical transition are separate geometry. No printing has been qualified.

The original 252-point scan and the latest 180-point scan are archived at `~/cyl-probe-data/scan-252.csv` and `~/cyl-probe-data/scan-180.csv` on the printer. The deployed scanner is disarmed and unhomed, with A unregistered, and the active 180-point plan passed its numerical dry run. Intermediate sweeps still need operator review. The earlier 224-point longer-nozzle CSV is saved at `/home/pi/printer_data/gcodes/cyl_probe_scan_long_nozzle.csv`. The Pi preview service listens on all interfaces at port 8086 and accepts the printer's private IP or `voron.local` Host name. It has no login; keep it on the trusted LAN and do not forward the port. See docs/OPERATIONS.md for the deployment workflow.

Keep docs updated with decisions, assumptions, actual test results and remaining blockers. Prefer small commits, reproducible fixtures and explicit failure modes. Do not add machine-specific pins, absolute coordinates, or unreviewed motor settings.

Compatibility update: legacy Klipper commit 0532a41c752df66f149cf55d779072f420ee1b6a is supported for bounded probing and sequential calibration rotation (not synchronized printing). Point-only mode allows safe commissioning without a rotary stepper. See docs/LEGACY_AND_POINT_TEST.md. Never publish private machine config or credentials.

Runtime setup: user confirmed QGL cannot run after mounting and PLA mandrel requires cold probing. Installed config declares fixture installed, cold probing, reverse-X stations and explicit safe G28 allowance; scanner leaves QGL/mesh/print/native probe guards active. G28 ends at X175 Y175 Z10; separately verified moves Z175 then X235 Y25. Runtime values are volatile until manually copied into config.

The owner approved a Klipper restart on 2026-12-24 after the cuff preview
correction. The latest public code commit `5e7f375` is deployed on the Pi,
including the GitHub first-layer/alternating-orientation update. The preview
service is active on port 8086. Cuff rings run before other paths on each
layer; axial paths use the configured cuff overlap, theta loops inside cuffs
are removed, other paths stop half a bead width before the cuff, and the
preview samples rotary moves so full rings render as contours. See
`docs/COMMISSIONING.md` for the deployment and verification record.

After the owner-approved restart, Moonraker reports Klipper `ready` with
process ID 43791 and `homed_axes` empty. Scanner status is disarmed with 180
points and index 0; the fixture remains installed, cold probing is enabled,
fixture G28 is allowed, and the scanner reports A speed 600°/s and acceleration
1200°/s². Extruder and bed targets are 0°C. No homing or physical motion was
issued after restart. A is unregistered and XYZ are unhomed; the owner must
perform the next safe start. No printing has been qualified. The offline suite
passed 88 tests, with the socket-binding preview test excluded because the
workspace sandbox blocks local listener binding. The exact Klipper checkout
could not be fetched locally, so the updated native planner rate evaluator has
not yet been run on the large jobs.

## Printer access, config Git and deployment

- Connect to the printer with the user's configured SSH alias: `ssh voron`. Never put credentials in a command URL, shell history, code, logs, or this file. Use an interactive prompt or an approved credential manager. The private Gitea repo is named `klipper_config`; get its host from the owner-provided context rather than hardcoding a private LAN address here.
- The live config directory is `/home/pi/klipper_config` and is not itself a Git checkout. The private config repo is authoritative. Before editing config, clone/pull that repo to a working checkout, inspect `git status` and the target file, reconcile live-only values into the repo, and review the diff. Preserve the owner's speed/geometry choices. Commit and push config changes there, then deploy the committed file to the live config path. Do not create timestamped backup copies. Never overwrite live changes that have not been reconciled into Git.
- The code repo is checked out at `/home/pi/cyl-probe` on the printer. The installed extra `/home/pi/klipper/klippy/extras/cyl_probe_scan.py` is a symlink to `~/cyl-probe/klipper_extras/cyl_probe_scan.py`. Commit/test/push code from the development checkout, then update the printer code checkout with `git -C ~/cyl-probe pull --ff-only`; verify the symlink target and file hashes. Do not copy an unrelated or uncommitted plugin file onto the printer.
- Python modules stay loaded across Klipper's G-code `RESTART` in this setup. After deploying changed plugin source or config, a real Klipper service restart is needed to load the new module: `sudo systemctl restart klipper`. This restarts host software, clears homing/A registration and volatile scan rows, and does not home or intentionally move axes. Do not issue `CYL_HOME`, G28, probing, or scan commands as part of deployment. Check `/printer/info` through Moonraker until state is `ready`, query `cyl_probe_scan` status for expected settings/point count, and confirm heaters remain off. Tell the owner that the printer is unhomed and needs an operator-controlled safe start.
- `CYL_DRY_RUN` and `CYL_FIT FILE=...` are report/read-only commands. Run dry-run after scan-plan changes and report the full coordinate extremes, approach Z range and lower trigger endpoint. Physical route/clearance validation remains the owner's responsibility. Follow docs/FIRST_TEST.md and do not assume an in-bounds plan is physically clear.
- Preserve the owner's current speed and geometry settings unless the owner asks for a change. They are machine-specific and belong in the private config repo, not this public code repo.
