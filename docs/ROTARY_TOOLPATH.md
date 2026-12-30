# Offline rotary grid toolpaths — diagnostic only

[Reusable rotary jobs](REUSABLE_JOBS.md) can be prepared before scanning.
The Klipper companion fits the selected scan and checks the complete
machine path at each start. Fixed XYZA exports remain available.

This compiler supports repeated radial layers of stroke grids, not
arbitrary 3D slicing. The LineStudio Rotary Toolpath Output node exports
the machine-independent cylpath-v1 contract. Each shell is a separate job.
Layer settings select the first layer and the remaining layers independently.
Optional anchor-ring
bands add overlapping circumferential strokes at both axial ends on every
layer.

A connected theta spiral is treated as a theta path for layer selection.
In LineStudio, set **Surface Grid → Theta path** to **Spiral** and enable
**Join connected paths** on **Rotary Toolpath Output**, then upload the
exported `.cylpath.json`. Its angles remain unwrapped through compilation.
The entire spiral must
fit the declared A-axis range after a whole-turn offset; the compiler
rejects it when the range is insufficient. Anchor bands default to separate
full rings. The optional spiral setting winds each band in one pass. Check the preview and machine limits before using a long spiral.
No arbitrary filled solids, variable extrusion width, intersection
compensation or arbitrary curved toolpaths are generated.

## Continuous paths and release tests

Choose a mode before building the preview.

| Goal | Web controls | Result |
| --- | --- | --- |
| Preserve the design | Leave the helical wall unchecked | The file's path selection and radial layers apply. Cuffs still precede the body. |
| Print axial strokes back and forth | Enable **Connect axial lines with theta arcs** | Consecutive lines with matching end stations can share a short extruded turn. |
| Reduce cuff starts | Enable **Spiral cuffs** and use zero overtravel | Each band becomes a continuous helix. Travel between bands and disconnected artwork remains. |
| Try a sleeve or short release sample | Check **Replace artwork and cuffs with one helical wall** and enter axial pitch | The file supplies the frustum dimensions. One continuous radial layer replaces all artwork and cuff paths. |

**Grid path order** controls the order of axial and theta artwork on each
layer. Choose **Axial lines first** or **Theta paths first** to finish
one group before starting the other. Imported spirals and rings count as
theta artwork. **Automatic** lets stroke optimization interleave both
types, or follows file order with optimization off. Cuffs precede the
body, and stroke optimization can still run within each group.

**Cuff width** overrides both end bands. Spiral cuffs require at least two
bead widths. Their nominal pitch is the rounded bead area divided by bead
height. The slicer rounds the turn count up to span the band with whole
turns. Both cuffs start half a bead width from their outer rim and wind
toward the artwork. Each start has a short diagonal jog that meets the
second turn. Expect a helical edge varying by up to one pitch.

**Theta spiral remnants** handles the pieces left after clipping each
imported theta spiral at the cuffs. **Keep only the main spiral** is the
default and keeps the piece with the greatest surface length. **Keep all
pieces and anchor into cuffs** adds a short diagonal extension to each
cuff-side endpoint, including those on the main spiral. The extensions
use **Cuff anchoring distance** plus half a bead width of penetration,
capped at the outer cuff centerline. A distance of zero keeps the clipped
pieces without extensions. The preview shows the added overlap, which
can build up material where the extensions meet the cuff.

**Connect axial lines with theta arcs** defaults off. Start with **Max link
length** at 3 mm and inspect the added material in the preview. The limit
is an arc length at the local nozzle radius, up to 20 mm. After clipping,
the next axial stroke can reverse to meet the previous stroke at the same
axial station and run back the other way. Each link extrudes at grid flow
without a retract, hop or prime. The two ends can have different permissible
angular gaps on a taper. With cuff overlap the turn can deposit inside the
band. Watch for extra buildup there. Long gaps, different end stations,
intervening theta strokes, cuff paths and layer boundaries break the chain.
Optimizing stroke order often brings neighboring lines together. Check
**Axial links / longest** and **Deposition runs** after slicing.

By default, adjacent ring seams are staggered and each new layer shifts
the cuff seam pattern by about one bead width. **Repeat cuff seam angles
across layers** removes the layer shift for rings and spiral cuffs. Choose
zero first-layer overtravel for a direct comparison. The same seam can
collect extra material. This switch leaves the artwork angles unchanged.

For a **single helical wall**, pitch is axial advance in mm per revolution.
Enter **Length from narrow end** to limit the wall to the last part of
the placed design. Blank uses its full length. For example, a 20.44 mm
length with a 0.44 mm bead and 0.40 mm pitch gives 50 turns after the two
half-bead edge allowances. This is a geometry example for preview. Check
actual overlap along the taper. Pitch above bead width leaves openings.
The entire unwrapped path must fit from the indexed start within the
declared A limits. If it does not fit, reduce the length or revise the
pitch. No resets or mid-wall repositioning are generated. Check that the
preview reports one deposition run. Staging and the final retract and
lift remain separate moves.

**Grid flow ratio** scales artwork, links and single walls. **Cuff flow
ratio** independently sets ring and spiral cuff flow. Blank cuff settings
follow the grid on each layer. A filled cuff ratio applies to all layers
unless **First layer cuff flow ratio** overrides it. **First layer grid
flow ratio** overrides the grid on layer one. These are absolute ratios,
so a cuff value of 0.90 with a grid value of 0.98 gives 90% and 98% of
nominal bead volume respectively. Each ratio enters the volumetric limit
calculation. Retract and prime remain unchanged.

**First layer height** changes deposited volume and sets the baseline for
later layers. **Extra radial
gap** defaults to zero. A positive gap shifts every layer outward along
the fitted radius, keeping the programmed bead thickness and later layer
spacing. Surface lengths and E use the resulting bead center radius.
The gap counts toward the swept envelope and leaves staging Z unchanged.
Machine Z offset is additive and also moves staging Z. The displayed
radial height excludes that separate Z offset.

Start with a short sample and a measured gap. Record the profile, material
and settings. Compare grip during deposition, release after cooling and
visible thin or raised sectors. Change one variable between samples.
Too much gap or too little flow can detach the shell during printing.
If grip varies with angle, check registration and intermediate-angle
residuals before adjusting the entire layer. A tighter **Crown tolerance**
reduces interpolation error and can add moves. It cannot correct an
inaccurate fit or measured runout absent from the model.

**Hold one surface speed per stroke** defaults on in the web UI. Each
stroke uses its most restrictive feed across the surface target, XY,
Z, rotary and volumetric limits. Unchecking it restores per-segment feeds
except on continuous multi-turn spirals and single-wall jobs. Machine
velocity limits cap web requests. A chain of linked axial strokes shares
one commanded feed, including its tightest turn. Acceleration and corner
limits can still slow the physical motion. The preview reports integrated surface
length, uninterrupted deposition runs and commanded speed range. Use
**Estimate with Klipper** to see the effect of acceleration and corners.
The retract length and retract/prime speed inputs override the job defaults.

## Reuse settings

Use **Save settings JSON** at the top of the slicer to download the current
settings. **Load settings JSON** opens a file picker and applies the selected
preset. For clipboard use, expand **Copy or paste settings JSON** and use
**Show current JSON** or **Apply JSON**. The `cyl-probe-settings-v1` object
contains the full set of numeric fields and switches, including temperatures,
disabled modes and blank values represented by `null`.
Unknown settings, missing keys and out-of-range values are rejected before
the form changes. Loading clears the previous preview. Review temperatures
and generate a fresh preview to check geometry and current machine limits.

## Check theta registration

Angles within an input stroke are unwrapped. A short forward crossing is
359° to 361°. A segment from 359° to 1° commands a 358° reverse winding.
The preview flags potential wraps between 180° and 360°, preserves full
turns, and reports the largest grid step and non-extruding A reposition
separately. Inspect travel in machine view and deposition in material view.

For a printable export containing its original calibration header, compare
layers carrying the same pattern. For example, a four-layer job alternating
theta and axial strokes has two matching pairs.

```sh
python -m cyl_probe registration artwork.gcode --layers 1 3
python -m cyl_probe registration artwork.gcode --layers 2 4
```

The command works offline and rejects coordinate resets and unknown
commands. It removes the slicer Z offset, inverts XYZA, and projects both
layers onto the fitted surface. It compares nearest sampled vertices in
both directions, excluding moves whose midpoints fall within cuff bands.
Sampling differences can increase nearest distances. A repeated motif can
hide a shift by exactly one pitch. For equal vertex counts, `ordered_vertices`
also compares absolute A in file order after removing one fixed whole-turn
offset. This exposes extra turns. Check station error and path order before
interpreting this number, since a reversed stroke can cover the same line.
Neither check measures physical mandrel or shell position. For comparisons
keep printer speed and flow overrides at 100%. Changing either during the
print can invalidate the sliced flow cap.

## Reproduce offline

From the repository root, install the ordinary offline extras
(`pip install -e '.[test]'`), then:

```bash
python -m cyl_probe simulate --output samples.csv
python -m cyl_probe fit samples.csv --seed-center 115 150 75 --output profile.json
python -m cyl_probe compile examples/grid.cylpath.json \
  --profile profile.json --limits examples/rotary-limits.synthetic.json \
  --output grid.dry.gcode --preview grid-preview.html
```

Open grid-preview.html in any modern browser, no server/dependencies.
The preview parses the emitted G-code, verifies that the profile matches,
then inverse-transforms its actual XYZ/A endpoints into the material
frame. It samples long emitted moves in the preview so a continuous rotary
loop appears as a contour instead of a chord between endpoints. Rotate the
view, isolate a radial layer, show/hide travels, scrub/play through moves, or
switch to stationary machine XYZ. The displayed lines are centerlines, not
physical bead simulation.
It also reports recorded extrusion, angle range and endpoint bounds.

Regenerate the preview independently after compilation:

```bash
python -m cyl_probe preview grid.dry.gcode --profile profile.json \
  --output grid-review.html
```

The sample limits and fitted profile are **synthetic only**, not printer
configuration. For a real diagnostic job supply your own reviewed X/Y/Z/A
ranges, clearance Z, initial physical A, speed limits, filament and
retraction values. All output files must not already exist.

## Use a printer scan

Save the `CYL_SCAN_DUMP` CSV, then fit it in a terminal from the checkout.
Use the runtime shaft seed reported by `CYL_CONFIG_SHOW`, in machine
coordinates, and set `--axial-direction -1` when the narrow end points
toward machine −X. For example, the fit command template is:

```sh
python -m cyl_probe fit scan.csv --seed-center X Y Z --axial-direction -1 --output scan-profile.json
```

Replace X, Y and Z with the seed values. Use this JSON as `--profile`
for compilation and for independent preview. The offline profile stores
its fit parameters in the canonical +X frame and records the mapping
back to physical machine X and A. Use physical machine coordinates and
angles in the limits JSON. The console `CYL_FIT` report is for inspection.

## Pi-hosted preview

The preview service runs on port 8086 and accepts private-LAN IP addresses
and the printer's `.local` hostname. Open `http://<printer-LAN-IP>:8086` or
`http://<printer-hostname>.local:8086` from a device on the same trusted network.
The deployment binds to all interfaces and has no login; use a trusted LAN
and do not forward this port from the router. For local development, the
server defaults to loopback unless started with `--host 0.0.0.0`.

Choose a LineStudio `.cylpath.json` and select **Build preview**. Inspect
the path and select **Download G-code** or **Upload dry-run G-code to
printer**. Upload stores the fully commented output in Moonraker under
`cyl-probe-dry-runs/`. The service does not submit a print command.

The page starts with the settings recovered from the supplied `a_tool`
dry-run: 80 mm/s surface and first-layer speeds, 80 mm/s XY, 30 mm/s Z,
600°/s rotary and A-only travel limits, 0.98 flow, zero first-layer ring
overtravel, and optimized stroke order. The source cylinder-path file records
20 mm/s, but its emitted moves measure 80 mm/s on all four layers. Layer count,
layer height, bead width, and anchor-ring width still come from the selected
file. Cuff anchoring distance remains one bead width when blank (0.44 mm for
that file); acceleration remains bounded by the registered Klipper limit.

The speed fields apply to this preview job. A blank first-layer speed inherits
the surface speed. Flow ratio scales deposition E without changing
retraction or prime. The optional volumetric cap reduces deposition
feed where the modeled material flow would exceed it. First and later
fan settings emit commented layer fan commands and a final fan-off
command. With only the first-layer fan supplied, the fan is set to zero
on later layers. The settings leave printer configuration intact.

**Non-extruding A travel speed** controls the feed on A-only repositioning
moves. It defaults to the current rotary speed reported by Klipper; the
registered A velocity and acceleration limits still apply. **A junction
speed** sets the rotary instantaneous corner velocity used by the printable
job wrapper. Its default is 10°/s, matching the upper setting in the existing
offline sensitivity comparison. It affects velocity changes at transitions
between pure rotary and other moves; review the native Klipper estimate before
printing. **Rotary acceleration** defaults to the currently registered A
acceleration limit. A lower value is applied only for the rotary job and
restored after `CYL_PRINT_END`; values above the registered limit are rejected.
The control is shown only when the loaded scanner module reports support;
until then the slicer keeps using Klipper's registered limit. Neither speed
nor acceleration setting raises the configured machine limit.

**Z offset from cylinder** shifts every generated machine Z coordinate,
including staged clearance, by the requested amount. Positive values raise
the complete path and negative values lower it. The shifted clearance and all
move endpoints are checked against declared Z limits. Keep it at zero unless
the intended physical gap has been measured.

Feed-only time is calculated from emitted F values and their XYZ, A or
E distances. The page breaks it down into deposition, Z, XY and rotary
travel, and retract/prime. **Estimate with Klipper** runs offline lookahead
with the installed planner and current reported machine limits. That
estimate includes modeled acceleration, junctions and speed caps. The default
A junction speed is 10°/s. Both
estimates exclude heating and setup, and neither includes physical gap,
flow or cooling validation.

The Klipper estimate also evaluates every annotated deposition move. It
reports p05–p95 planned per-move average surface speed and volumetric flow,
plus the count of moves below 90% of their emitted-feed target. It also
reports time-weighted p05–p95 instantaneous rate as a fraction of the emitted
target and its coefficient of variation, including acceleration, cruise and
deceleration phases. Use these measurements to compare surface speed and
rotary acceleration choices before producing printable G-code. They do not
model pressure advance, melt response or actual motor behavior.
When Klipper rejects moves, the page also shows the first rejected record,
layer, XYZA position and planner detail. Printable rotary deposition now uses
the guarded `CYL_G1` command with the compiler's material-surface distance.
Klipper scales E, A, and XYZ ratios against that distance for velocity,
acceleration, and extrusion cross-section checks. Ordinary `G1` moves retain
the stock metric. `CYL_G1` is accepted only during an operator-armed rotary
print, and its distance is bounded by the machine-space chord plus the
configured maximum rotary radius. The offline estimate exercises this same
move wrapper.

**Optimize stroke order and ring seams** chooses nearby endpoints using XY, A and
Z travel time. The final direction choice uses the full XYZ/A reposition cost,
so A-phase preference cannot override a much shorter axial reversal. It
preserves each stroke and its layer while allowing a different direction and
ordering of crossings. For a monotonic full turn at one axial station, it
selects a seam at 15° intervals and preserves the ring direction and
uninterrupted deposition. **Local clearance margin**
uses the maximum modeled swept surface over each travel's X interval,
plus the modeled layer buildup and the requested margin. Blank keeps
the full-clearance travel policy. A zero margin removes extra lift above
the modeled bound. Coincident XYZ/A endpoints connect without a lift or
retraction when either optimization is enabled. The first and last
positions keep the configured full clearance. The preview reports Z
travel, lift count and greatest lift, and the Klipper estimate splits
planned time by motion type.

**First layer** selects `both`, `theta_rings`, or `axial_lines`.
**Other layers** selects `both` or `alternate`. With alternation, a
theta-only first layer is followed by axial lines, and an axial-only first
layer is followed by theta rings. If the first layer has both, layer 2
starts with theta rings. Paths are classified by normalized S and angle
spans. Older `layer_pattern` jobs retain their original behavior. The
legacy checkbox can still select theta/axial alternation for those jobs.
Explicit first-layer and other-layer settings take precedence over the
checkbox.

A positive `anchor_ring_width_mm` creates overlapping full-theta ring paths
inside bands of that axial width at both ends of the design. These bands are
added to every layer regardless of its selected grid orientation, and their
passes run before the other paths on each layer. Ring center spacing is 80% of
bead width to overlap neighboring passes; use zero to disable the bands. The
two bands must not overlap each other. Axial strokes are clipped at these
bands. **Cuff anchoring distance** sets the maximum distance an axial stroke
can enter each band, measured inward from the band's inner edge. The web
setting defaults to one bead width when cuffs are present and must not exceed
the ring-band width. Other source paths are clipped half a bead width
before the inner cuff edges, then theta spiral extensions are added in
anchor mode. Theta loops fully inside a cuff are removed. First-layer
theta rings, including anchor rings, make one full turn
by default. The overtravel field adds deliberate first-layer overlap.
Successive cuff passes and layers stagger their start angles where the A
window allows it. The calibrated crown and rotary envelope can require more
than one queued segment per turn. The Klipper extra's surface junction
calculation uses the circumferential direction as well as the XYZ correction
so lookahead can keep rotating through those segments.
The compiler applies the
configured retract before repositioning between first-layer theta lines,
including when nearby-path optimization is enabled.

**No Z hop for travels under (mm)** defaults to 8 mm of modeled surface
distance between consecutive strokes. Shorter travels retract and reposition
at the current layer height without lifting to clearance. Review these low
travels in the preview: they can cross the shell or catch deposited material.
Set the threshold to 0 to restore a clearance lift for every stroke change.

Local clearance only bounds the fitted mandrel and ideal radial layers.
Validate supports, nozzle/toolhead geometry, residual runout and bead
buildup before physical motion. Travel still raises Z before rotation or
XY translation and keeps A and XY repositioning separate.

The web service accepts cylinder paths up to 8 MiB and no longer imposes a
compiled move-count cap. The 500,000-point input guard is separate from the
compiled move count: each source segment may expand into several machine
moves to meet surface-distance and transform tolerances. The preview packs
position, layer, move-kind, extrusion, and feed arrays as compact binary data
before embedding them in HTML, and the browser expands them into typed arrays.
This avoids the much larger nested JSON arrays used by earlier versions while
preserving every emitted move for inspection and download. Large jobs can
still take substantial CPU time on the Pi.

The service watches for a completed buffered scan or a saved CSV selected
with `CYL_SCAN_LOAD FILE=/path/to/scan.csv`. An accepted fit
becomes the active profile and is saved at
`~/cyl-probe-data/active-profile.json`. A pending or rejected scan leaves
the last accepted profile available. The page reports the profile source,
point count, fit RMS and measured transition. Preview and upload use the
same fit. If it changes between those actions, build the preview again.

The user service unit in `deploy/cyl-probe-web.service` expects the repo
at `~/cyl-probe`, the existing Klipper Python 3 environment with NumPy and
SciPy, the Klipper source checkout for optional lookahead, and a private diagnostic limits JSON at
`~/cyl-probe-data/web-limits.json`. Start it with
`systemctl --user enable --now cyl-probe-web.service` after linking the
unit in `~/.config/systemd/user/` and reloading the user manager. Enable
user lingering to start the service at boot. The unit and service need
no printer config changes. The deployed Pi unit binds to `0.0.0.0:8086`
for trusted-LAN access. It has no login and must not be forwarded from the
router. A web code/unit update only requires restarting
`cyl-probe-web.service`; Klipper does not need a restart.

## Wire contract

A JSON object with `schema: "cylpath-v1"`, `surface` (s_start_mm,
s_end_mm, radius_start_mm, radius_end_mm), `print` (layers,
layer_height_mm, bead_width_mm, print_speed_mm_s, first_layer, other_layers,
and optional anchor_ring_width_mm), and `paths`: arrays
of ordered [S mm, material azimuth degrees] points. S is axial distance
from the nominal large face, not the transition. Azimuth zero follows
Model.point; positive phase requires positive A to bring it to the
crown on a concentric mandrel. Never wrap individual motion coordinates.
A full ring from 0 to 360 retains the complete revolution. The compiler
shifts each entire path by whole turns to start near the current A
coordinate. The compiler may reverse the complete path while preserving
its geometry and bead volume. When repositioning costs tie, it prefers a
compact range around the initial A coordinate. The accumulated spiral
angle carries forward into the next path and the job uses no coordinate
reset. If the declared A limits leave no approach within one revolution,
the compiler reports an error.

The slicer compares the design radii at both ends and at the collar transition
where applicable. The web slicer preserves the file's axial position when it
fits. If that position fails the radius check, it tries sliding the intact
design along the measured taper without changing its length or path shape.
The page reports the resulting placement in millimeters from the nominal
large face. Select **Keep the file's axial position** to require the original
placement. The CLI checks the position supplied in the file. The nominal
face datum has yet to be independently measured, and the compiler stays
within the nominal 230 mm extent.

## Transform and candidate motion

For each station and material azimuth solve the shaft angle that makes
that material point the uppermost point of its ring, taking into account
fitted shaft yaw/pitch, mandrel tilt and eccentricity. Apply layer
height radially in the mandrel frame. Nozzle H is the extra gap plus
first layer height plus one regular height for each subsequent layer.
Split at the collar transition. Seed intervals of at most 90° on eccentric
or tilted mandrels and 360° on concentric ones, so whole turns cannot
hide periodic crown corrections. Subdivide until sampled midpoint errors
are within the XYZ tolerance (default 0.01 mm) and 0.02° in A. Also split
when the ideal surface speed at either end of a mixed tapered segment
differs from its mean by over 0.5%. Constant motor rates within each
segment otherwise cause the material speed to change with radius. Integrate material distance at the bead
mid-height and compute filament from a rounded-rectangle bead section. Each
deposition record carries its modeled surface distance for the native planner
rate evaluator. Straight crown contours stay as long moves instead of being
artificially divided into short stop/start commands. Repeat exactly the same
centerlines for each radial layer. At crossings, both strokes deposit: expect
potential buildup; no overlap compensation yet.

Between paths: retract (except before the first stroke), lift to the
declared global clearance, rotate independently, reposition XYZ at
clearance, descend, prime. Preserve generator path order. This is not
a collision proof; support/chuck/nozzle geometry and previously printed
material require separate validation. No printer-specific start/end
macros or real homing commands are produced. The first commented
position represents an assumed initial safe-clearance location.

Candidate G1 feed for a mixed move uses XYZ distance divided by time
from physical surface distance and declared velocity limits; pure A travel
uses the separate non-extruding travel speed in degrees/min. This is not proof
of stock Klipper extrusion, acceleration, lookahead or pressure advance
behavior. In the reviewed Klipper revision, a move with no XYZ displacement
uses the extra-axis/extrusion move path and is excluded from ordinary
kinematic junction calculation; keeping transform-exact circular contours as
one command avoids unnecessary stop/start boundaries. See the pinned
[Klipper `Move` implementation](https://github.com/Klipper3d/klipper/blob/9ef7a5b018ce7e5c35ea1a5f25ffe332d9bf9247/klippy/toolhead.py#L1408).
Near-rotary moves must still be characterized before any hardware printing.
The compiler does not use a residual runout map (not implemented in main yet).

**All commands including G90, M83 and G1 are prefixed with `;DRY `.**
The strict parser recognizes only this restricted format, with absolute
XYZ/A, relative E, explicit F, layer and motion markers. It rejects any
actual executable lines, off-contract data or a different calibration
fingerprint. No executable mode or bypass is provided. Use only for
offline validation; the calibrated transform/normal-distance convention
and surface-space planner still require physical qualification.

## Updated Klipper

See [COMMISSIONING.md](COMMISSIONING.md) for the Klipper revision tested for bounded probing. Rotary deposition still needs hardware qualification. Record the running revisions before testing motion:

```bash
git -C ~/klipper describe --always --tags --dirty
git -C ~/klipper rev-parse HEAD
git -C ~/klipper hash-object klippy/extras/probe.py
git -C ~/klipper hash-object klippy/extras/manual_stepper.py
```

Proceed through the existing #1–#4 physical gates: safe installed-fixture
homing, reproducible A index/sign, bounded point probe and no-trigger
behavior, multi-angle calibration and residual validation, qualified
native rotary registration, dry motion, pure and mixed rotary extrusion
timing/safety/pressure advance. Only then consider an opt-in host
planner extension and enabling executable print output. Do not weaken
normal extrusion safety or globally alter non-rotary printing.

## Offline checks before the first print

Score separately captured contacts against the frozen profile. The
default targets are 0.05 mm RMS and 0.15 mm maximum radial residual.
Keep the profile unchanged while scoring new contacts.

```sh
python -m cyl_probe validate validation.csv --profile active-profile.json
```

On a host that can import the reviewed Klipper checkout, use the same
native move checks and lookahead to audit the commented file:

```sh
python -m cyl_probe audit grid.dry.gcode --profile active-profile.json \
  --klipper-tree ~/klipper --settings planner-settings.json
```

The private settings JSON contains `printer` and `extruder`
configuration fields, `xyz_limits` as the three machine-axis
minimum/maximum pairs, and `rotary` with `limit_velocity`,
`limit_accel`, and `accel`. Optional rotary fields are
`position_min`, `position_max`, and `instantaneous_corner_velocity`.
Use the intended A registration limits and current CoreXY/Extruder
settings from the machine. Include the native defaulted settings
reported by Klipper where possible. Keep the machine snapshot private.

The audit assumes the first endpoint is the starting pose, normal
temperature permission, a homed CoreXY machine, relative E, absolute
machine XYZA, and unity overrides. The reported timing is planner
motion time under those assumptions. The model runs move checks and
lookahead without initializing hardware. It reports the small-E
allowance independently of a rejection, because Klipper can accept
high XYZ-equivalent ratios despite the configured cross-section limit.

Klipper gives synchronized axes a shared move clock. The move distance
defines the units of its feed and acceleration. For stock `G1` with XYZ
motion that distance is the XYZ chord. The registered rotary stepper
scales the common speed and acceleration by its degrees per unit of move
distance, and its junction limit bounds the change in that ratio times
the junction speed. For rotary deposition, `CYL_G1` uses material distance
for the common move clock. The current scanner uses a combined surface
tangent for corners while continuing to apply the native A and E limits.

The web slicer caps A print and travel speeds at the value reported by
the running scanner. Each continuous, one-direction spiral of more than
one turn uses the lowest feed required by its segment speed and flow
limits. This keeps the emitted material feed constant as radius changes.
Use **Estimate with Klipper** to compare emitted feed with the planned
speed percentiles for each continuous multi-turn deposition run. Axis-limited
move counts distinguish direct speed caps from slowdowns introduced later
by junctions and acceleration. Interior slowdown counts exclude the first
and last moves. The web estimate uses the running scanner's corner
algorithm. For an offline replay of the older algorithm, set
`rotary.surface_junctions` to `false` in the settings JSON.

Run the native regression against the printer's Klipper revision with
`CYL_PROBE_TEST_KLIPPER_TREE=/path/to/klipper python -m pytest -q`.

Before considering a complete shell:

1. Re-establish physical A=0 and verify sign and repeatability after a
   rehome. Capture independent points at the intermediate angles and
   repeat several original points. Check diameter/runout independently
   and confirm the usable axial print area and start/end clearances.
2. Review the swept fixture and toolhead envelope, including the nozzle
   body, chuck, brackets, travel over deposited material, and the
   installed-fixture start, park, and abort routes. Validate the
   transform and the actual first-layer gap at representative stations
   and angles before any extrusion.
3. Under operator control, verify synchronized A-only and mixed XYZ/A
   movement without extrusion, then qualify extrusion timing and
   pressure advance on small test geometry. Stop if timing, indexing or
   gap behavior differs materially from the model. Keep stock extrusion
   guards enabled.
4. Use a single-layer ring and a short helix to check first-layer
   deposition, seam, and release. Check crossings on a small coupon
   before evaluating a long crossed-path multilayer job. Qualify normal
   XYZ/E operation with the addon removed as a separate regression.

Keep the full toolpath in the commented dialect until those gates are
satisfied. A planner pass alone leaves all physical gates open.

## Printable upload

**Upload printable G-code** runs the stock planner audit with the chosen
A junction speed and stores an executable file in Moonraker's
`cyl-probe-prints` directory. Start it from the printer dashboard after
preparing the fixture. The print waits for the first-layer hotend and bed
targets at startup. Optional later-layer targets apply when layer 2 begins
without pausing the job to wait for them. Blank later-layer fields keep the
first-layer targets. A bed target of zero turns the bed heater off. The filament
flow ratio scales deposition independently of retraction and prime.
The API still accepts the older `flow_percent` when `flow_ratio` is absent.

Review the actual travel path and clearance before preparing the start.
With the fixture installed, home using the reviewed fixture procedure,
establish physical A zero against the scan reference, and register A.
Stage at the displayed preview's first clearance Z and initial A, with a
clear XY approach from the current position. Run
`CYL_PRINT_ARM CONFIRM=1` from the console, then start the uploaded file.
Klipper checks homing, clearance Z, A position, offsets, mesh and motor
enable before heating or moving. The arm is consumed on the first
attempt. Layer cooling comes from the selected fan settings. The end of
the program lifts to global clearance and cools the heaters and part
fan. Cancel uses Klipper's native SD cancellation rather than a flat-bed
park macro, then turns the heaters and fan off. If a fault interrupts
the program, use `CYL_PRINT_END` to clear rotary print state after the
printer is ready for commands. The job leaves A registered.

The planner audit assumes the scan still matches the fixture and
material. Review the initial approach, all travel and the abort position
on the machine before arming, especially when local clearance is enabled.
