"""Independent strict parser/HTML preview of the *emitted* dry-run G-code.

Reconstruct material positions from physical XYZA and the fitted model,
rather than using the original artwork or compiler's planned surface paths.
"""
import hashlib
import base64
import json
import math
import re
from dataclasses import dataclass
import numpy as np
from .toolpath import Crown

HEADER = "; CYL-PROBE DRY-RUN v1 — NON-EXECUTABLE"
PARAMETERS_PREFIX = "; cyl-probe-slice-parameters-v1="
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
MOVE = re.compile(r";DRY G1 " + " ".join(f"{k}({NUMBER})" for k in "XYZAEF")
                  + r" ; layer=(\d+) kind=(start|travel|print|retract|prime)"
                  + r"(?: surface_mm=(" + NUMBER + r"))?(?: role=(grid|cuff|link|purge))?$")
FAN = re.compile(r";DRY M106 S([0-9]{1,3}) ; layer=([0-9]{1,2})$")


def fingerprint(model):
    fields = [model.x, model.p.tolist()]
    if model.axial_direction != 1:
        fields.append(model.axial_direction)
    raw = json.dumps(fields, separators=(",",":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Record:
    axes: tuple
    extrusion: float
    feed: float
    layer: int
    kind: str
    surface_distance: float | None = None
    role: str | None = None


def header_metadata(text):
    """Return the profile and slicer-parameter comments from a dry-run header."""
    lines = text.splitlines()[:6]
    return tuple(line for line in lines
                 if line.startswith(("; profile-sha256=", PARAMETERS_PREFIX)))


def preserve_header_metadata(source_text, output_text):
    """Keep recoverable slice settings at the top of an executable export."""
    metadata = header_metadata(source_text)
    if not metadata:
        return output_text
    lines = output_text.splitlines()
    insertion = 1 if lines and lines[0].startswith("; Rotary print.") else 0
    lines[insertion:insertion] = metadata
    return "\n".join(lines)+("\n" if output_text.endswith("\n") else "")


def parse_gcode(text, model):
    lines = text.splitlines()
    prefix = [HEADER, f"; profile-sha256={fingerprint(model)}",
              "; Every motion is commented out; no hardware commissioning or authorization."]
    if lines[:len(prefix)] != prefix:
        raise ValueError("unsupported dry-run dialect or calibration mismatch")
    body_start = len(prefix)
    if body_start < len(lines) and lines[body_start].startswith(PARAMETERS_PREFIX):
        try:
            metadata = json.loads(lines[body_start][len(PARAMETERS_PREFIX):])
        except (json.JSONDecodeError, TypeError) as error:
            raise ValueError("invalid slice-parameter header") from error
        calibration = metadata.get("calibration") if isinstance(metadata, dict) else None
        if (not isinstance(metadata, dict)
                or metadata.get("schema") != "cyl-probe-slice-parameters-v1"
                or not isinstance(calibration, dict)
                or calibration.get("profile_sha256") != fingerprint(model)):
            raise ValueError("invalid slice-parameter header")
        body_start += 1
    expected = [";DRY G90", ";DRY M83"]
    if (lines[body_start:body_start+len(expected)] != expected
            or lines[-1:] != ["; END DRY RUN"]):
        raise ValueError("unsupported dry-run dialect or calibration mismatch")
    records = []
    next_layer = None
    end = len(lines)-2 if lines[-2:-1] == [";DRY M107"] else len(lines)-1
    for line in lines[body_start+len(expected):end]:
        fan = FAN.fullmatch(line)
        if fan:
            pwm,layer = map(int,fan.groups())
            previous_layer = records[-1].layer if records else 0
            if pwm>255 or layer != previous_layer+1 or next_layer is not None:
                raise ValueError("invalid layer cooling command")
            next_layer = layer
            continue
        m = MOVE.fullmatch(line)
        if not m:
            raise ValueError("unrecognized or executable G-code line")
        *values, layer, kind, surface, role = m.groups()
        if role is not None and (kind != "print" or surface is None):
            raise ValueError("unexpected deposition role")
        x,y,z,a,e,f = map(float,values)
        surface_distance = None if surface is None else float(surface)
        l = int(layer)
        if next_layer is not None and next_layer != l:
            raise ValueError("cooling command does not match the following layer")
        next_layer = None
        if not all(map(math.isfinite,(x,y,z,a,e,f))) or f <= 0 or not 1 <= l <= 32:
            raise ValueError("invalid numeric G-code record")
        if (kind in ("start","travel") and e != 0) or (
                kind in ("print","prime") and e <= 0) or (kind=="retract" and e >= 0):
            raise ValueError("motion marker and extrusion disagree")
        if (surface_distance is not None
                and (kind != "print" or not math.isfinite(surface_distance)
                     or surface_distance <= 0)):
            raise ValueError("invalid printed surface distance")
        v = (x,y,z,a)
        if not records:
            if kind != "start" or l != 1:
                raise ValueError("missing initial clearance position")
        else:
            prev = records[-1]
            if kind == "start" or l < prev.layer or l > prev.layer+1:
                raise ValueError("invalid position/layer sequence")
            moving = v != prev.axes
            if kind in ("print", "travel") and not moving:
                # Legacy output can contain a sub-micron segment that rounded
                # to its preceding endpoint. It has no representable motion;
                # dropping it also drops its tiny associated extrusion.
                continue
            if kind not in ("print", "travel") and moving:
                raise ValueError("motion marker and position disagree")
        records.append(Record(v,e,f,l,kind,surface_distance,role))
    if next_layer is not None:
        raise ValueError("cooling command has no following move")
    if not records or not any(r.kind=="print" for r in records):
        raise ValueError("no deposition records")
    return records


def angular_summary(records):
    """Measure actual unwrapped commands, separating travel from deposition."""
    travel = grid = crossings = links = reversals = 0
    previous_grid_delta = 0.
    longest_link = current_link = 0.
    largest_reposition = None
    for i in range(1,len(records)):
        prev,r = records[i-1],records[i]
        a,b = prev.axes[3],r.axes[3]
        delta = abs(b-a)
        if r.kind=="travel" and delta>travel:
            travel = delta
            largest_reposition = dict(layer=r.layer,record=i+1,start_a=a,end_a=b)
        if r.role=="grid":
            grid = max(grid,delta)
            crossings += abs(math.floor(b/360.)-math.floor(a/360.))
            if delta:
                reversals += int(previous_grid_delta*(b-a)<0.)
                previous_grid_delta = b-a
        else:
            previous_grid_delta = 0.
        if r.role=="link":
            if prev.role!="link":
                links += 1
                current_link = 0.
            current_link += r.surface_distance
            longest_link = max(longest_link,current_link)
    return dict(max_travel_deg=travel,largest_reposition=largest_reposition,
                max_grid_move_deg=grid,grid_turn_crossings=crossings,
                grid_reversals=reversals,
                axial_links=links,longest_link_mm=longest_link)


def preview_data(text,model):
    records = parse_gcode(text,model)
    physical = np.fromiter((value for r in records for value in r.axes),
                           dtype=np.float64).reshape((-1,4))
    material = Crown(model).material(physical)
    xyz = physical[:,:3]
    filament = sum(r.extrusion for r in records if r.kind=="print")
    codes = {"start":0,"travel":1,"print":2,"retract":3,"prime":4}
    kinds = np.fromiter((codes[r.kind] for r in records),dtype=np.uint8,count=len(records))
    layers = np.fromiter((r.layer for r in records),dtype=np.uint8,count=len(records))

    # The emitted G-code stores endpoints, but a long pure-A move traces a
    # complete contour on the material. Sample linear XYZA motion for the
    # viewer so full rings render as rings instead of endpoint chords.
    delta = np.diff(physical,axis=0)
    xyz_distance = np.linalg.norm(delta[:,:3],axis=1)
    angle_distance = np.abs(delta[:,3])
    steps = np.maximum(1,np.maximum(np.ceil(xyz_distance),np.ceil(angle_distance/5.))).astype(np.uint32)
    draw_count = int(steps.sum(dtype=np.uint64))+1
    draw_axes = np.empty((draw_count,4),dtype=np.float64)
    draw_ends = np.empty(len(records),dtype="<u4")
    draw_axes[0],draw_ends[0] = physical[0],0
    cursor = 1
    for index,step_count in enumerate(steps,start=1):
        count = int(step_count)
        fractions = np.arange(1,count+1,dtype=np.float64)[:,None]/count
        draw_axes[cursor:cursor+count] = physical[index-1] + fractions*delta[index-1]
        cursor += count
        draw_ends[index] = cursor-1
    draw_material = Crown(model).material(draw_axes)
    printing = kinds[1:]==codes["print"]
    travelling = kinds[1:]==codes["travel"]
    xyz_delta = np.diff(xyz,axis=0)
    xyz_distance = np.linalg.norm(xyz_delta,axis=1)
    a_delta = np.abs(np.diff(physical[:,3]))
    feed = np.fromiter((r.feed/60 for r in records[1:]),dtype=float)
    extrusion = np.fromiter((r.extrusion for r in records[1:]),dtype=float)
    distance = np.where(xyz_distance>=1e-9,xyz_distance,np.maximum(a_delta,np.abs(extrusion)))
    seconds = distance/feed
    lifts = xyz_delta[travelling & (xyz_delta[:,2]>0),2]
    timing = dict(
        seconds=float(seconds.sum()),
        deposition_seconds=float(seconds[printing].sum()),
        z_travel_seconds=float(seconds[travelling & (xyz_delta[:,2]!=0)].sum()),
        xy_travel_seconds=float(seconds[travelling & (xyz_delta[:,2]==0) & (a_delta==0)].sum()),
        a_travel_seconds=float(seconds[travelling & (a_delta!=0)].sum()),
        retract_prime_seconds=float(seconds[~(printing | travelling)].sum()),
        z_travel_mm=float(np.abs(xyz_delta[travelling,2]).sum()),
        z_lifts=len(lifts),
        largest_lift_mm=float(lifts.max()) if len(lifts) else 0.,
        peak_deposition_filament_mm_s=float(np.max(extrusion[printing]/seconds[printing])),
    )
    # Chord estimate only, avoids implying exact planner timing.
    print_distance = float(np.linalg.norm(np.diff(material,axis=0)[printing],axis=1).sum())
    # A full rotary turn has a zero-length endpoint chord. Use the compiler's
    # integrated lengths when every deposition record carries one.
    lengths = np.array([r.surface_distance for r in records if r.kind=="print"],dtype=float)
    surface = {}
    if np.isfinite(lengths).all():
        rates = lengths/seconds[printing]
        surface = dict(surface_length_mm=round(float(lengths.sum()),3),
                       commanded_min_mm_s=float(rates.min()),commanded_max_mm_s=float(rates.max()))
    starts = printing & np.r_[True,~printing[:-1]]

    def packed(values):
        rounded = np.round(values,4).astype("<f4",copy=False)
        return base64.b64encode(rounded.tobytes()).decode("ascii")

    return dict(
        material=packed(material), machine=packed(physical),
        layers=base64.b64encode(layers.tobytes()).decode("ascii"),
        kinds=base64.b64encode(kinds.tobytes()).decode("ascii"),
        draw_material=packed(draw_material),
        draw_ends=base64.b64encode(draw_ends.tobytes()).decode("ascii"),
        extrusion=packed(np.fromiter((r.extrusion for r in records),dtype=np.float64)),
        feeds=packed(np.fromiter((r.feed for r in records),dtype=np.float64)),
        radius=[float(model.radius(-15)),float(model.radius(215))],
        summary=dict(moves=len(records), layers=records[-1].layer, timing=timing,
                     angular=angular_summary(records),
                     deposition_runs=int(starts.sum()),**surface,
                     filament_mm=round(filament,3), chord_length_mm=round(print_distance,3),
                     xyz_min=np.min(xyz,axis=0).tolist(),xyz_max=np.max(xyz,axis=0).tolist(),
                     a_min=float(np.min(physical[:,3])),a_max=float(np.max(physical[:,3]))))


def render_html(text,model):
    return html_from_data(preview_data(text,model))


def html_from_data(data):
    encoded = json.dumps(data,separators=(",",":"),allow_nan=False)
    # Only numeric data and enumerated motion kinds are embedded.
    return HTML.replace("__DATA__",encoded)


HTML = r"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Rotary G-code inspection</title>
<style>
body{font:15px system-ui,sans-serif;background:#f1f5f9;color:#182432;margin:0;padding:24px}
main{max-width:1100px;margin:auto}h1{font-size:24px;margin:0 0 10px}
.panel{background:#fff;border:1px solid #cbd5e1;border-radius:12px;padding:16px;margin:12px 0}
.controls{display:flex;flex-wrap:wrap;gap:16px;align-items:center}
label{display:flex;gap:6px;align-items:center}input[type=range]{max-width:180px}
canvas{width:100%;height:auto;display:block;background:#f8fafc;border-radius:6px}
small{color:#475569}button,select{font:inherit;padding:6px} #stats{white-space:pre-wrap;font-variant-numeric:tabular-nums}
</style>
<main><h1>Rotary G-code inspection</h1>
<p><strong>DIAGNOSTIC ONLY — NOT EXECUTABLE.</strong> Reconstructed from emitted physical XYZA/E records. No collision or planner qualification.</p>
<div class="panel controls">
<label>Frame <select id="frame"><option value="material">Material (derotated)</option><option value="machine">Machine XYZ</option></select></label>
<label>Layer <select id="layer"><option value="0">All</option></select></label>
<label><input type="checkbox" id="travel"> Show travels</label>
<label>Orbit <input id="orbit" type="range" min="0" max="360" value="35"></label>
<label>Elevation <input id="elev" type="range" min="-80" max="80" value="18"></label>
</div><div class="panel"><canvas id="canvas" width="1100" height="630" aria-label="Reconstructed physical rotary G-code paths"></canvas>
<div class="controls"><button id="play">Play</button><label>Move <input id="step" type="range" min="0" value="0"></label><span id="position"></span></div>
<small>Colored lines: deposition by layer. Gray dashed: travel. Black marker: selected endpoint. Line thickness is illustrative, not a solid bead simulation.</small></div>
<div class="panel" id="stats"></div></main>
<script>
const packed=__DATA__;
function unpack(text,Type){const raw=atob(text),bytes=new Uint8Array(raw.length);for(let i=0;i<raw.length;i++)bytes[i]=raw.charCodeAt(i);return new Type(bytes.buffer)}
const d={...packed,material:unpack(packed.material,Float32Array),machine:unpack(packed.machine,Float32Array),layers:unpack(packed.layers,Uint8Array),kinds:unpack(packed.kinds,Uint8Array),drawMaterial:unpack(packed.draw_material,Float32Array),drawEnds:unpack(packed.draw_ends,Uint32Array),extrusion:unpack(packed.extrusion,Float32Array),feeds:unpack(packed.feeds,Float32Array)};
const el=id=>document.getElementById(id);
const ctx=el('canvas').getContext('2d');
const N=d.kinds.length;
const DN=d.drawMaterial.length/3;
for(let i=1;i<=d.summary.layers;i++){const o=document.createElement('option');o.value=i;o.textContent=i;el('layer').append(o)}
el('step').max=N-1;el('step').value=N-1;
const colors=['#0e7490','#db2777','#65a30d','#c2410c','#7c3aed','#0369a1'];
const kind={start:0,travel:1,print:2,retract:3,prime:4};
let timer=null;
let viewKey=null;
const screenX=new Float64Array(Math.max(DN,N)), screenY=new Float64Array(Math.max(DN,N));
function project(show){
 const key=[el('frame').value,el('orbit').value,el('elev').value,show].join(':');
 if(key===viewKey)return;
 viewKey=key;
 const material=el('frame').value==='material',points=material?d.drawMaterial:d.machine,stride=material?3:4;
 const a=Number(el('orbit').value)*Math.PI/180, b=Number(el('elev').value)*Math.PI/180;
 const w=ctx.canvas.width,h=ctx.canvas.height;
 const ca=Math.cos(a),sa=Math.sin(a),cb=Math.cos(b),sb=Math.sin(b);
 let xmin=Infinity,xmax=-Infinity,ymin=Infinity,ymax=-Infinity;
 const count=material?DN:N;
 const include=i=>d.kinds[i]===kind.print||show;
 const visit=(i,keep)=>{
   const x=points[i*stride],y=points[i*stride+1],z=points[i*stride+2];
   const px=x*cb-(y*ca-z*sa)*sb, py=y*sa+z*ca;
   screenX[i]=px;screenY[i]=py;
   if(keep){xmin=Math.min(xmin,px);xmax=Math.max(xmax,px);ymin=Math.min(ymin,py);ymax=Math.max(ymax,py)}
 };
 if(material){
   visit(0,false);
   let begin=0;
   for(let move=1;move<N;move++){
     const end=d.drawEnds[move],keep=include(move);
     for(let i=begin+1;i<=end;i++)visit(i,keep);
     begin=end;
   }
 }else{
   for(let i=0;i<count;i++)visit(i,include(i));
 }
 const scale=Math.min((w-100)/Math.max(1,xmax-xmin),(h-80)/Math.max(1,ymax-ymin));
 const centerX=(xmin+xmax)/2,centerY=(ymin+ymax)/2;
 for(let i=0;i<count;i++){
   screenX[i]=w/2+(screenX[i]-centerX)*scale;
   screenY[i]=h/2-(screenY[i]-centerY)*scale;
 }
}
function draw(){
 const limit=Number(el('step').value),layer=Number(el('layer').value),show=el('travel').checked;
 const materialFrame=el('frame').value==='material';
 project(show);
 const w=ctx.canvas.width,h=ctx.canvas.height;
 ctx.clearRect(0,0,w,h);
 const segment=i=>{
   ctx.moveTo(screenX[i-1],screenY[i-1]);ctx.lineTo(screenX[i],screenY[i]);
 };
 const drawMove=i=>{
   if(materialFrame){for(let j=d.drawEnds[i-1]+1;j<=d.drawEnds[i];j++)segment(j)}
   else segment(i);
 };
 if(show){
   ctx.strokeStyle='#94a3b8';ctx.lineWidth=1;ctx.setLineDash([4,5]);ctx.beginPath();
   for(let i=1;i<=limit;i++){
     if(d.kinds[i]===kind.travel&&(!layer||d.layers[i]===layer))drawMove(i);
   }
   ctx.stroke();
 }
 ctx.lineWidth=2;ctx.setLineDash([]);
 let currentLayer=0;
 for(let i=1;i<=limit;i++){
   const l=d.layers[i];
   if(d.kinds[i]!==kind.print||(layer&&l!==layer))continue;
   if(l!==currentLayer){
     if(currentLayer)ctx.stroke();
     currentLayer=l;ctx.strokeStyle=colors[(l-1)%colors.length];ctx.beginPath();
   }
   drawMove(i);
 }
 if(currentLayer)ctx.stroke();
 ctx.fillStyle='#182432';
 if(show||d.kinds[limit]===kind.print){
   const endpoint=materialFrame?d.drawEnds[limit]:limit;
   ctx.beginPath();ctx.arc(screenX[endpoint],screenY[endpoint],4,0,2*Math.PI);ctx.fill();
 }
 const m=4*limit;
 el('position').textContent='Move '+(limit+1)+' / '+N+' · '+['start','travel','print','retract','prime'][d.kinds[limit]]+' · L'+d.layers[limit]+' · X '+d.machine[m]+' Y '+d.machine[m+1]+' Z '+d.machine[m+2]+' A '+d.machine[m+3]+' E '+d.extrusion[limit]+' F '+d.feeds[limit];
}
let pending=false;
function scheduleDraw(){
 if(pending)return;
 pending=true;
 requestAnimationFrame(()=>{pending=false;draw()});
}
for(const id of ['frame','layer','travel','orbit','elev','step'])el(id).addEventListener('input',scheduleDraw);
el('play').onclick=()=>{
 if(timer){clearInterval(timer);timer=null;el('play').textContent='Play';return}
 if(Number(el('step').value)>=N-1)el('step').value=0;
 el('play').textContent='Pause';
 timer=setInterval(()=>{el('step').value=Math.min(N-1,Number(el('step').value)+Math.max(1,Math.floor(N/250)));scheduleDraw();if(Number(el('step').value)>=N-1){clearInterval(timer);timer=null;el('play').textContent='Play'}},40)
};
const s=d.summary;
const minutes=seconds=>(seconds/60).toFixed(1)+' min';
el('stats').textContent='Layers: '+s.layers+' | Moves: '+s.moves+' | Deposition filament: '+s.filament_mm+' mm | '+(s.surface_length_mm == null ? 'Chord estimate '+s.chord_length_mm : 'Surface length '+s.surface_length_mm)+' mm\nXYZ range: '+s.xyz_min.map(v=>v.toFixed(3)).join(', ')+' → '+s.xyz_max.map(v=>v.toFixed(3)).join(', ')+' mm\nA range: '+s.a_min.toFixed(3)+' → '+s.a_max.toFixed(3)+'° (unwrapped)';
el('stats').textContent+='\nFeed-only time: '+minutes(s.timing.seconds)+' · deposition '+minutes(s.timing.deposition_seconds)+' · Z travel '+minutes(s.timing.z_travel_seconds)+' · XY travel '+minutes(s.timing.xy_travel_seconds)+' · rotary travel '+minutes(s.timing.a_travel_seconds)+' · retract/prime '+minutes(s.timing.retract_prime_seconds);
el('stats').textContent+='\nZ travel: '+s.timing.z_travel_mm.toFixed(1)+' mm · '+s.timing.z_lifts+' lifts · largest '+s.timing.largest_lift_mm.toFixed(2)+' mm';
draw();
</script></html>"""
