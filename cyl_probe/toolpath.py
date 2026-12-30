"""Offline narrow-scope rotary grid compiler. Never issues hardware commands.

All G-code records are commented out, including positioning/modal commands.
A numerical calibration is not authorization to print.
"""
from dataclasses import dataclass, replace
import json
import math
from pathlib import Path
import numpy as np
from .geometry import COLLAR, LENGTH, Model, unit

SCHEMA = "cylpath-v1"
MAX_POINTS = 500_000
# Five-point integration on the smooth side of each collar transition.
NODES, WEIGHTS = np.polynomial.legendre.leggauss(5)


def number(value, name, lo=None, hi=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name}: expected finite number")
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        raise ValueError(f"{name}: outside supported range")
    return float(value)


def read_object(path):
    with Path(path).open() as f:
        obj = json.load(f)
    if not isinstance(obj, dict):
        raise ValueError(f"{path}: expected JSON object")
    return obj


@dataclass(frozen=True)
class Job:
    start: float
    end: float
    r0: float
    r1: float
    layers: int
    height: float
    width: float
    speed: float
    paths: tuple
    layer_pattern: str = "all"
    anchor_ring_width: float = 0.0
    first_layer: str | None = None
    other_layers: str | None = None


def job_from_dict(doc):
    if doc.get("schema") != SCHEMA:
        raise ValueError("expected cylpath-v1 job")
    s, p, paths = doc["surface"], doc["print"], doc["paths"]
    start = number(s["s_start_mm"], "Axial start", 0, LENGTH)
    end = number(s["s_end_mm"], "Axial end", 0, LENGTH)
    if end <= start:
        raise ValueError("empty axial extent")
    layers = number(p["layers"], "layers", 1, 32)
    if not layers.is_integer():
        raise ValueError("layers must be integral")
    height = number(p["layer_height_mm"], "height", .05, 1)
    width = number(p["bead_width_mm"], "width", height, 3)
    has_layer_settings = "first_layer" in p or "other_layers" in p
    if has_layer_settings and "layer_pattern" in p:
        raise ValueError("use first_layer and other_layers or the legacy layer_pattern")
    first_layer = p.get("first_layer", "both") if has_layer_settings else None
    other_layers = p.get("other_layers", "both") if has_layer_settings else None
    if has_layer_settings and first_layer not in ("both", "theta_rings", "axial_lines"):
        raise ValueError("unsupported first layer")
    if has_layer_settings and other_layers not in ("alternate", "both"):
        raise ValueError("unsupported other layers")
    layer_pattern = p.get("layer_pattern", "all")
    if layer_pattern not in ("all", "alternate_theta_axial", "alternate_theta_full"):
        raise ValueError("unsupported layer pattern")
    anchor_ring_width = number(p.get("anchor_ring_width_mm", 0), "anchor ring width", 0)
    if anchor_ring_width * 2 > end-start:
        raise ValueError("anchor ring bands must not overlap")
    if not isinstance(paths, list) or not paths:
        raise ValueError("expected nonempty paths")
    cleaned, count = [], 0
    for path in paths:
        if not isinstance(path, list) or len(path) < 2:
            raise ValueError("expected paths of at least two [S, theta] points")
        pts = []
        for pair in path:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("expected [S, theta] point")
            point = (number(pair[0], "S", start-1e-6, end+1e-6),
                     number(pair[1], "material angle", -360_360, 360_360))
            point = (min(end, max(start, point[0])), point[1])
            if not pts or point != pts[-1]:
                pts.append(point)
            count += 1
            if count > MAX_POINTS:
                raise ValueError("point budget exceeded")
        if len(pts) >= 2:
            cleaned.append(tuple(pts))
    if not cleaned:
        raise ValueError("all paths degenerate")
    return Job(start, end, number(s["radius_start_mm"], "start radius", .1),
               number(s["radius_end_mm"], "end radius", .1), int(layers), height, width,
               number(p["print_speed_mm_s"], "surface speed", .1, 100), tuple(cleaned),
               layer_pattern, anchor_ring_width, first_layer, other_layers)


def layer_selection(layer, first_layer, other_layers):
    """Select the guide paths for a one-based layer number."""
    if layer == 1:
        return first_layer
    if other_layers == "both":
        return "both"
    if first_layer == "theta_rings":
        return "axial_lines" if layer % 2 == 0 else "theta_rings"
    # A first layer with both orientations starts the alternation with theta.
    return "theta_rings" if layer % 2 == 0 else "axial_lines"


def model_from_profile(profile):
    if profile.get("schema_version") != 1 or profile.get("status") != "diagnostic_only":
        raise ValueError("expected accepted diagnostic calibration (schema 1)")
    params = profile["parameters"]
    if not isinstance(params, list) or len(params) != 11:
        raise ValueError("invalid calibration parameters")
    p = np.array([number(x, "calibration parameter") for x in params])
    axial_direction = profile.get("axial_direction", 1)
    if type(axial_direction) is not int or axial_direction not in (-1, 1):
        raise ValueError("invalid calibration axial direction")
    reference_x = profile.get("shaft_reference_x_mm", profile.get("fixed_x_mm"))
    model = Model(number(reference_x, "shaft reference X"), p, axial_direction)
    if p[9] <= 0 or p[10] < 0 or model.radius(LENGTH-COLLAR) <= 0:
        raise ValueError("invalid fitted radius/taper")
    if np.max(np.abs(p[2:4])) > .2 or np.max(np.abs(p[7:9])) > .15:
        raise ValueError("axis outside supported small-skew model")
    return model


@dataclass(frozen=True)
class Limits:
    axes: tuple
    safe_z: float
    xyz_speed: float
    a_speed: float
    z_speed: float
    filament: float
    retract: float
    retract_speed: float
    initial_a: float


GRID_PATH_GROUPS = {
    "auto": ("all",),
    "axial_first": ("axial", "theta"),
    "theta_first": ("theta", "axial"),
}


@dataclass(frozen=True)
class Process:
    flow: float = 1.
    max_flow: float | None = None
    first_layer_speed: float | None = None
    first_layer_fan: float | None = None
    fan: float | None = None
    optimize_order: bool = False
    alternate_path_orientation: bool = False
    no_hop_under_mm: float = 8.0
    travel_margin: float | None = None
    a_travel_speed: float | None = None
    a_accel: float | None = None
    z_offset: float = 0.0
    first_layer_anchor_overtravel: float = 0.0
    cuff_anchor_distance: float | None = None
    first_layer_height: float | None = None
    first_layer_flow: float | None = None
    release_gap: float = 0.
    crown_tolerance: float = .01
    uniform_speed: bool = False
    spiral_cuffs: bool = False
    vase_pitch: float | None = None
    vase_length: float | None = None
    cuff_flow: float | None = None
    first_layer_cuff_flow: float | None = None
    axial_link_mm: float = 0.
    lock_cuff_seams: bool = False
    purge_cuff: bool = False
    grid_path_order: str = "auto"
    theta_spiral_orphans: str = "drop"

    def __post_init__(self):
        if not isinstance(self.grid_path_order,str) or self.grid_path_order not in GRID_PATH_GROUPS:
            raise ValueError("Invalid grid path order")
        if self.theta_spiral_orphans not in ("drop", "anchor"):
            raise ValueError("Theta spiral remnants must be set to drop or anchor")


def limits_from_dict(doc, *, scanner_clearance=None):
    axes = []
    for name in "xyza":
        pair = doc[name]
        if not isinstance(pair, list) or len(pair) != 2:
            raise ValueError(f"expected {name} minimum/maximum")
        lo, hi = [number(x, name) for x in pair]
        if hi <= lo:
            raise ValueError(f"invalid {name} limits")
        axes.append((lo, hi))
    clearance = (
        number(doc["safe_z_mm"], "safe_z_mm", *axes[2]) if scanner_clearance is None
        else number(scanner_clearance, "scanner clearance_z (within print Z limits)", *axes[2])
    )
    return Limits(tuple(axes), clearance,
                  number(doc["xyz_speed_mm_s"], "XYZ speed", .1, 200),
                  number(doc["a_speed_deg_s"], "A speed", .1, 360),
                  number(doc["z_speed_mm_s"], "Z speed", .1, 30),
                  number(doc["filament_diameter_mm"], "filament diameter", 1, 3),
                  number(doc["retract_mm"], "retract", 0, 5),
                  number(doc["retract_speed_mm_s"], "retract speed", .1, 50),
                  number(doc["initial_a_deg"], "initial A", *axes[3]))


class Crown:
    """Map each material azimuth to the physical A maximizing ring height.

    Material azimuth follows geometry.Model.point: positive phi rotates
    towards local b; positive shaft A brings that azimuth to the crown.
    Solve dz/dphi = 0 analytically, selecting the upper solution.
    """
    def __init__(self, model, z_offset=0.0):
        self.model = model
        self.z_offset = z_offset
        self.w = model.direction
        self.n = unit(np.array([0., 0., 1.]) - self.w[2]*self.w)
        self.b = np.cross(self.n, self.w)
        self.frame = model.frame
        self.origin = model.shaft_origin
        self.vertical = self.frame[2]
        self.machine_signs = np.array([model.axial_direction, 1, 1, model.axial_direction])
        self.radial_normal = tuple(map(float,self.n))
        self.radial_binormal = tuple(map(float,self.b))
        self.vertical_x, _, self.vertical_z = self.vertical.tolist()
        self.radius, self.taper = model.p[9:11].tolist()
        self.angular_interval = 90. if np.any(model.p[5:9]) else 360.

    def point(self, s, phi, h):
        phi_rad = math.radians(phi % 360)
        c, sn = math.cos(phi_rad), math.sin(phi_rad)
        nx,ny,nz = self.radial_normal
        bx,by,bz = self.radial_binormal
        vx,vy,vz = c*nx+sn*bx,c*ny+sn*by,c*nz+sn*bz
        # b.z is zero by basis construction. Include shaft pitch and
        # mandrel-axis tilt instead of assuming angle==motor coordinate.
        dc = self.vertical_z*(-sn*ny+c*by)
        ds = self.vertical_z*(-sn*nz+c*bz)
        rhs = -self.vertical_x*(-sn*nx+c*bx)
        amplitude = math.hypot(dc, ds)
        if amplitude <= abs(rhs):
            raise ValueError("upper crown not observable")
        phase = math.atan2(ds, dc)
        root = math.asin(rhs/amplitude)
        a1,a2 = root-phase,math.pi-root-phase
        # The axial contribution is identical at both roots and shaft y has
        # no vertical projection. Compare the two rotated transverse heights.
        z1 = vy*math.sin(a1)+vz*math.cos(a1)
        z2 = vy*math.sin(a2)+vz*math.cos(a2)
        a_deg = math.degrees(a2 if z2>z1 else a1)
        a_deg += 360*round((phi-a_deg)/360)
        t = s-COLLAR
        radius = self.radius-self.taper*max(0.,t)+h
        x,y,z = self.model.center + t*self.w + radius*np.array([vx,vy,vz])
        sa,ca = math.sin(math.radians(a_deg)),math.cos(math.radians(a_deg))
        xyz = self.origin + self.frame @ [x,ca*y-sa*z,sa*y+ca*z]
        shifted = np.array([xyz[0], xyz[1], xyz[2]+self.z_offset, a_deg])
        return shifted * self.machine_signs

    def material(self, xyza):
        """Inverse mapping of the recorded actual G-code endpoints."""
        canonical = np.asarray(xyza)[:, :4] * self.machine_signs
        xyz = self.model.unrotate(canonical) - self.model.center
        return np.column_stack((xyz @ self.w + COLLAR, xyz @ self.b, xyz @ self.n))


def surface_length(model, p, q, h):
    s0, a0 = p
    s1, a1 = q
    ds, da = s1-s0, math.radians(a1-a0)
    mid = (s0+s1)/2
    half = ds/2
    r = model.radius(mid+half*NODES-COLLAR)+h
    dr = -model.p[10]*ds if mid > COLLAR else 0
    return float(np.dot(WEIGHTS, np.sqrt(ds*ds+dr*dr+(r*da)**2)) / 2)


def split_collar(p, q):
    if (p[0]-COLLAR)*(q[0]-COLLAR) < 0:
        t = (COLLAR-p[0])/(q[0]-p[0])
        return [(COLLAR, p[1]+t*(q[1]-p[1])), q]
    return [q]


def subdivide(crown, p, q, h, bead_h, start=None, *, rotary_radius=None,
              tolerance=.01):
    """Split at the collar and refine for interpolation and Klipper limits."""
    v0 = crown.point(*p,h) if start is None else start
    for end in split_collar(p, q):
        # Sampling only endpoints and midpoint can miss *all* runout on
        # an even number of turns. Seed angular intervals before refinement.
        count = max(1, math.ceil(abs(end[1]-p[1])/crown.angular_interval))
        origin = p
        for i in range(1,count+1):
            target = end if i == count else tuple(
                a+(b-a)*i/count for a,b in zip(origin,end))
            v1 = crown.point(*target,h)
            yield from _refine(crown,p,target,h,bead_h,0,v0,v1,rotary_radius,tolerance)
            p,v0 = target,v1


def _refine(crown, p, q, h, bead_h, depth, v0, v1, rotary_radius,tolerance):
    length = surface_length(crown.model,p,q,bead_h)
    outside_envelope = False
    if rotary_radius is not None:
        # Match the running scanner's CYL_G1 guard using emitted coordinates.
        start, end = np.round(v0,6), np.round(v1,6)
        envelope = (math.dist(start[:3],end[:3])
                    + rotary_radius*math.radians(abs(end[3]-start[3])))
        outside_envelope = length > envelope + max(.05,envelope*.001) - .0001
    midpoint = tuple((a+b)/2 for a,b in zip(p,q))
    vm = crown.point(*midpoint,h)
    error = np.abs(vm-(v0+v1)/2)
    # Linear machine interpolation gives constant dS/dt and dA/dt, but a
    # changing radius changes material speed and E per mm within the move.
    # On each side of the collar the metric is monotone along this segment.
    varying_rate = False
    if p[0] != q[0] and p[1] != q[1] and max(p[0],q[0]) > COLLAR:
        ds = q[0]-p[0]
        da = math.radians(q[1]-p[1])
        for s in (p[0],q[0]):
            r = crown.radius-crown.taper*(s-COLLAR)+bead_h
            local = math.hypot(ds,crown.taper*ds,r*da)
            if abs(local-length) > .005*length:
                varying_rate = True
                break
    if outside_envelope or varying_rate or np.max(error[:3]) > tolerance or error[3] > .02:
        if depth >= 12:
            if outside_envelope:
                raise ValueError("Cannot fit deposition within Klipper’s rotary envelope")
            raise ValueError("cannot meet transform interpolation tolerance")
        yield from _refine(crown,p,midpoint,h,bead_h,depth+1,v0,vm,rotary_radius,tolerance)
        yield from _refine(crown,midpoint,q,h,bead_h,depth+1,vm,v1,rotary_radius,tolerance)
    else:
        yield v1, length


def design_radius_error(job, model):
    stations = [job.start, job.end]
    if job.start < COLLAR < job.end:
        stations.append(COLLAR)
    errors = []
    for s in stations:
        design = job.r0+(job.r1-job.r0)*(s-job.start)/(job.end-job.start)
        errors.append(abs(design-model.radius(s-COLLAR)))
    return max(errors)


def check_design(job, model, radius_tolerance):
    tol = number(radius_tolerance,"radius tolerance",0,5)
    error = design_radius_error(job, model)
    if error>tol:
        raise ValueError(
            f"At {job.start:.2f}–{job.end:.2f} mm from the large end, the design differs "
            f"from the measured radius by up to {error:.2f} mm (limit {tol:.2f} mm). "
            "Check the axial placement and design radii.")


def fit_design_placement(job, model, radius_tolerance=1.):
    """If necessary, translate a straight frustum to fit the measured taper."""
    length = job.end-job.start
    if design_radius_error(job,model)<=radius_tolerance or length>LENGTH-COLLAR or model.p[10]<=0:
        return job
    radius, slope = model.p[9:11]
    from_start = COLLAR+(radius-job.r0)/slope
    from_end = COLLAR+(radius-job.r1)/slope-length
    # Equal and opposite endpoint errors minimize the worst radius mismatch.
    start = float(np.clip((from_start+from_end)/2,COLLAR,LENGTH-length))
    if design_radius_error(replace(job,start=start,end=start+length),model)>radius_tolerance:
        return job
    offset = start-job.start
    return replace(job,start=start,end=start+length,
                   paths=tuple(tuple((s+offset,a) for s,a in path) for path in job.paths))


def _slice_parameters(job, model, limits, process, radius_tolerance,
                      z_offset, anchor_overtravel, cuff_anchor_distance,
                      a_travel_speed, source_name, profile_fingerprint):
    return {
        "schema": "cyl-probe-slice-parameters-v1",
        "source_name": source_name,
        "design": {
            "axial_start_mm": job.start,
            "axial_end_mm": job.end,
            "radius_start_mm": job.r0,
            "radius_end_mm": job.r1,
            "layers": job.layers,
            "layer_height_mm": job.height,
            "bead_width_mm": job.width,
            "surface_speed_mm_s": job.speed,
            "layer_pattern": job.layer_pattern,
            "first_layer": job.first_layer,
            "other_layers": job.other_layers,
            "anchor_ring_width_mm": job.anchor_ring_width,
            "path_count": len(job.paths),
            "point_count": sum(len(path) for path in job.paths),
        },
        "process": {
            "flow_ratio": process.flow,
            "first_layer_flow_ratio": process.first_layer_flow,
            "cuff_flow_ratio": process.cuff_flow,
            "first_layer_cuff_flow_ratio": process.first_layer_cuff_flow,
            "axial_link_mm": process.axial_link_mm,
            "lock_cuff_seams": process.lock_cuff_seams,
            "purge_cuff": process.purge_cuff,
            "first_layer_height_mm": process.first_layer_height,
            "release_gap_mm": process.release_gap,
            "crown_tolerance_mm": process.crown_tolerance,
            "uniform_speed": process.uniform_speed,
            "spiral_cuffs": process.spiral_cuffs,
            "vase_pitch_mm": process.vase_pitch,
            "vase_length_mm": process.vase_length,
            "max_flow_mm3_s": process.max_flow,
            "first_layer_speed_mm_s": process.first_layer_speed or job.speed,
            "first_layer_fan_percent": process.first_layer_fan,
            "fan_percent": process.fan,
            "optimize_order": process.optimize_order,
            "grid_path_order": process.grid_path_order,
            "theta_spiral_orphans": process.theta_spiral_orphans,
            "alternate_path_orientation": process.alternate_path_orientation,
            "no_hop_under_mm": process.no_hop_under_mm,
            "travel_margin_mm": process.travel_margin,
            "a_travel_speed_deg_s": a_travel_speed,
            "a_accel_deg_s2": process.a_accel,
            "z_offset_mm": z_offset,
            "first_layer_anchor_overtravel_deg": anchor_overtravel,
            "cuff_anchor_distance_mm": cuff_anchor_distance,
        },
        "machine_limits": {
            "axis_bounds": {
                name: list(bounds) for name, bounds in zip("XYZA", limits.axes)
            },
            "safe_z_mm": limits.safe_z,
            "xyz_speed_mm_s": limits.xyz_speed,
            "a_speed_deg_s": limits.a_speed,
            "z_speed_mm_s": limits.z_speed,
            "filament_diameter_mm": limits.filament,
            "retract_mm": limits.retract,
            "retract_speed_mm_s": limits.retract_speed,
            "initial_a_deg": limits.initial_a,
            "radius_tolerance_mm": radius_tolerance,
        },
        "calibration": {
            "profile_sha256": profile_fingerprint,
            "shaft_reference_x_mm": model.x,
            "axial_direction": model.axial_direction,
            "fit_parameter_order": [
                "shaft_y_mm", "shaft_z_mm", "shaft_yaw_slope", "shaft_pitch_slope",
                "transition_axial_mm", "transition_binormal_mm", "transition_normal_mm",
                "mandrel_tilt_binormal", "mandrel_tilt_normal", "radius_mm",
                "taper_slope",
            ],
            "fit_parameters": model.p.tolist(),
        },
    }


def vase_job(job, pitch, length=None):
    """One helical wall across the design extent, with no end rings."""
    pitch = number(pitch,"vase pitch",.05,LENGTH)
    if length is not None:
        span = job.end-job.start
        length = number(length,"vase length",job.width,span+1e-8)
        length = min(length,span)
        job = replace(job,start=job.end-length,r0=job.r1+(job.r0-job.r1)*length/span)
    first,last = job.start+job.width/2,job.end-job.width/2
    if last-first < pitch:
        raise ValueError("Vase pitch must allow at least one turn inside the bead edges")
    turns = (last-first)/pitch
    path = ((first,0.),(last,turns*360.))
    return replace(job,layers=1,paths=(path,),anchor_ring_width=0.,
                   layer_pattern="all",first_layer=None,other_layers=None)


def compile_job(job, model, limits, radius_tolerance=1.0, *, process=Process(),
                source_name=None, rotary_radius=None, offset_clearance=True):
    """Return commented G-code. All numeric limits are user declarations,
    and no check here qualifies the actual machine/supports/homing."""
    check_design(job, model, radius_tolerance)
    if rotary_radius is not None:
        rotary_radius = number(rotary_radius, "Klipper rotary radius", .01)
    z_offset = number(process.z_offset, "Z offset", -10, 10)
    anchor_overtravel = number(
        process.first_layer_anchor_overtravel, "first-layer anchor overtravel", 0, 90)
    for key in ("spiral_cuffs","uniform_speed","lock_cuff_seams","purge_cuff"):
        if type(getattr(process,key)) is not bool:
            raise ValueError(f"{key} must be true or false")
    if process.vase_pitch is not None:
        if (process.spiral_cuffs or anchor_overtravel or process.alternate_path_orientation
                or process.axial_link_mm):
            raise ValueError("Single-wall vase mode requires no cuffs, overtravel, alternation or axial links")
        job = vase_job(job,process.vase_pitch,process.vase_length)
        room = max(limits.axes[3][1]-limits.initial_a,limits.initial_a-limits.axes[3][0])
        if job.paths[0][-1][1] > room+360.:
            raise ValueError("Helix exceeds the A range from the indexed start. "
                             "Reduce vase length or increase pitch. "
                             "Pitch wider than the bead leaves openings.")
    elif process.vase_length is not None:
        raise ValueError("Vase length requires a vase pitch")
    if process.spiral_cuffs and (job.anchor_ring_width < 2*job.width or anchor_overtravel):
        raise ValueError("Spiral cuffs require bands at least two beads wide and zero overtravel")
    first_height = number(job.height if process.first_layer_height is None
                          else process.first_layer_height,"first layer height",.05,min(1.,job.width))
    first_flow = number(process.flow if process.first_layer_flow is None
                        else process.first_layer_flow,"first layer flow ratio",.01,2.)
    grid_flow = number(process.flow,"grid flow ratio",.01,2.)
    cuff_flow = number(grid_flow if process.cuff_flow is None else process.cuff_flow,
                       "cuff flow ratio",.01,2.)
    first_cuff_flow = process.first_layer_cuff_flow
    if first_cuff_flow is None:
        first_cuff_flow = first_flow if process.cuff_flow is None else cuff_flow
    first_cuff_flow = number(first_cuff_flow,"first layer cuff flow ratio",.01,2.)
    link_limit = number(process.axial_link_mm,"axial link length",0,20)
    gap = number(process.release_gap,"release gap",0,.3)
    tolerance = number(process.crown_tolerance,"crown tolerance",.002,.02)
    process = replace(process,first_layer_height=first_height,first_layer_flow=first_flow,
                      cuff_flow=cuff_flow,first_layer_cuff_flow=first_cuff_flow)
    build_height = gap+first_height+(job.layers-1)*job.height
    if process.cuff_anchor_distance is None:
        cuff_anchor_distance = min(job.width, job.anchor_ring_width) if job.anchor_ring_width else 0.
    else:
        cuff_anchor_distance = number(
            process.cuff_anchor_distance, "cuff anchoring distance", 0)
    if cuff_anchor_distance and not job.anchor_ring_width:
        raise ValueError("cuff anchoring distance requires anchor-ring bands")
    if cuff_anchor_distance > job.anchor_ring_width:
        raise ValueError("cuff anchoring distance cannot exceed anchor-ring width")
    a_travel_speed = number(
        limits.a_speed if process.a_travel_speed is None else process.a_travel_speed,
        "A travel speed", .1, 600)
    if process.a_accel is not None:
        number(process.a_accel,"A acceleration",.1,100_000)
    clearance_setting = "safe_z_mm plus job z_offset" if offset_clearance else "scanner clearance_z"
    if offset_clearance:
        limits = replace(limits, safe_z=limits.safe_z+z_offset)
    if not limits.axes[2][0] <= limits.safe_z <= limits.axes[2][1]:
        raise ValueError(f"{clearance_setting} gives Z{limits.safe_z:.3f}, outside declared Z limits")
    crown = Crown(model,z_offset)
    # Conservative bound over entire mandrel rotation + planned thickness.
    # Even this does not bound chuck, brackets or nozzle body collisions.
    swept = max(
        float(model.shaft_origin[2] + (model.center+t*model.direction)[0]*model.frame[2,0]
              + np.linalg.norm((model.center+t*model.direction)[1:])
              + model.radius(t)+build_height)
        for t in (-COLLAR,0,LENGTH-COLLAR)
    )
    swept += z_offset if offset_clearance else max(0., z_offset)
    if limits.safe_z < swept+1:
        raise ValueError(f"The clearance Z{limits.safe_z:.3f} is below Z{swept+1:.3f}, "
                         "the modeled swept envelope plus 1 mm. "
                         f"Review {clearance_setting} and the print route.")
    from .toolpath_preview import fingerprint
    from .travel import MandrelSweep, order_paths
    sweep = MandrelSweep(crown,build_height)
    metadata = _slice_parameters(
        job, model, limits, process, radius_tolerance, z_offset,
        anchor_overtravel, cuff_anchor_distance, a_travel_speed, source_name,
        fingerprint(model))
    metadata_line = ("; cyl-probe-slice-parameters-v1="
                     + json.dumps(metadata, separators=(",", ":"),
                                  sort_keys=True, allow_nan=False))
    lines = ["; CYL-PROBE DRY-RUN v1 — NON-EXECUTABLE",
             f"; profile-sha256={fingerprint(model)}",
             "; Every motion is commented out; no hardware commissioning or authorization.",
             metadata_line,
             ";DRY G90", ";DRY M83"]
    area = math.pi*(limits.filament/2)**2
    prev = None

    def emit(v, e, f, layer, kind, surface_distance=None, role=None):
        nonlocal prev
        if not np.isfinite(v).all() or not math.isfinite(e+f) or f <= 0:
            raise ValueError("nonfinite/invalid move")
        for value,(lo,hi),name in zip(v,limits.axes,"XYZA"):
            if not lo <= value <= hi:
                raise ValueError(f"{name} endpoint {value:.5f} outside declared limits")
        # The output stores six decimal places. Compare and retain those exact
        # coordinates so tiny moves cannot become zero-length G-code records.
        emitted_v = np.round(v, 6)
        if (prev is not None and kind in ("print", "travel")
                and np.array_equal(emitted_v, np.round(prev, 6))):
            prev = v.copy()
            return
        marker = f" ; layer={layer} kind={kind}"
        if surface_distance is not None:
            marker += f" surface_mm={surface_distance:.9f}"
        if role:
            marker += f" role={role}"
        lines.append(";DRY G1 "+" ".join(f"{k}{x:.6f}" for k,x in zip("XYZA",emitted_v))
                     +f" E{e:.7f} F{f:.10f}"+marker)
        prev = v.copy()

    def travel(v,layer):
        # Travel segments have either XYZ-only or A-only motion, never
        # simultaneously at low height. No guessed G-code start macros.
        if prev is None:
            emit(v,0,60*limits.xyz_speed,layer,"start")
            return
        xyz = float(np.linalg.norm(v[:3]-prev[:3]))
        da = abs(v[3]-prev[3])
        if xyz < 1e-8 and da < 1e-8:
            return
        if xyz > 1e-8 and da > 1e-8:
            raise ValueError("internal error: mixed travel")
        f = 60*(a_travel_speed if da > 1e-8 else
                 limits.z_speed if abs(v[2]-prev[2]) > 1e-8 else limits.xyz_speed)
        emit(v,0,f,layer,"travel")

    printed_path = False
    previous_material_end = None
    def classify_path(path):
        s_values = [point[0] for point in path]
        a_values = [point[1] for point in path]
        s_span = max(s_values)-min(s_values)
        a_span = max(a_values)-min(a_values)
        # Classify by which normalized coordinate span is smaller. Exported
        # guide lines can have slight numeric drift and are not always exactly
        # constant in S or angle.
        s_fraction = s_span/max(job.end-job.start,1e-9)
        a_fraction = a_span/360.
        return "theta" if s_fraction <= a_fraction else "axial"

    classified = [(path,classify_path(path)) for path in job.paths]

    a_min,a_max = limits.axes[3]

    def turn_bounds(low, high, window_min, window_max):
        return (math.ceil((window_min-low)/360.-1e-10),
                math.floor((window_max-high)/360.+1e-10))

    def bounded_orientation(path, cursor, axial, mirror_winding=False):
        """Keep equivalent unwrapped paths inside the declared A window.

        A path can be shifted by whole revolutions without changing its
        physical points. Reversing its point order also preserves the
        deposited centerline, and lets repeated circumferential strokes
        alternate direction instead of walking the absolute A coordinate
        hundreds of thousands of degrees from its start.
        """
        reference = cursor[3] if cursor is not None else limits.initial_a
        angles = [float(crown.point(*point,nozzle_h)[3]) for point in path]
        low,high = min(angles),max(angles)
        alternate = path[::-1]
        alternate_angles = angles[::-1]
        if mirror_winding:
            # A cuff can wind either way around the seam while preserving
            # its outer-to-inner axial order and start jog.
            seam = path[0][1]
            alternate = tuple((s, 2*seam-theta) for s,theta in path)
            alternate_angles = [float(crown.point(*point,nozzle_h)[3]) for point in alternate]
        candidates = []
        fits = False
        for alternate_index,(selected,selected_angles) in enumerate(
                ((path,angles),(alternate,alternate_angles))):
            path_low,path_high = min(selected_angles),max(selected_angles)
            k_low,k_high = turn_bounds(path_low,path_high,a_min,a_max)
            if k_low > k_high:
                continue
            fits = True
            start_a = selected_angles[0]
            nearest = int(round((reference-start_a)/360.))
            turns = min(k_high,max(k_low,nearest))
            offset = 360.*turns
            start = start_a+offset
            rotation = abs(start-reference)
            if rotation > 360.+1e-6:
                continue
            # Prefer a compact coordinate range on a tie.
            half_window = max(720.,(path_high-path_low)/2+360.)
            outside_compact_range = max(abs(path_low+offset-limits.initial_a),
                                        abs(path_high+offset-limits.initial_a)) > half_window
            # Compare repositioning costs before preferring a compact range
            # and then the input direction.
            # Score the same *unwrapped* endpoint we will actually emit.
            # The prior path may have ended many turns from source theta.
            s,phi = selected[0]
            material_start = (s,phi+model.axial_direction*offset)
            link = False
            if axial and previous_axial_direction and link_limit:
                last_s,last_phi = previous_material_end
                angle = abs(material_start[1]-last_phi)
                arc = math.radians(angle)*(model.radius(s-COLLAR)+nozzle_h)
                link = (abs(s-last_s)<=1e-7 and angle<=180. and arc<=link_limit
                        and previous_axial_direction*(selected[-1][0]-s)<0.)
            if process.optimize_order and cursor is not None:
                target = crown.point(*selected[0],nozzle_h)
                target[3] = start
                travel_distance = (surface_length(
                    model,previous_material_end,material_start,nozzle_h)
                    if previous_material_end is not None else math.inf)
                if travel_distance < process.no_hop_under_mm:
                    clearance = float(cursor[2])
                elif previous_material_end is not None and process.travel_margin is not None:
                    clearance = sweep.travel_z(
                        cursor,target,limits.safe_z,process.travel_margin)
                else:
                    clearance = limits.safe_z
                score = (math.dist(cursor[:2],target[:2])/limits.xyz_speed
                         +rotation/a_travel_speed
                         +(abs(clearance-cursor[2])+abs(clearance-target[2]))/limits.z_speed)
            else:
                score = rotation
            candidates.append((not link,score,outside_compact_range,alternate_index,turns))
        if not fits:
            raise ValueError(
                f"A endpoint path span {high-low:.3f}° cannot fit declared limits "
                f"[{a_min:.3f}, {a_max:.3f}]")
        if not candidates:
            raise ValueError(
                "A travel to the next path would exceed one revolution within the "
                "declared limits. The path needs a different A starting coordinate or range.")
        disconnected,_,_,alternate_index,turns = min(candidates)
        selected = alternate if alternate_index else path
        return selected,model.axial_direction*360.*turns,not disconnected

    def make_anchor_band(start, end, layer, overtravel, *, narrow_end=False):
        if job.anchor_ring_width <= 0:
            return ()
        lo, hi = start, end
        edge = min(job.width * .5, (hi-lo) * .5)
        first, last = lo + edge, hi - edge
        layer_shift = 0 if process.lock_cuff_seams else layer-1
        if process.spiral_cuffs:
            # Rounded bead area divided by height is the nominal pitch
            # for a solid band. Use whole turns to keep the ends in phase.
            pitch = job.width-height*(1.-math.pi/4.)
            turns = math.ceil((last-first)/pitch)
            seam = layer_shift*math.degrees(job.width/model.radius((lo+hi)/2-COLLAR))
            outer,inner = (last,first) if narrow_end else (first,last)
            step = (inner-outer)/turns
            jog_angle = math.degrees(job.width/(model.radius(outer-COLLAR)+bead_h))
            advance = step*jog_angle/360.
            # The jog tip meets the second turn at the same material angle.
            return [((outer,seam), (outer+step+advance,seam+jog_angle),
                     (outer+2*advance,seam+2*jog_angle), (inner,seam+360.*turns))]
        spacing = job.width * .8
        count = max(1, math.ceil(max(0.0, last-first) / spacing) + 1)
        stations = ([.5 * (first+last)] if count == 1 else
                    [first + (last-first) * index/(count-1) for index in range(count)])
        # Separate adjacent starts by two bead widths along the circumference.
        # Offset successive layers too, so any stop/start marks don't stack.
        seam_pitch = math.degrees(2 * job.width / model.radius((lo+hi)/2-COLLAR))
        paths = []
        for index, station in enumerate(stations):
            seam = (index + layer_shift/2) * seam_pitch
            if a_max-a_min < 720.+overtravel:
                first_a = crown.point(station,seam,nozzle_h)[3]
                last_a = crown.point(station,seam+360.+overtravel,nozzle_h)[3]
                low, high = sorted((first_a,last_a))
                first_turn, last_turn = turn_bounds(low, high, a_min, a_max)
                if first_turn > last_turn:
                    seam = 0.
            paths.append(((station, seam), (station, seam+360.0+overtravel)))
        return paths

    def overtravel_ring(path, degrees):
        if len(path) < 2:
            return path,False
        turn = path[-1][1]-path[0][1]
        if (not math.isclose(abs(turn),360.,rel_tol=0.,abs_tol=1e-7)
                or abs(path[-1][0]-path[0][0])>1e-4
                or any((b[1]-a[1])*turn < -1e-8
                       for a,b in zip(path,path[1:]))):
            return path,False
        if degrees <= 0:
            return path,True
        direction = math.copysign(1.,turn)
        target_angle = path[0][1]+direction*degrees
        prefix = []
        for first,second in zip(path,path[1:]):
            progress = direction*(second[1]-path[0][1])
            if progress < degrees-1e-10:
                prefix.append(second)
                continue
            fraction = (target_angle-first[1])/(second[1]-first[1])
            prefix.append((first[0]+fraction*(second[0]-first[0]),target_angle))
            break
        if not prefix:
            raise ValueError("could not extend first-layer theta loop")
        repeated = tuple((s,a+turn) for s,a in prefix)
        return path+repeated,True

    def merge_collinear_points(path):
        """Keep path corners while dropping redundant points on one segment."""
        result = []
        for point in path:
            result.append(point)
            while len(result) >= 3:
                a,b,c = result[-3:]
                ab = (b[0]-a[0],b[1]-a[1])
                bc = (c[0]-b[0],c[1]-b[1])
                cross = ab[0]*bc[1]-ab[1]*bc[0]
                scale = max(1.,math.hypot(*ab)*math.hypot(*bc))
                if abs(cross) > 1e-10*scale or ab[0]*bc[0]+ab[1]*bc[1] < 0.:
                    break
                result.pop(-2)
        return tuple(result)

    def clip_path_to_cuff_edges(path, overlap):
        """Clip a centerline at the inner cuff edges and optional overlap.

        The cuff bands occupy [start, start+width] and [end-width, end].
        Axial paths may reach into each band by their configured overlap.
        Other body paths stop half a bead width before the inner cuff edge.
        Segment interpolation preserves angled entry points.
        """
        if not job.anchor_ring_width:
            return (path,)
        low = job.start + job.anchor_ring_width - overlap
        high = job.end - job.anchor_ring_width + overlap
        if low > high:
            return ()
        pieces = []
        current = []

        def finish():
            nonlocal current
            if len(current) >= 2 and current[0] != current[-1]:
                pieces.append(tuple(current))
            current = []

        def append_segment(first, last):
            if current and max(abs(current[-1][i]-first[i]) for i in (0, 1)) <= 1e-9:
                if max(abs(current[-1][i]-last[i]) for i in (0, 1)) > 1e-12:
                    current.append(last)
            else:
                finish()
                current.extend((first, last))

        for first, last in zip(path, path[1:]):
            delta = last[0]-first[0]
            if abs(delta) <= 1e-12:
                if low-1e-9 <= first[0] <= high+1e-9:
                    append_segment(first, last)
                else:
                    finish()
                continue
            t_low = (low-first[0])/delta
            t_high = (high-first[0])/delta
            t0 = max(0., min(t_low, t_high))
            t1 = min(1., max(t_low, t_high))
            if t0 <= t1+1e-12:
                def interpolate(t):
                    return (first[0]+t*delta, first[1]+t*(last[1]-first[1]))
                append_segment(interpolate(t0), interpolate(t1))
            else:
                finish()
            if t1 < 1.-1e-12:
                finish()
        finish()
        return tuple(pieces)

    def anchor_theta_spiral(piece, guard):
        """Extend each cuff-side endpoint diagonally into its own band."""
        depth = min(cuff_anchor_distance+guard,job.anchor_ring_width-guard)
        low = job.start+job.anchor_ring_width+guard
        high = job.end-job.anchor_ring_width-guard

        def extension(endpoint, neighbor, opposite):
            s,theta = endpoint
            if math.isclose(s,low,rel_tol=0.,abs_tol=1e-8):
                target = low-guard-depth
            elif math.isclose(s,high,rel_tol=0.,abs_tol=1e-8):
                target = high+guard+depth
            else:
                return ()
            angle = math.degrees(job.width/(model.radius(s-COLLAR)+bead_h))
            direction = theta-neighbor[1] or theta-opposite[1]
            return ((target,theta+math.copysign(angle,direction)),)

        return (extension(piece[0],piece[1],piece[-1])+piece
                +extension(piece[-1],piece[-2],piece[0]))

    def emit_segments(moves, layer, uniform):
        if uniform:
            if not isinstance(moves,list):
                moves = list(moves)
            speed = min((length/seconds for _,length,_,_,seconds,_ in moves),
                        default=surface_speed)
        for target,length,extrusion,distance,seconds,role in moves:
            if uniform:
                seconds = length/speed
            emit(target,extrusion,60*distance/seconds,layer,"print",length,role)

    # A series of linked axial strokes is one continuous run. Its tightest
    # A limit may be on the last short arc, well after the first axial line.
    pending_axial = []

    def emit_path(path, is_anchor, layer, nozzle_h, bead_h, axial=False, purge=False):
        nonlocal printed_path, previous_material_end, previous_axial_direction
        path_speed = min(surface_speed,20.) if purge else surface_speed
        bead_area = section*(band_flow if is_anchor else flow)
        if layer == 1 and not is_anchor:
            path,is_overtravel = overtravel_ring(path,anchor_overtravel)
        else:
            is_overtravel = False
        path = merge_collinear_points(path)
        cursor = pending_axial[-1][0] if pending_axial else prev
        path,shift,link = bounded_orientation(
            path,cursor,axial,mirror_winding=is_anchor and process.spiral_cuffs and not purge)
        if not link and pending_axial:
            emit_segments(pending_axial,layer,True)
            pending_axial.clear()
        path = [(s,a+shift) for s,a in path]
        previous_axial_direction = path[-1][0]-path[0][0] if axial else 0.
        if link:
            # Only the two adjacent axial strokes may share this short
            # constant-station arc. It uses grid flow and all normal limits.
            path[0] = (previous_material_end[0],path[0][1])
            path.insert(0,previous_material_end)
        start = crown.point(*path[0],nozzle_h)
        same_point = link or (not (is_anchor or is_overtravel) and
                      (process.optimize_order or process.travel_margin is not None)
                      and prev is not None and np.max(np.abs(prev-start))<=1e-8)
        if not same_point:
            clearance = limits.safe_z
            if prev is None:
                v = start.copy(); v[2] = clearance; v[3] = limits.initial_a
                travel(v,layer)
            else:
                travel_distance = (surface_length(
                    model,previous_material_end,path[0],nozzle_h)
                    if previous_material_end is not None else math.inf)
                if travel_distance < process.no_hop_under_mm:
                    clearance = float(prev[2])
                elif previous_material_end is not None and process.travel_margin is not None:
                    clearance = sweep.travel_z(prev,start,limits.safe_z,process.travel_margin)
                if limits.retract:
                    emit(prev,-limits.retract,60*limits.retract_speed,layer,"retract")
                v = prev.copy(); v[2] = clearance
                travel(v,layer)
            v = prev.copy(); v[3] = start[3]
            travel(v,layer)
            v = start.copy(); v[2] = clearance
            travel(v,layer); travel(start,layer)
            if limits.retract and printed_path:
                emit(prev,limits.retract,60*limits.retract_speed,layer,"prime")
        def segments():
            endpoint = start
            emitted = np.round(start if link else prev,6)
            for index,(p,q) in enumerate(zip(path,path[1:])):
                role = "cuff" if is_anchor else ("link" if link and index==0 else "grid")
                if purge:
                    role = "purge"
                for target,length in subdivide(
                        crown,p,q,nozzle_h,bead_h,endpoint,rotary_radius=rotary_radius,
                        tolerance=tolerance):
                    endpoint = target
                    if length <= 1e-10:
                        continue
                    # Match the coordinates Klipper actually parses.
                    rounded = np.round(target,6)
                    xyz = math.dist(rounded[:3],emitted[:3])
                    da = abs(rounded[3]-emitted[3])
                    dz = abs(rounded[2]-emitted[2])
                    if not xyz and not da:
                        continue
                    emitted = rounded
                    volume = length*bead_area
                    seconds = max(length/path_speed,xyz/limits.xyz_speed,da/limits.a_speed,
                                  dz/limits.z_speed,volume/process.max_flow if process.max_flow else 0.)
                    distance = xyz if xyz else max(da,round(volume/area,7))
                    if distance <= 1e-8:
                        raise ValueError("material segment maps to no machine motion")
                    yield target,length,volume/area,distance,seconds,role

        winding = path[-1][1]-path[0][1]
        uniform = process.uniform_speed or process.vase_pitch is not None or (
                abs(winding) > 360. + 1e-6 and all(
                    (q[1]-p[1])*winding >= 0. for p,q in zip(path,path[1:])))
        if axial and process.uniform_speed:
            pending_axial.extend(segments())
        else:
            emit_segments(segments(),layer,uniform)
        previous_material_end = path[-1]
        printed_path = True

    for layer in range(1, job.layers+1):
        surface_speed = ((process.first_layer_speed or job.speed)
                         if layer==1 else job.speed)
        fan = process.first_layer_fan if layer==1 and process.first_layer_fan is not None else process.fan
        if fan is not None:
            pwm = round(fan*255/100)
            lines.append(f";DRY M106 S{pwm} ; layer={layer}")
        height = first_height if layer==1 else job.height
        flow = first_flow if layer==1 else grid_flow
        band_flow = first_cuff_flow if layer==1 else cuff_flow
        previous_axial_direction = 0.
        nozzle_h = gap+first_height+(layer-1)*job.height
        bead_h = nozzle_h-height*.5
        section = height*(job.width-height)+math.pi*(height/2)**2
        layer_paths = job.paths
        if job.first_layer is not None:
            selection = layer_selection(layer, job.first_layer, job.other_layers)
            if selection != "both":
                orientation = "theta" if selection == "theta_rings" else "axial"
                layer_paths = tuple(path for path, kind in classified if kind == orientation)
                if not layer_paths:
                    raise ValueError(f"layer {layer} has no {orientation} paths")
        else:
            pattern = ("alternate_theta_axial" if process.alternate_path_orientation
                       else job.layer_pattern)
            if pattern == "alternate_theta_axial":
                orientation = "theta" if layer % 2 else "axial"
                layer_paths = tuple(path for path, kind in classified if kind == orientation)
                if not layer_paths:
                    raise ValueError(f"alternate layer {layer} has no {orientation} paths")
            elif pattern == "alternate_theta_full" and layer % 2:
                layer_paths = tuple(path for path, kind in classified if kind == "theta")
                if not layer_paths:
                    raise ValueError(f"alternate layer {layer} has no theta paths")
        overtravel = anchor_overtravel if layer == 1 else 0.
        large_end = job.start + job.anchor_ring_width
        large_band = make_anchor_band(job.start, large_end, layer, overtravel)
        if layer == 1 and process.purge_cuff:
            # S increases toward the small end, independent of machine X sign.
            station = COLLAR - 2.
            if station + job.width > min(job.start, COLLAR):
                raise ValueError("Mandrel collar purge would overlap the design or taper")
            emit_path(((station, 0.), (station, 360.)), True, layer,
                      nozzle_h, bead_h, purge=True)
            # Force full clearance even for a nearby first artwork stroke.
            previous_material_end = None
        anchor_paths = large_band + make_anchor_band(
            job.end - job.anchor_ring_width, job.end, layer, overtravel,narrow_end=True)
        groups = {kind: [] for kind in GRID_PATH_GROUPS[process.grid_path_order]}
        axial_paths = set()
        cuff_guard = min(job.width*.5,job.anchor_ring_width*.5)
        for path in layer_paths:
            kind = classify_path(path)
            overlap = cuff_anchor_distance if kind == "axial" else -cuff_guard
            pieces = clip_path_to_cuff_edges(path,overlap)
            if kind == "theta" and job.anchor_ring_width and pieces:
                stations,angles = zip(*path)
                spiral = (max(stations)-min(stations) > cuff_guard
                          and (max(angles)-min(angles) > 360.+1e-6
                               or abs(stations[-1]-stations[0]) > cuff_guard))
                if spiral and process.theta_spiral_orphans == "drop" and len(pieces) > 1:
                    main = max(pieces,key=lambda piece: sum(
                        surface_length(model,p,q,bead_h) for p,q in zip(piece,piece[1:])))
                    pieces = (main,)
                elif spiral and process.theta_spiral_orphans == "anchor" and cuff_anchor_distance:
                    pieces = tuple(anchor_theta_spiral(piece,cuff_guard) for piece in pieces)
            groups["all" if "all" in groups else kind].extend(pieces)
            if link_limit and kind=="axial":
                axial_paths.update(pieces)

        # Print both circumferential cuff bands before the rest of this
        # layer. Order the remaining strokes from the actual cuff endpoint.
        for path in anchor_paths:
            emit_path(path,True,layer,nozzle_h,bead_h)
        if not any(groups.values()) and not anchor_paths:
            raise ValueError(f"layer {layer} has no printable paths after clipping")
        for paths in groups.values():
            if process.optimize_order and paths and process.vase_pitch is None:
                paths = order_paths(paths,crown,nozzle_h,prev,limits,sweep,
                                    process.travel_margin,a_travel_speed)
            for path in paths:
                axial = bool(axial_paths) and (path in axial_paths or path[::-1] in axial_paths)
                emit_path(path,False,layer,nozzle_h,bead_h,axial)
            if pending_axial:
                emit_segments(pending_axial,layer,True)
                pending_axial.clear()
    v = prev.copy(); v[2] = limits.safe_z
    if limits.retract:
        emit(prev,-limits.retract,60*limits.retract_speed,job.layers,"retract")
    travel(v,job.layers)
    if process.fan is not None or process.first_layer_fan is not None:
        lines.append(";DRY M107")
    lines.append("; END DRY RUN")
    return "\n".join(lines)+"\n"
