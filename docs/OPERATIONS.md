# Development, printer access, and deployment

[Reusable rotary jobs](REUSABLE_JOBS.md) can be prepared before scanning.
The Klipper companion fits the selected scan and checks the complete
machine path at each start. Fixed XYZA exports remain available.

This is the handoff for routine work on the cyl-probe code, the Pi preview
service, and the Klipper scanner extra. The preview service and Klipper are
separate processes. A web-only update must not restart Klipper.

## Components and ownership

| Component | Location | Purpose |
| --- | --- | --- |
| Development checkout | `/home/alex/test/cyl-probe` | Edit, review, commit, and push the public `2-9-4/cyl-probe` repository. |
| Pi code checkout | `~/cyl-probe` on SSH host `voron` | Deployed Python package, web service unit, and Klipper extra source. Update with fast-forward pulls only. |
| Klipper extra | `~/klipper/klippy/extras/cyl_probe_scan.py` on the Pi | Symlink to `~/cyl-probe/klipper_extras/cyl_probe_scan.py`. It is loaded by the Klipper process. |
| Preview service | user systemd unit `cyl-probe-web.service` | Serves the slicer on port 8086, polls scan status, compiles previews, and uploads files through Moonraker. |
| Active fit | `~/cyl-probe-data/active-profile.json` on the Pi | Most recently accepted fit used by preview compilation. A rejected scan leaves the last accepted fit in place. |
| Preview limits | `~/cyl-probe-data/web-limits.json` on the Pi | Private machine-specific bounds and defaults. Keep this out of the public repo. |
| Printer config | private `klipper_config` repository | Authoritative printer.cfg/includes, machine geometry, scanner settings, and motor values. |

Do not put private printer configuration, credentials, pins, or machine-only
coordinates into the public code repository. The owner handles electrical
integration and physical clearance decisions.

## Open the slicer

The Pi preview service listens on all interfaces at port 8086. Open either:

```text
http://voron.local:8086/
http://<current-private-printer-IP>:8086/
```

The current service accepts the printer hostname and private IP Host values.
If mDNS does not resolve `voron.local`, find the Pi's current private address
with `ssh voron 'hostname -I'` and use that address. The direct service does
not require an SSH tunnel.

The service has no login. Keep access on the trusted home LAN and do not
forward port 8086 from the router. The HTTP Host check rejects public IPs and
unrecognized hostnames, but it is not user authentication or a firewall.

## Scan fit and preview workflow

The web service polls Moonraker's `cyl_probe_scan.completed_scan` status every
three seconds. When a completed scan is accepted by the numerical fit gates,
the service writes `active-profile.json`. Pending or rejected fits do not
replace the last accepted profile.

To confirm which fit a job uses:

1. Complete the scan or load the saved CSV with `CYL_SCAN_LOAD FILE=...`.
2. Wait a few seconds for the service poll, then reload the web page.
3. Build a new preview. The page reports the scan source, sample count, RMS,
   and fitted transition. Compilation refreshes the scan/profile before it
   generates the job.
4. Rebuild after any scan/profile change. A compiled job carries the profile
   fingerprint; estimate and printable upload refuse a changed profile.

The compiler output used by the interactive preview is fully commented
`DRY` G-code. **Upload dry-run G-code** stores it under Moonraker's
`cyl-probe-dry-runs/` directory and does not start a print. **Upload fixed G-code** validates the file with the offline Klipper planner and stores an
executable file under `cyl-probe-prints/`; it still does not start the print.
The operator stages the displayed pose, runs `CYL_PRINT_ARM CONFIRM=1`, then
starts the uploaded file from the printer UI. Do not treat a successful fit,
preview, or planner audit as physical collision or first-layer qualification.

Every newly compiled G-code starts with a machine-readable
`cyl-probe-slice-parameters-v1` JSON comment. It records the fitted profile
parameters and fingerprint, effective cylinder and layer settings, slicer
overrides, and the motion limits used for that compile. The printable upload
keeps the profile and parameter comments at the top, so the job settings can
be recovered from the file after a successful print. Moves that collapse to
the same six-decimal XYZA endpoint are omitted with their correspondingly tiny
extrusion; the preview parser also drops such redundant moves in older files.

Current slicer behavior includes:

- The page starts with 80 mm/s surface
  and first-layer speeds, 80 mm/s XY, 30 mm/s Z, 600 degrees/second A and A
  travel, 0.98 flow, zero first-layer anchor overtravel, and optimized
  stroke order. Layer count, layer height, bead width and cuff width default to file values.
  See [continuous paths and release tests](ROTARY_TOOLPATH.md#continuous-paths-and-release-tests)
  for the single-wall override, spiral cuffs, gap and flow controls. Cuff anchoring defaults to one bead width.
- A junction speed stays blank for the 10 degrees/second default. Rotary
  acceleration remains bounded by the currently registered Klipper limit.
- Z offset translates every generated machine Z coordinate, including the
  staging clearance. A positive offset raises the planned path.
- Complete theta paths cover 360 degrees by default. The first-layer
  overtravel field can add deliberate overlap. Cuff starts are staggered
  between neighboring passes and layers where the declared A window allows
  it. The configured retract is used between first-layer theta lines.
- A-only travel is subject to the manual stepper's `accel` as well as the
  registered A acceleration limit. A job's A acceleration setting can lower
  the registered limit. The planner estimate reads the active scanner's
  surface-junction capability, so it keeps using the running algorithm if
  the scanner source on disk is newer.
- Travels under 8 mm modeled surface distance skip the Z clearance hop by
  default. Inspect this route in the preview; short low travels can catch
  deposited material. Enter 0 to lift between every stroke.
- `layer_pattern` metadata supports `alternate_theta_axial` and
  `alternate_theta_full`. Positive `anchor_ring_width_mm` adds ring bands at
  both ends on every layer; those cuff passes print before the other paths on
  each layer. Axial strokes are clipped at the cuff bands. The **Cuff
  anchoring distance** setting caps how far strokes can enter the bands from
  their inner edges, and defaults to one bead width when cuffs are present.
  Other paths, including theta loops, stop half a bead width before the inner
  cuff edges; loops fully inside a cuff are removed. The preview samples
  rotary moves so uninterrupted rings render as contours instead of endpoint
  chords.
  The companion LineStudio PR was still open at this handoff, so its exporter
  must emit those fields before its controls appear in new `.cylpath.json`
  files. The web checkbox remains available for the theta/axial pattern.

### Large preview jobs

There is no compiled move-count cap. Input still has an 8 MiB file limit and
500,000 input-point limit. Preview geometry is packed into compact binary
arrays and decoded by the browser as typed arrays, which cuts the server's
large per-move Python and JSON allocations. Compilation still retains the
source job and emitted G-code in memory, so unusually large inputs can take
substantial time and memory. A browser fetch/network error during compilation
can mean the server was OOM-killed.

Check service and kernel logs read-only:

```sh
ssh voron 'systemctl --user status cyl-probe-web.service --no-pager'
ssh voron 'journalctl --user -u cyl-probe-web.service -n 100 --no-pager'
ssh voron 'journalctl -k -n 100 --no-pager | grep -Ei "oom|out of memory|killed process"'
```

If this recurs, confirm the service has recovered before retrying. Avoid
repeated submissions while a compile is still running. The compiler shifts
whole paths by full turns and can reverse strokes within the declared A
limits. After a long spiral, the following path starts near the accumulated
A coordinate to avoid physical unwinding.

## Deploy a web-only code change

1. Read `README.md`, `docs/DESIGN.md`, and `docs/COMMISSIONING.md`. Check the
   development worktree with `git status --short --branch`; preserve any
   existing owner edits. Review the diff and update docs for behavior changes.
2. For a GitHub PR, inspect the PR metadata, every changed file, review
   comments/threads, and reported CI checks. If no CI status is reported,
   record that fact rather than describing checks as passing. Merge the
   reviewed PR to `main` before deployment; deploy the merged commit, not the
   PR branch.
3. Commit and push the reviewed change to the code repository's `main` branch.
   Do not copy uncommitted files directly to the Pi.
4. Fast-forward the Pi checkout:

   ```sh
   ssh voron 'git -C ~/cyl-probe pull --ff-only'
   ```

5. If the systemd unit changed, reload the user manager, then restart only the
   preview service. If only Python/docs changed, the reload is unnecessary.

   ```sh
   ssh voron 'systemctl --user daemon-reload'
   ssh voron 'systemctl --user restart cyl-probe-web.service'
   ```

6. Confirm the service and listener, and request the profile endpoint:

   ```sh
   ssh voron 'systemctl --user is-active cyl-probe-web.service'
   ssh voron 'ss -ltn "sport = :8086"'
   ssh voron 'curl -fsS http://127.0.0.1:8086/api/profile'
   ```

   For LAN Host validation, request `http://voron.local:8086/` from the
   workstation. Confirm the Pi checkout SHA equals the deployed code SHA.

A web-service restart discards in-memory previews but does not restart Klipper,
home axes, register A, or issue motion. Do not restart the service in the
middle of a compile/upload operation.

## Deploy a Klipper extra or printer-config change

This path has a larger operational effect and is separate from web-only
deployment.

1. For code changes, update and review the public code repo, then fast-forward
   `~/cyl-probe` on the Pi. Verify the installed extra remains a symlink to
   the deployed checkout and compare file hashes:

   ```sh
   ssh voron 'readlink -f ~/klipper/klippy/extras/cyl_probe_scan.py'
   ssh voron 'sha256sum ~/cyl-probe/klipper_extras/cyl_probe_scan.py ~/klipper/klippy/extras/cyl_probe_scan.py'
   ```

2. For printer config changes, first clone or pull the private `klipper_config`
   repository to a working checkout. Inspect `git status`, reconcile live-only
   edits, review the exact diff, commit and push, and deploy only that committed
   file. Never replace the live config with an unreviewed checkout.
3. A changed Klipper extra or config needs a real Klipper service restart to
   load. This clears homing, rotary A registration, scanner arming, and volatile
   scan rows. It does not intentionally home or move the printer.
4. Do not issue `G28`, `CYL_HOME`, probe, scan, or rotary moves during deployment.
   Poll Moonraker `/printer/info` until Klipper is ready, then check scanner
   status and heater targets. Tell the operator the machine is unhomed and
   requires an operator-controlled safe start.

```sh
ssh voron 'sudo systemctl restart klipper'
```

Never restart Klipper just to deploy the slicer web application.

## Machine configuration and scan safety

The private config repo is authoritative for printer geometry, pins, fixture
declaration, probe bounds, scanner speed/acceleration, and homing overrides.
Preserve owner-selected values unless specifically asked to change them.
Runtime `CYL_CONFIG` values are volatile until copied into the reviewed
private config checkout. Use `docs/FIRST_TEST.md` and
`docs/RUNTIME_SETUP.md` before any hardware command. `CYL_DRY_RUN` and
`CYL_FIT` are report-only; scan and print workflows can move axes and require
operator review and physical clearance validation.

