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
  input { max-width: 100%; }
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
    <form id="compile" class="controls">
      <label>Cylinder path
        <input id="job" type="file" accept=".json,application/json" required>
      </label>
      <button id="compileButton">Build preview</button>
    </form>
    <p id="status" role="status"></p>
  </section>
  <section id="result" hidden>
    <div class="controls">
      <button id="upload" type="button">Upload dry-run G-code to printer</button>
      <a id="download">Download G-code</a>
    </div>
    <p>Dry-run moves are commented out. Upload stores the file in Moonraker.</p>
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
  busy = true;
  el("compileButton").disabled = true;
  el("status").textContent = "Building preview…";
  el("result").hidden = true;
  el("preview").hidden = true;
  try {
    const name = file.name.replace(/[^a-zA-Z0-9._-]/g, "-");
    const data = await request("/api/compile", {
      method: "POST", headers: {"X-Job-Name": name}, body: file
    });
    job = "/jobs/" + data.job;
    showProfile(data.profile);
    el("preview").src = job + "/preview";
    el("download").href = job + "/download";
    el("preview").hidden = false;
    el("result").hidden = false;
    el("status").textContent = "";
  } catch (err) {
    el("status").textContent = err.message;
  } finally {
    busy = false;
    el("compileButton").disabled = false;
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
</script>
</html>
"""
