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
  fieldset p { font-size: .9rem; color: #36566b; line-height: 1.5; }
  .mode { background: #eef7f7; padding: 14px; border-radius: 8px; }
  input:disabled, select:disabled { background: #edf1f4; color: #647988; }
  #vaseNote { font-weight: 600; color: #843e00; }
  .settings { display: grid; grid-template-columns: repeat(auto-fit, minmax(162px, 1fr)); gap: 12px; }
  input, select { max-width: 100%; font: inherit; }
  input[type=number], select { width: 100%; padding: 7px 9px; border: 1px solid #a9bfcd; border-radius: 6px; }
  input[type=number]::placeholder { color: #647988; }
  #settingsJson { display: block; width: 100%; min-height: 10rem; margin: 12px 0; font: 14px monospace; }
  #settingsStatus, #angular { color: #36566b; overflow-wrap: anywhere; }
  #settingsStatus:empty { display: none; }
  #presets { margin-top: 12px; }
  summary { cursor: pointer; font-weight: 600; }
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
  [hidden] { display: none !important; }
  #status { margin: 14px 0 0; overflow-wrap: anywhere; }
  #status:empty { display: none; }
  iframe { width: 100%; height: 900px; border: 1px solid #cedbe5; border-radius: 12px; background: white; }
</style>
<main>
  <h1>Rotary toolpath preview</h1>
  <p id="profile" aria-live="polite">Reading active profile…</p>
  <section>
    <div class="controls">
      <button id="saveJson" type="button">Save settings JSON</button>
      <button id="chooseJson" type="button">Load settings JSON</button>
      <input id="loadJson" type="file" accept=".json,application/json" hidden>
    </div>
    <p id="settingsStatus" role="status"></p>
    <details id="presets">
      <summary>Copy or paste settings JSON</summary>
      <button id="showJson" type="button">Show current JSON</button>
      <textarea id="settingsJson" aria-label="Slicer settings JSON" spellcheck="false" placeholder="Paste settings JSON here, or show current settings to copy them."></textarea>
      <button id="applyJson" type="button">Apply JSON</button>
    </details>
    <hr>
    <form id="compile">
      <fieldset id="inputs">
        <fieldset class="controls">
          <label>Cylinder path
            <input id="job" type="file" accept=".json,application/json" required>
          </label>
          <button id="compileButton">Build preview</button>
        </fieldset>
        <fieldset class="mode">
          <legend>Path continuity</legend>
          <div class="settings">
            <label>Grid path order
              <select name="grid_path_order">
                <option value="auto">Automatic</option>
                <option value="axial_first">Axial lines first</option>
                <option value="theta_first">Theta paths first</option>
              </select>
            </label>
            <label class="check"><input name="uniform_speed" type="checkbox" checked> Hold one surface speed per stroke</label>
            <label class="check"><input name="spiral_cuffs" type="checkbox"> Spiral cuffs</label>
            <label>Theta spiral remnants
              <select name="theta_spiral_orphans">
                <option value="drop">Keep only the main spiral</option>
                <option value="anchor">Keep all pieces and anchor into cuffs</option>
              </select>
            </label>
            <label class="check"><input name="lock_cuff_seams" type="checkbox"> Repeat cuff seam angles across layers</label>
            <label>Cuff width (mm)<input name="cuff_width_mm" type="number" min="0" max="115" step="any" placeholder="From file"></label>
            <label class="check"><input id="linkAxial" type="checkbox"> Connect axial lines with theta arcs</label>
            <label>Max link length (mm)<input name="axial_link_mm" type="number" min="0.01" max="20" step="any" value="3" required disabled></label>
          </div>
          <p>On layers with both path types, choose which goes first after the cuffs. Theta paths include the spiral and rings. Automatic can interleave path types.</p>
          <p>Links extrude at grid flow along the same axial station, including across 360°. Longer gaps and different stations keep separate strokes. Use optimized order to favor nearby lines.</p>
          <p>Spiral cuffs wind from each outer rim toward the artwork. Use bands at least two beads wide with zero overtravel. Each rim varies by up to one turn of pitch.</p>
          <label class="check"><input id="vase" type="checkbox"> Replace artwork and cuffs with one helical wall</label>
          <div id="vasePanel" hidden>
            <p id="vaseNote">Uses only the file’s axial extent and surface dimensions, with one radial layer. Pitch wider than the bead leaves openings. Check the full A range and end clearance.</p>
            <div class="settings">
              <label>Axial pitch per turn (mm)<input name="vase_pitch_mm" type="number" min="0.05" max="230" step="any" placeholder="Required" required disabled></label>
              <label>Length from narrow end (mm)<input name="vase_length_mm" type="number" min="0.05" max="230" step="any" placeholder="Full design length" disabled></label>
            </div>
          </div>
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
          <legend>First layer and release</legend>
          <div class="settings">
            <label>First layer height (mm)<input name="first_layer_height" type="number" min="0.05" max="1" step="any" placeholder="Layer height"></label>
            <label>First layer grid flow ratio<input name="first_layer_flow_ratio" type="number" min="0.01" max="2" step="any" placeholder="Grid flow ratio"></label>
            <label>First layer cuff flow ratio<input name="first_layer_cuff_flow_ratio" type="number" min="0.01" max="2" step="any" placeholder="Cuff or first grid flow"></label>
            <label>Extra radial gap (mm)<input name="release_gap_mm" type="number" min="0" max="0.3" step="any" value="0"></label>
            <label>Crown tolerance (mm)<input name="crown_tolerance_mm" type="number" min="0.002" max="0.02" step="any" value="0.01"></label>
          </div>
          <p>Height sets bead volume. Extra gap lifts the whole shell radially without adding bead thickness. It adds to any machine Z offset. Excess gap or low flow can lose adhesion. Test one change at a time on a short sample.</p>
        </fieldset>
        <fieldset>
          <legend>Flow and part cooling</legend>
          <div class="settings">
            <label>Grid flow ratio<input name="flow_ratio" type="number" min="0.01" max="2" step="any" value="0.98"></label>
            <label>Cuff flow ratio<input name="cuff_flow_ratio" type="number" min="0.01" max="2" step="any" placeholder="Follow grid by layer"></label>
            <label>Max volumetric flow (mm³/s)<input name="max_flow" type="number" min="0.01" max="100" step="any" placeholder="No cap"></label>
            <label>First-layer fan (%)<input name="first_layer_fan" type="number" min="0" max="100" step="any" placeholder="Later-layer fan"></label>
            <label>Later-layer fan (%)<input name="fan" type="number" min="0" max="100" step="any" placeholder="Off if first layer set"></label>
          </div>
          <p>Ratios are independent. A cuff value applies to all cuffs unless you set its first layer separately. The single helical wall uses grid flow.</p>
        </fieldset>
        <fieldset>
          <legend>Travel between strokes</legend>
          <div class="settings">
            <label class="check"><input name="optimize_order" type="checkbox" checked> Optimize stroke order and ring seams</label>
            <label class="check"><input name="alternate_path_orientation" type="checkbox"> Alternate theta wraps and axial strokes (legacy files)</label>
            <label class="check"><input name="preserve_axial_position" type="checkbox"> Keep the file's axial position</label>
            <label>Retract (mm)<input name="retract_mm" type="number" min="0" max="5" step="any" placeholder="Printer default"></label>
            <label>Retract and prime (mm/s)<input name="retract_speed" type="number" min="0.1" max="50" step="any" placeholder="Printer default"></label>
            <label>Local clearance margin (mm)<input name="travel_margin" type="number" min="0" max="10" step="any" placeholder="Full clearance when blank"></label>
            <label>No Z hop for travels under (mm)<input name="no_hop_under_mm" type="number" min="0" max="100" step="any" value="8"></label>
          </div>
          <p>Auto-placement may shift the design along the taper after a rescan. Select “Keep the file's axial position” to require the original stations. Include extra clearance for fixtures and deposited material in the physical review.</p>
          <p>When enabled, odd layers print theta wraps and even layers print axial strokes. Paths are assigned by their normalized S and angle spans, so small coordinate drift in the JSON does not put all paths on every layer.</p>
        </fieldset>
      </fieldset>
    </form>
    <hr>
    <fieldset id="portable">
      <legend>Reusable rotary job</legend>
      <div class="settings">
        <label>First-layer hotend (°C)<input id="hotend" type="number" min="1" step="any" required></label>
        <label>First-layer bed (°C)<input id="bed" type="number" min="0" step="any" value="0" required></label>
        <label>Later-layer hotend (°C)<input id="laterHotend" type="number" min="1" step="any" placeholder="Same as first layer"></label>
        <label>Later-layer bed (°C)<input id="laterBed" type="number" min="0" step="any" placeholder="Same as first layer"></label>
      </div>
      <p>Save the artwork and settings before scanning. Klipper recalculates the route, flow and feed from the selected scan at each start. Build preview above to inspect the current fit. Temperatures apply to both exports.</p>
      <div class="controls">
        <button id="portableDownload" type="button">Download reusable G-code</button>
        <button id="portableUpload" type="button" disabled>Upload reusable G-code</button>
      </div>
      <p id="portableState">Checking Klipper support…</p>
    </fieldset>
    <p id="status" role="status"></p>
  </section>
  <section id="result" hidden>
    <dl class="metrics" id="metrics"></dl>
    <p id="mode"></p>
    <p id="placement"></p>
    <p id="angular"></p>
    <p id="timingNote">Feed-only time excludes acceleration, heating and setup. Estimates assume 100% printer speed and flow. Increasing either override can exceed the sliced flow cap.</p>
    <div class="controls">
      <button id="estimate" type="button" hidden>Estimate with Klipper</button>
      <button id="upload" type="button">Upload dry-run G-code to printer</button>
      <a id="download">Download G-code</a>
    </div>
    <p id="audit" role="status"></p>
    <fieldset id="fixedExport">
      <legend>Fixed XYZA export for this preview</legend>
      <button id="uploadPrint" type="button">Upload fixed G-code</button>
      <p id="startPose"></p>
    </fieldset>
    <p>Uploads store files in Moonraker for manual start.</p>
  </section>
  <iframe id="preview" title="Toolpath preview" hidden></iframe>
</main>
<script>
const el = id => document.getElementById(id);
let job = null;
let busy = false;

function updateMode() {
  const vase = el("vase").checked;
  const fields = el("compile").elements;
  el("vasePanel").hidden = !vase;
  fields.namedItem("vase_pitch_mm").disabled = !vase;
  fields.namedItem("vase_length_mm").disabled = !vase;
  el("linkAxial").disabled = vase;
  fields.namedItem("axial_link_mm").disabled = vase || !el("linkAxial").checked;
  for (const key of ["layers", "spiral_cuffs", "cuff_width_mm", "cuff_anchor_distance_mm",
                     "anchor_overtravel_deg", "alternate_path_orientation", "lock_cuff_seams",
                     "cuff_flow_ratio", "first_layer_cuff_flow_ratio", "grid_path_order",
                     "theta_spiral_orphans"]) {
    fields.namedItem(key).disabled = vase;
  }
}
el("vase").addEventListener("change", updateMode);
el("linkAxial").addEventListener("change", updateMode);
updateMode();

// Keep all values, including temporarily disabled controls and blank overrides.
const settingFields = new Map(
  [...document.querySelectorAll('#compile input[type="number"], #compile input[type="checkbox"], #compile select, #portable input[type="number"]')]
    .map(input => [input.name || input.id, input]));
const settingsSchema = "cyl-probe-settings-v1";
const presetDefaults = {grid_path_order: "auto", theta_spiral_orphans: "drop"};
function settingsText() {
  const settings = {};
  for (const [key, input] of settingFields) {
    if (input.validity.badInput) throw new Error("Invalid number in " + key);
    settings[key] = input.type === "checkbox" ? input.checked :
      input.type === "select-one" ? input.value :
      input.value === "" ? null : input.valueAsNumber;
  }
  validateSettings(settings);
  return JSON.stringify({schema: settingsSchema, settings}, null, 2);
}

function validateSettings(settings) {
  if (!settings || typeof settings !== "object" || Array.isArray(settings))
    throw new Error("Expected a settings object.");
  for (const key of Object.keys(settings)) {
    if (!settingFields.has(key)) throw new Error("Unknown setting " + key);
  }
  for (const [key, input] of settingFields) {
    if (Object.hasOwn(presetDefaults, key) && !Object.hasOwn(settings, key)) continue;
    if (!Object.hasOwn(settings, key)) throw new Error("Missing setting " + key);
    const value = settings[key];
    if (input.type === "checkbox") {
      if (typeof value !== "boolean") throw new Error("Expected a switch for " + key);
    } else if (input.type === "select-one") {
      if (![...input.options].some(option => option.value === value))
        throw new Error("Invalid value for " + key);
    } else if (value !== null) {
      if (!Number.isFinite(value) || (input.min && value < Number(input.min)) ||
          (input.max && value > Number(input.max)) ||
          (input.step === "1" && !Number.isInteger(value)))
        throw new Error("Invalid value for " + key);
    }
  }
}

function applySettings(text) {
  if (busy) throw new Error("Wait for the current preview to finish.");
  if (text.length > 65536) throw new Error("Settings JSON is too large.");
  const preset = JSON.parse(text);
  if (preset?.schema !== settingsSchema) throw new Error("Expected " + settingsSchema);
  validateSettings(preset.settings);
  for (const [key, input] of settingFields) {
    const value = preset.settings[key];
    if (input.type === "checkbox") input.checked = value;
    else input.value = value ?? presetDefaults[key] ?? "";
  }
  updateMode();
  el("settingsJson").value = text;
  el("compile").dispatchEvent(new Event("input"));
  return "Settings loaded. Review temperatures and build a new preview.";
}

async function presetAction(action) {
  try {
    el("settingsStatus").textContent = await action();
  } catch (error) {
    el("settingsStatus").textContent = error.message;
  }
}
el("showJson").onclick = () => presetAction(() => {
  el("settingsJson").value = settingsText();
  el("settingsJson").select();
  return "Current settings selected for copying.";
});
el("saveJson").onclick = () => presetAction(() => {
  const link = document.createElement("a");
  link.download = "cyl-probe-settings.json";
  link.href = URL.createObjectURL(new Blob([settingsText()], {type: "application/json"}));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  return "Settings download requested.";
});
el("applyJson").onclick = () => presetAction(() => applySettings(el("settingsJson").value));
el("chooseJson").onclick = () => el("loadJson").click();
el("loadJson").onchange = () => presetAction(async () => {
  const file = el("loadJson").files[0];
  el("loadJson").value = "";
  if (!file) return "";
  if (file.size > 65536) throw new Error("Settings file is too large.");
  return applySettings(await file.text());
});

function showProfile(p) {
  const details = p.points === undefined ? "" :
      ` · ${p.points} points · ${p.rms_mm.toFixed(3)} mm RMS · transition X ${p.transition_x_mm.toFixed(3)} mm`;
  el("profile").textContent = p.message + details;
  if (p.defaults) {
    el("portableUpload").disabled = !p.portable_jobs;
    el("portableState").textContent = p.portable_jobs ?
      "Use a completed scan or CYL_SCAN_LOAD. Stage and review the route before CYL_PRINT_ARM CONFIRM=1. For a fresh attended scan, add SCAN_FIRST=1 after the cold point test. This includes a return to A0 at clearance. Upload never starts a print." :
      "Download is available now. Reusable jobs require the updated Klipper module before upload or use.";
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
  const a = data.summary.angular;
  const where = a.largest_reposition;
  el("angular").textContent = [
    where ? `Largest non-extruding A move · layer ${where.layer}, ${where.start_a.toFixed(2)}° to ${where.end_a.toFixed(2)}° (${a.max_travel_deg.toFixed(2)}°)` : "No A repositioning",
    `Largest grid A move ${a.max_grid_move_deg.toFixed(3)}°`,
    `${a.grid_turn_crossings} grid crossings of full turns`,
    `${a.grid_reversals} commanded A reversals within grid strokes`,
    a.source_wrap_candidates ? `Review ${a.source_wrap_candidates} input segments between 180° and 360°. Angles are unwrapped. Use 359° to 361° for a short forward crossing.` : ""
  ].filter(Boolean).join(" · ");
  const values = [
    ["Feed-only estimate", duration(t.seconds)], ["Deposition", duration(t.deposition_seconds)],
    ["Z travel", duration(t.z_travel_seconds)], ["XY travel", duration(t.xy_travel_seconds)],
    ["Rotary travel", duration(t.a_travel_seconds)], ["Retract and prime", duration(t.retract_prime_seconds)],
    ["Surface path", `${(data.summary.surface_length_mm / 1000).toFixed(2)} m`],
    ["Deposition runs", data.summary.deposition_runs.toLocaleString()],
    ["Axial links / longest", `${a.axial_links} / ${a.longest_link_mm.toFixed(2)} mm`],
    ["Commanded surface speed", `${data.summary.commanded_min_mm_s.toFixed(1)}–${data.summary.commanded_max_mm_s.toFixed(1)} mm/s`],
    ["First layer radial height before Z offset", `${data.first_layer_radial_mm.toFixed(3)} mm`],
    ["Z speed limit", `${data.effective_z_speed_mm_s} mm/s`],
    ["A range", `${data.summary.a_min.toFixed(1)}° to ${data.summary.a_max.toFixed(1)}°`],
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

function jobOptions() {
  const fields = el("compile").elements;
  const options = {};
  for (const [key, value] of new FormData(el("compile"))) {
    if (value !== "") options[key] = fields.namedItem(key).type === "select-one" ? value :
      value === "on" ? true : Number(value);
  }
  return options;
}

function printTargets() {
  const corner = el("compile").elements.namedItem("a_junction_speed").value;
  const t = {hotend: Number(el("hotend").value), bed: Number(el("bed").value),
             junction: corner === "" ? 10 : Number(corner)};
  if (el("laterHotend").value !== "") t.later_hotend = Number(el("laterHotend").value);
  if (el("laterBed").value !== "") t.later_bed = Number(el("laterBed").value);
  return t;
}

async function portable(upload) {
  if (busy || !el("compile").reportValidity() ||
      !["hotend","bed","laterHotend","laterBed"].every(id => el(id).reportValidity())) return;
  const file = el("job").files[0];
  const name = file.name.replace(/[^a-zA-Z0-9._-]/g, "-");
  const args = {method: "POST", body: file, headers: {"X-Job-Name": name,
    "X-Print-Options": JSON.stringify(jobOptions()), "X-Print-Targets": JSON.stringify(printTargets())}};
  busy = true;
  el("inputs").disabled = true;
  el("status").textContent = "Preparing reusable job…";
  try {
    if (upload) {
      const data = await request("/api/upload-portable", args);
      el("status").textContent = `Uploaded ${data.path}. Stage at Z${data.start_z} and physically indexed A${data.start_a}.`;
    } else {
      const response = await fetch("/api/portable", args);
      if (!response.ok) throw new Error((await response.json()).error);
      const link = document.createElement("a");
      link.href = URL.createObjectURL(await response.blob());
      link.download = name.replace(/\\.cylpath\\.json$/i, "") + ".rotary.gcode";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      el("status").textContent = "Reusable job saved. Fit and planner checks run at print start.";
    }
  } catch (err) {
    el("status").textContent = err.message;
  } finally {
    busy = false;
    el("inputs").disabled = false;
  }
}
el("portableDownload").onclick = () => portable(false);
el("portableUpload").onclick = () => portable(true);

el("compile").addEventListener("submit", async event => {
  event.preventDefault();
  if (busy) return;
  const file = el("job").files[0];
  if (!file) return;
  const options = jobOptions();
  busy = true;
  el("inputs").disabled = true;
  el("chooseJson").disabled = true;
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
    el("mode").textContent = data.vase_pitch_mm == null ?
      `Artwork · ${data.summary.layers} layer(s)` :
      `Single helical wall · ${data.vase_pitch_mm} mm per turn · artwork and cuffs replaced` +
      (data.vase_pitch_mm > data.bead_width_mm ? " · Open winding, pitch exceeds bead width" : "");
    const placement = data.axial_placement;
    const shift = placement.shift ? ` · shifted ${placement.shift.toFixed(2)} mm to fit the preview taper` : "";
    el("placement").textContent = `Axial placement from the large end · ${placement.start.toFixed(2)}–${placement.end.toFixed(2)} mm${shift}`;
    el("startPose").textContent = `Stage at Z${data.start_z} and physically indexed A${data.start_a}. Review the route and run CYL_PRINT_ARM CONFIRM=1 before starting the file in the printer dashboard.`;
    el("audit").textContent = data.nominal ? "Nominal geometry only. Rebuild after scanning to review actual placement." :
      data.surface_junctions ? "" :
      "Running Klipper uses XYZ-only corners. Estimate with Klipper to check for slowdowns inside rotary paths.";
    el("fixedExport").hidden = data.nominal;
    el("upload").hidden = data.nominal;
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
    el("chooseJson").disabled = false;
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
    const data = await request(selectedJob + "/upload-print", {method: "POST",
      body: JSON.stringify(printTargets())});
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
