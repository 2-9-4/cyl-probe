"""Upload and preview page for the loopback service."""

PAGE = """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rotary toolpath preview</title>
<style>
  * { box-sizing: border-box; }
  body { background: #eef3f7; color: #182534; font: 16px system-ui, sans-serif; margin: 0; }
  main { max-width: 1180px; margin: auto; padding: 28px clamp(16px, 4vw, 44px); }
  h1 { font-size: clamp(1.6rem, 4vw, 2.4rem); margin: 0 0 12px; letter-spacing: -.035em; }
  section { background: #fff; border: 1px solid #cedbe5; border-radius: 12px; padding: 18px; margin: 18px 0; }
  .controls { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }
  label { display: grid; gap: 8px; font-weight: 600; }
  fieldset { min-width: 0; border: 0; padding: 0; margin: 0 0 16px; }
  fieldset:last-of-type { margin-bottom: 0; }
  legend { font-weight: 700; padding: 0; margin-bottom: 10px; }
  .settings { display: grid; grid-template-columns: repeat(auto-fit, minmax(162px, 1fr)); gap: 12px; }
  input { max-width: 100%; font: inherit; }
  input[type=number] { width: 100%; padding: 7px 9px; border: 1px solid #a9bfcd; border-radius: 6px; }
  input[type=number]::placeholder { color: #647988; }
  .check { display: flex; align-items: center; gap: 8px; }
  .metrics { display: flex; flex-wrap: wrap; gap: 14px 24px; margin: 0 0 14px; }
  .metrics div { min-width: 100px; }
  .metrics dt { color: #36566b; font-size: .86rem; }
  .metrics dd { margin: 4px 0 0; font-weight: 650; font-variant-numeric: tabular-nums; }
  button, a { border: 0; border-radius: 7px; padding: 10px 14px; font: inherit; font-weight: 600; }
  button { background: #126673; color: white; cursor: pointer; }
  button:disabled { opacity: .55; cursor: wait; }
  a { color: #0c5561; background: #e3f2f4; text-decoration: none; }
  #profile { margin: 0; color: #36566b; }
  #status { margin: 14px 0 0; overflow-wrap: anywhere; }
  #status:empty { display: none; }
  iframe { width: 100%; height: 900px; border: 1px solid #cedbe5; border-radius: 12px; background: white; }
</style>
<main>
  <h1>Rotary toolpath preview</h1>
  <p id="profile" aria-live="polite">Reading active profile…</p>
  <section>
    <form id="compile">
      <fieldset id="inputs">
        <fieldset class="controls">
          <label>Cylinder path
            <input id="job" type="file" accept=".json,application/json" required>
          </label>
          <button id="compileButton">Build preview</button>
        </fieldset>
        <fieldset>
          <legend>Speed and layers</legend>
          <div class="settings">
            <label>Surface speed (mm/s)<input name="surface_speed" type="number" min="0.1" max="300" step="any" value="80"></label>
            <label>First layer (mm/s)<input name="first_layer_speed" type="number" min="0.1" max="300" step="any" value="80"></label>
            <label>XY speed (mm/s)<input name="xy_speed" type="number" min="0.1" max="600" step="any" value="80"></label>
            <label>Z speed (mm/s)<input name="z_speed" type="number" min="0.1" max="30" step="any" value="30"></label>
            <label>Deposition rotary speed (°/s)<input name="a_speed" type="number" min="0.1" max="600" step="any" value="600"></label>
            <label id="aAccelControl">Rotary acceleration (°/s²)<input name="a_accel" type="number" min="0.1" max="100000" step="any" placeholder="Registered Klipper limit"></label>
            <label>Non-extruding A travel speed (°/s)<input name="a_travel_speed" type="number" min="0.1" max="600" step="any" value="600"></label>
            <label>Z offset from cylinder (mm)<input name="z_offset" type="number" min="-10" max="10" step="any" value="0"></label>
            <label>Layers<input name="layers" type="number" min="1" max="32" step="1" placeholder="From file"></label>
            <label>Layer height (mm)<input name="layer_height" type="number" min="0.05" max="1" step="any" placeholder="From file"></label>
            <label>Bead width (mm)<input name="bead_width" type="number" min="0.05" max="3" step="any" placeholder="From file"></label>
          </div>
          <details>
            <summary>Advanced rotary settings</summary>
            <label>A junction speed (°/s)<input name="a_junction_speed" type="number" min="0" max="100" step="any" placeholder="Default · 10"></label>
            <label>First-layer anchor overtravel (°)<input name="anchor_overtravel_deg" type="number" min="0" max="90" step="any" value="0"></label>
            <label>Cuff anchoring distance (mm)<input name="cuff_anchor_distance_mm" type="number" min="0" max="230" step="any" placeholder="One bead width"></label>
            <p>Leave the A junction speed blank for 10°/s. A larger value allows faster transitions into and out of pure A moves. This setting is checked with Klipper's offline estimate.</p>
            <p>Rotary acceleration defaults to the registered Klipper A limit. A lower value is applied only for this rotary print and restored at the end; values above the registered limit are rejected.</p>
            <p>Anchor overtravel extends each complete first-layer theta loop, including optional anchor-ring bands. Cuff anchoring distance caps how far axial strokes can overlap each band from its inner edge; blank uses one bead width when cuffs exist. Other paths, including theta loops, stop half a bead width before the inner cuff edge, and loops fully inside a cuff are removed. The configured retract is applied before moving between those lines. Z offset adds the requested amount to every generated machine Z, including travel clearance.</p>
          </details>
        </fieldset>
        <fieldset>
          <legend>Flow and part cooling</legend>
          <div class="settings">
            <label>Filament flow ratio<input name="flow_ratio" type="number" min="0.01" max="2" step="any" value="0.98"></label>
            <label>Flow (%)<input name="flow_percent" type="number" min="1" max="200" step="any" placeholder="100"></label>
            <label>Max volumetric flow (mm³/s)<input name="max_flow" type="number" min="0.01" max="100" step="any" placeholder="No cap"></label>
            <label>First-layer fan (%)<input name="first_layer_fan" type="number" min="0" max="100" step="any" placeholder="Later-layer fan"></label>
            <label>Later-layer fan (%)<input name="fan" type="number" min="0" max="100" step="any" placeholder="Off if first layer set"></label>
          </div>
        </fieldset>
        <fieldset>
          <legend>Travel between strokes</legend>
          <div class="settings">
            <label class="check"><input name="optimize_order" type="checkbox" checked> Optimize stroke order and ring seams</label>
            <label class="check"><input name="alternate_path_orientation" type="checkbox"> Alternate theta wraps and axial strokes (legacy files)</label>
            <label class="check"><input name="preserve_axial_position" type="checkbox"> Keep the file's axial position</label>
            <label>Local clearance margin (mm)<input name="travel_margin" type="number" min="0" max="10" step="any" placeholder="Full clearance when blank"></label>
            <label>No Z hop for travels under (mm)<input name="no_hop_under_mm" type="number" min="0" max="100" step="any" value="8"></label>
          </div>
          <p>Local clearance is calculated from the mandrel model for preview. Include extra clearance for fixtures and deposited material in the physical review.</p>
          <p>When enabled, odd layers print theta wraps and even layers print axial strokes. Paths are assigned by their normalized S and angle spans, so small coordinate drift in the JSON does not put all paths on every layer.</p>
        </fieldset>
      </fieldset>
    </form>
    <p id="status" role="status"></p>
  </section>
  <section id="result" hidden>
    <dl class="metrics" id="metrics"></dl>
    <p id="placement"></p>
    <p id="timingNote">Feed-only time excludes acceleration, heating and setup.</p>
    <div class="controls">
      <button id="estimate" type="button" hidden>Estimate with Klipper</button>
      <button id="upload" type="button">Upload dry-run G-code to printer</button>
      <a id="download">Download G-code</a>
    </div>
    <p id="audit" role="status"></p>
    <fieldset>
      <legend>Printable upload</legend>
      <div class="controls">
        <label>First-layer hotend (°C)<input id="hotend" type="number" min="1" step="any" required></label>
        <label>First-layer bed (°C)<input id="bed" type="number" min="0" step="any" value="0" required></label>
        <label>Later-layer hotend (°C)<input id="laterHotend" type="number" min="1" step="any" placeholder="Same as first layer"></label>
        <label>Later-layer bed (°C)<input id="laterBed" type="number" min="0" step="any" placeholder="Same as first layer"></label>
        <button id="uploadPrint" type="button">Upload printable G-code</button>
      </div>
      <p id="startPose"></p>
    </fieldset>
    <p>Upload stores the commented G-code in Moonraker.</p>
  </section>
  <iframe id="preview" title="Toolpath preview" hidden></iframe>
</main>
<script>
const el = id => document.getElementById(id);
let job = null;
let busy = false;

function showProfile(p) {
  const details = p.points === undefined ? "" :
      ` · ${p.points} points · ${p.rms_mm.toFixed(3)} mm RMS · transition X ${p.transition_x_mm.toFixed(3)} mm`;
  el("profile").textContent = p.message + details;
  if (p.defaults) {
    for (const [key, value] of Object.entries(p.defaults)) {
      const control = el("compile").elements.namedItem(key);
      if (control) control.placeholder = value;
    }
    el("aAccelControl").hidden = p.defaults.a_accel_override_supported !== true;
  }
}

function duration(seconds) {
  const m = Math.round(seconds / 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` :
         seconds < 60 ? `${Math.round(seconds)} s` : `${m} min`;
}

function showMetrics(data) {
  const t = data.summary.timing;
  const values = [
    ["Feed-only estimate", duration(t.seconds)], ["Deposition", duration(t.deposition_seconds)],
    ["Z travel", duration(t.z_travel_seconds)], ["XY travel", duration(t.xy_travel_seconds)],
    ["Rotary travel", duration(t.a_travel_seconds)], ["Retract and prime", duration(t.retract_prime_seconds)],
    ["Surface path", `${(data.summary.chord_length_mm / 1000).toFixed(1)} m`],
    ["Z lifts / largest", `${t.z_lifts} / ${t.largest_lift_mm.toFixed(2)} mm`],
    ["A speed limits (print / travel)", `${data.effective_a_speed_deg_s} / ${data.effective_a_travel_speed_deg_s} °/s`],
    ["Rotary acceleration", data.a_accel_deg_s2 == null ? "Klipper default" : `${data.a_accel_deg_s2.toFixed(0)} °/s²`],
    ["Peak flow", `${data.peak_flow_mm3_s.toFixed(2)} mm³/s`]
  ];
  el("metrics").replaceChildren();
  for (const [label, value] of values) {
    const item = document.createElement("div");
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = label;
    dd.textContent = value;
    item.append(dt, dd);
    el("metrics").append(item);
  }
}

async function request(url, options) {
  const res = await fetch(url, options);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || ("HTTP " + res.status));
  return data;
}

request("/api/profile").then(showProfile).catch(err => { el("profile").textContent = err.message; });

el("compile").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy) return;
  const file = el("job").files[0];
  if (!file) return;
  const options = {};
  for (const [key, value] of new FormData(el("compile"))) {
    if (value !== "") options[key] = value === "on" ? true : Number(value);
  }
  busy = true;
  el("inputs").disabled = true;
  el("status").textContent = "Building preview…";
  el("result").hidden = true;
  el("preview").hidden = true;
  try {
    const name = file.name.replace(/[^a-zA-Z0-9._-]/g, "-");
    const data = await request("/api/compile", {
      method: "POST", headers: {"X-Job-Name": name, "X-Print-Options": JSON.stringify(options)}, body: file
    });
    job = "/jobs/" + data.job;
    showProfile(data.profile);
    showMetrics(data);
    const placement = data.axial_placement;
    const shift = placement.shift ? ` · shifted ${placement.shift.toFixed(2)} mm to fit the measured taper` : "";
    el("placement").textContent = `Axial placement from the large end · ${placement.start.toFixed(2)}–${placement.end.toFixed(2)} mm${shift}`;
    el("startPose").textContent = `Stage at Z${data.start_z} and physically indexed A${data.start_a}. Review the route and run CYL_PRINT_ARM CONFIRM=1 before starting the file in the printer dashboard.`;
    el("audit").textContent = data.surface_junctions ? "" :
      "Running Klipper uses XYZ-only corners. Estimate with Klipper to check for slowdowns inside rotary paths.";
    el("estimate").hidden = !data.planner_available;
    el("preview").src = job + "/preview";
    el("download").href = job + "/download";
    el("preview").hidden = false;
    el("result").hidden = false;
    el("status").textContent = "";
  } catch (err) {
    el("status").textContent = err.message;
  } finally {
    busy = false;
    el("inputs").disabled = false;
  }
});

el("compile").addEventListener("input", () => {
  if (!job || busy) return;
  job = null;
  el("result").hidden = true;
  el("preview").hidden = true;
  el("status").textContent = "Build a new preview to apply the changes.";
});

el("estimate").addEventListener("click", async () => {
  const selectedJob = job;
  el("estimate").disabled = true;
  el("audit").textContent = "Running offline Klipper lookahead…";
  try {
    const corner = el("compile").elements.namedItem("a_junction_speed").value;
    const settings = corner === "" ? {} : {a_junction_speed: Number(corner)};
    const data = await request(selectedJob + "/estimate", {method: "POST", body: JSON.stringify(settings)});
    if (job !== selectedJob) return;
    if (data.lookahead_seconds === null) {
      const failures = Object.entries(data.stock_rejections).map(([name, count]) => `${name} (${count})`);
      const first = Object.values(data.first_rejections || {})[0];
      const firstText = first ? ` · first: record ${first.record}, layer ${first.layer}, XYZA ${first.xyza.map(x => Number(x).toFixed(3)).join(" ")} · ${first.detail}` : "";
      el("audit").textContent = "Klipper model rejected moves · " + failures.join(", ") + firstText;
    } else {
      const allowance = data.above_cross_section_allowed_by_small_extrusion;
      const p = data.lookahead_phases_seconds;
      const rates = data.deposition_rate_evaluation;
      const surface = rates && rates.planned_surface_mm_s;
      const flow = rates && rates.planned_flow_mm3_s;
      const instant = rates && rates.time_weighted_instantaneous &&
        rates.time_weighted_instantaneous.fraction_of_emitted_target;
      const rateText = surface && flow && instant ?
        ` · per-move surface p05–p95 ${surface.p05.toFixed(1)}–${surface.p95.toFixed(1)} mm/s · flow ${flow.p05.toFixed(2)}–${flow.p95.toFixed(2)} mm³/s` +
        ` · time-weighted surface/flow p05–p95 ${Math.round(instant.p05*100)}–${Math.round(instant.p95*100)}% of target (CV ${Math.round(instant.coefficient_of_variation*100)}%)` +
        ` · ${rates.moves_below_90_percent_target.toLocaleString()} moves below 90% average target` : "";
      const spiralText = data.multi_turn_deposition.slice(0, 8).map(run => {
        const target = run.target_surface_mm_s;
        const planned = run.planned_surface_mm_s;
        if (!target || !planned) return "";
        return ` · Layer ${run.layer}, ${run.turns.toFixed(1)} turns: ${target.min.toFixed(1)}–${target.max.toFixed(1)} mm/s emitted, ${planned.p05.toFixed(1)}–${planned.p95.toFixed(1)} mm/s planned p05–p95, ${run.interior_moves_below_90} slow interior moves, ${run.axis_limited_moves} axis-limited moves`;
      }).join("");
      const junctionText = data.surface_junctions ? "" : " · Running Klipper uses XYZ-only corners";
      el("audit").textContent = "Klipper motion estimate · " + duration(data.lookahead_seconds) +
        ` · deposition ${duration(p.print || 0)} · Z travel ${duration(p.z_travel || 0)} · XY travel ${duration(p.xy_travel || 0)} · rotary travel ${duration(p.a_travel || 0)}` +
        rateText + " · heating and setup excluded" + junctionText + spiralText +
        (allowance ? ` · ${allowance.toLocaleString()} moves use the small-extrusion allowance` : "");
    }
  } catch (err) {
    if (job === selectedJob) el("audit").textContent = err.message;
  } finally {
    el("estimate").disabled = false;
  }
});

el("upload").addEventListener("click", async () => {
  el("upload").disabled = true;
  const selectedJob = job;
  try {
    const data = await request(selectedJob + "/upload", {method: "POST"});
    if (job === selectedJob) el("status").textContent = "Uploaded " + data.path;
  } catch (err) {
    el("status").textContent = err.message;
  } finally {
    el("upload").disabled = false;
  }
});
el("uploadPrint").addEventListener("click", async () => {
  const selectedJob = job;
  if (!["hotend", "bed", "laterHotend", "laterBed"].every(id => el(id).reportValidity())) {
    return;
  }
  el("uploadPrint").disabled = true;
  el("status").textContent = "Checking Klipper moves and preparing printable G-code…";
  try {
    const corner = el("compile").elements.namedItem("a_junction_speed").value;
    const temperatures = {hotend: Number(el("hotend").value), bed: Number(el("bed").value)};
    if (el("laterHotend").value !== "") temperatures.later_hotend = Number(el("laterHotend").value);
    if (el("laterBed").value !== "") temperatures.later_bed = Number(el("laterBed").value);
    const data = await request(selectedJob + "/upload-print", {method: "POST",
      body: JSON.stringify({...temperatures,
                            junction: corner === "" ? 10 : Number(corner)})});
    if (job === selectedJob) el("status").textContent = "Uploaded " + data.path;
  } catch (err) {
    if (job === selectedJob) el("status").textContent = err.message;
  } finally {
    el("uploadPrint").disabled = false;
  }
});
</script>
</html>
"""
