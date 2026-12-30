# Continuation / agent handoff

Read README.md, docs/DESIGN.md and docs/COMMISSIONING.md before changing code. This is the source of truth for project intent.

User: building a removable horizontal rotary cone addon for a Voron with Tap and Klipper; user handles electrical integration. Nominal geometry: 230 mm overall, first 15 mm constant radius 60 mm, remaining 215 mm taper 5 degrees. Thin printed shells need to release axially. Hold the configured collar radius and taper angle fixed and fit the transition and true rotary axis relative to XYZ. Use multi-angle probes to separate geometric mandrel axis from rotation axis. Correct surface distance for feed and extrusion. Retain normal printer operation with addon removed.

Architecture: pure numerical package and tests off-printer; thin Klipper extras adapter; explicit commands and opt-in rotary mode; native synchronized additional-axis support; only patch host planner if tests prove necessary. Do not fork MCU or introduce a new kinematics implementation gratuitously. No automatic physical moves until bounded probing and clearance are validated. Do not disable extrusion checks globally or treat probe mesh as collision protection.

Current implementation: numerical joint model, CSV CLI, dry scan plan, synthetic tests, read-only capture adapter, bounded native Tap scan adapter, in-memory `CYL_FIT`, and per-point conformal probe approach. Scanner supports `axial_direction=-1` and explicitly opted-in installed-fixture G28. Read docs/FIRST_TEST.md before hardware changes. Never claim synthetic data proves physical accuracy. The capture extra is deliberately independent of SciPy.

Commissioning state: the owner completed a 252-point scan after the earlier 224-point scan was rejected for insufficient collar coverage. The new scan passed the diagnostic gates. Axial holdouts from that scan gave 0.0564 mm RMS and 0.1347 mm maximum radial error. See docs/COMMISSIONING.md for the measured angular pattern, shorter-scan replay and proposed independent validation. Do not change `transition_x` just to move an outer scan station. Probeable end limits and the physical transition are separate geometry. No printing has been qualified.

The earlier 252- and 180-point references are archived at `~/cyl-probe-data/scan-252.csv` and `~/cyl-probe-data/scan-180.csv` on the printer. The latest 180-point reference for the fast scan replay is `~/cyl-probe-data/scan-180-db241e00.csv`. Intermediate sweeps still need operator review. The earlier 224-point longer-nozzle CSV is saved at `/home/pi/printer_data/gcodes/cyl_probe_scan_long_nozzle.csv`. The Pi preview service listens on all interfaces at port 8086 and accepts the printer's private IP or `voron.local` Host name. It has no login; keep it on the trusted LAN and do not forward the port. See docs/OPERATIONS.md for the deployment workflow.

Keep docs updated with decisions, assumptions, actual test results and remaining blockers. Prefer small commits, reproducible fixtures and explicit failure modes. Do not add machine-specific pins, absolute coordinates, or unreviewed motor settings.

Compatibility update: legacy Klipper commit 0532a41c752df66f149cf55d779072f420ee1b6a is supported for bounded probing and sequential calibration rotation (not synchronized printing). Point-only mode allows safe commissioning without a rotary stepper. See docs/LEGACY_AND_POINT_TEST.md. Never publish private machine config or credentials.

Runtime setup: user confirmed QGL cannot run after mounting and PLA mandrel requires cold probing. Installed config declares fixture installed, cold probing, reverse-X stations and explicit safe G28 allowance; scanner leaves QGL/mesh/print/native probe guards active. G28 ends at X175 Y175 Z10; separately verified moves Z175 then X235 Y25. Runtime values are volatile until manually copied into config.

## Staged scanner and live preview (2026-12-25)

The Pi has the scanner and slicer changes through code commit `44d3b24`.
The owner explicitly deferred the Klipper service restart. At deployment
a print was active and the running scanner still reported 180 points.
The committed private scanner config on disk enables the 96-point plan
with a 2 mm approach margin. It preserves live rotary and driver settings.
Check current status before any further work. The operator controls the
next restart, rehome and physical registration. Repeat the dry run and
review the capped collar approach, miss endpoints and entire sweep before
arming. No physical test of the fast plan has been performed.

The independently restarted web slicer offers spiral cuffs and a separate
single-wall mode that replaces artwork. The default keeps the imported
artwork. First layer flow and height inherit regular values until changed,
and the extra radial gap defaults to zero. All 129 offline tests passed
including the native planner and loopback web tests. See
`docs/COMMISSIONING.md` for replay results and limitations.

## Printer access, config Git and deployment

- Connect to the printer with the user's configured SSH alias: `ssh voron`. Never put credentials in a command URL, shell history, code, logs, or this file. Use an interactive prompt or an approved credential manager. The private Gitea repo is named `klipper_config`; get its host from the owner-provided context rather than hardcoding a private LAN address here.
- The live config directory is `/home/pi/klipper_config` and is not itself a Git checkout. The private config repo is authoritative. Before editing config, clone/pull that repo to a working checkout, inspect `git status` and the target file, reconcile live-only values into the repo, and review the diff. Preserve the owner's speed/geometry choices. Commit and push config changes there, then deploy the committed file to the live config path. Do not create timestamped backup copies. Never overwrite live changes that have not been reconciled into Git.
- The code repo is checked out at `/home/pi/cyl-probe` on the printer. The installed extra `/home/pi/klipper/klippy/extras/cyl_probe_scan.py` is a symlink to `~/cyl-probe/klipper_extras/cyl_probe_scan.py`. Commit/test/push code from the development checkout, then update the printer code checkout with `git -C ~/cyl-probe pull --ff-only`; verify the symlink target and file hashes. Do not copy an unrelated or uncommitted plugin file onto the printer.
- Python modules stay loaded across Klipper's G-code `RESTART` in this setup. After deploying changed plugin source or config, a real Klipper service restart is needed to load the new module: `sudo systemctl restart klipper`. This restarts host software, clears homing/A registration and volatile scan rows, and does not home or intentionally move axes. Do not issue `CYL_HOME`, G28, probing, or scan commands as part of deployment. Check `/printer/info` through Moonraker until state is `ready`, query `cyl_probe_scan` status for expected settings/point count, and confirm heaters remain off. Tell the owner that the printer is unhomed and needs an operator-controlled safe start.
- `CYL_DRY_RUN` and `CYL_FIT FILE=...` are report/read-only commands. Run dry-run after scan-plan changes and report the full coordinate extremes, approach Z range and lower trigger endpoint. Physical route/clearance validation remains the owner's responsibility. Follow docs/FIRST_TEST.md and do not assume an in-bounds plan is physically clear.
- Preserve the owner's current speed and geometry settings unless the owner asks for a change. They are machine-specific and belong in the private config repo, not this public code repo.
