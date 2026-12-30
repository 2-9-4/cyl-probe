"""Bounded robust fit and explicit diagnostic gates."""
import numpy as np
from scipy.optimize import least_squares
from .geometry import COLLAR, LENGTH, Model, NOMINAL_RADIUS, NOMINAL_TAPER_DEG


def transverse_coverage(points, seed_center):
    """Estimate material-frame azimuth coverage from the shaft seed.

    Raw machine Y spread is a poor coverage test when the head can probe only
    one narrow Y band. Inverse-rotate points by measured A, then measure the
    circumferential span around the seeded shaft center.
    """
    dy=points[:,1]-seed_center[1]
    dz=points[:,2]-seed_center[2]
    a=np.deg2rad(points[:,3])
    y_local=np.cos(a)*dy+np.sin(a)*dz
    z_local=-np.sin(a)*dy+np.cos(a)*dz
    angles=np.mod(np.rad2deg(np.arctan2(z_local,y_local)),360.)
    ordered=np.sort(angles)
    gaps=np.diff(np.r_[ordered,ordered[0]+360.])
    coverage=360.-float(np.max(gaps))
    per_a=[]
    for a_deg in np.unique(np.round(points[:,3] % 360.,3)):
        selected=angles[np.isclose(points[:,3] % 360.,a_deg,atol=.0005)]
        if len(selected):
            arc=np.sort(selected)
            wrapped=np.diff(np.r_[arc,arc[0]+360.])
            per_a.append(360.-float(np.max(wrapped)))
    return coverage,min(per_a) if per_a else 0.


def fit(points, seed_center, max_rms=0.10, max_error=0.30, *,
        radius_mm=NOMINAL_RADIUS, taper_deg=NOMINAL_TAPER_DEG):
    """Fit shaft and mandrel pose against a fixed collar and taper profile."""
    points = np.asarray(points, dtype=float)
    seed = np.asarray(seed_center, dtype=float)
    if points.ndim != 2 or points.shape[1] != 4 or len(points) < 44:
        raise ValueError("need at least 44 XYZ/A samples")
    if seed.shape != (3,) or not np.all(np.isfinite(seed)) or not np.all(np.isfinite(points)):
        raise ValueError("invalid or nonfinite data")
    if max_rms <= 0 or max_error <= 0 or not np.isfinite([max_rms,max_error]).all():
        raise ValueError("invalid residual thresholds")
    if not np.isfinite([radius_mm,taper_deg]).all() or not 0 <= taper_deg < 45:
        raise ValueError("invalid fixed mandrel geometry")
    taper_slope = np.tan(np.deg2rad(taper_deg))
    if radius_mm <= (LENGTH-COLLAR)*taper_slope:
        raise ValueError("fixed mandrel radius must be positive along the taper")
    angles = np.unique(np.round(points[:,3] % 360, 3))
    gaps = np.diff(np.r_[angles, angles[0]+360])
    if len(angles) < 4 or max(gaps) > 120:
        raise ValueError("need diverse A angles spanning a full revolution")
    azimuth_coverage,per_angle_span=transverse_coverage(points,seed)
    if np.ptp(points[:,0]) < 100 or azimuth_coverage < 180 or per_angle_span < 5:
        raise ValueError("insufficient axial/transverse coverage")
    # The numerical reference follows the samples, independently of seed X.
    x = float(np.min(points[:,0]))
    axial_span = float(np.ptp(points[:,0]))
    y,z = seed[1:]
    p0 = np.array([y,z,0,0,0,0,0,0,0])
    bounds = np.array([20,20,.15,.15,axial_span,8,8,.08,.08])
    lo, hi = p0-bounds, p0+bounds
    # Initialize near the large end even when the seed is far away.
    p0[4] = np.clip(seed[0]-x,2.,15.)
    scales = np.array([1,1,.01,.01,1,1,1,.01,.01])
    def make_model(pose):
        return Model(x, np.r_[pose, radius_mm, taper_slope])

    def residual(p):
        return make_model(p).residuals(points)
    result = least_squares(residual,p0,bounds=(lo,hi),x_scale=scales,
                           loss="soft_l1",f_scale=.05,max_nfev=2000)
    model = make_model(result.x)
    errors = model.residuals(points)
    t,_ = model.coordinates(points)
    singular = np.linalg.svd(result.jac*scales,compute_uv=False)
    rank = int(np.sum(singular > singular[0]*1e-7))
    condition = float(singular[0]/max(singular[-1],1e-300))
    rms = float(np.sqrt(np.mean(errors**2)))
    maximum = float(np.max(np.abs(errors)))
    reasons = []
    if not result.success: reasons.append("optimizer failed")
    if rank != len(p0) or condition > 1e6: reasons.append("ill-conditioned fit")
    if np.any(result.active_mask): reasons.append("parameter at fit bound")
    if np.sum(t < -2) < 12 or np.sum(t > 20) < 20:
        reasons.append("insufficient collar/taper samples")
    if np.min(t) < -17 or np.max(t) > 217:
        reasons.append("samples outside nominal mandrel extent")
    if rms > max_rms or maximum > max_error:
        reasons.append("residuals exceed thresholds")
    # Shift the exported shaft origin to the projection of the measured
    # transition onto the shaft. This preserves the model at every A.
    origin = model.shaft_origin + model.p[4]*model.frame[:,0]
    params = model.p.copy()
    params[:2] = origin[1:]
    params[4] = 0.
    model = Model(float(origin[0]),params)
    report = dict(schema_version=1, fit_mode="fixed_geometry",
                  status="rejected" if reasons else "diagnostic_only",
                  reasons=reasons, sample_count=len(points), rms_mm=rms,
                  max_abs_mm=maximum, rank=rank, condition=condition,
                  transverse_azimuth_coverage_deg=azimuth_coverage,
                  minimum_per_angle_span_deg=per_angle_span,
                  collar_samples=int(np.sum(t<0)), taper_samples=int(np.sum(t>=0)),
                  **model.describe())
    report["taper_deg"] = float(taper_deg)
    return model, report


def fit_machine(points, seed_center, axial_direction, max_rms=.10, max_error=.30, *,
                radius_mm=NOMINAL_RADIUS, taper_deg=NOMINAL_TAPER_DEG):
    """Fit physical XYZA and return a compiler-compatible canonical profile."""
    if axial_direction not in (-1,1):
        raise ValueError("axial_direction must be -1 or 1")
    canonical = np.asarray(points,dtype=float) * [axial_direction,1,1,axial_direction]
    seed = np.asarray(seed_center,dtype=float) * [axial_direction,1,1]
    _,profile = fit(canonical,seed,max_rms,max_error,
                    radius_mm=radius_mm,taper_deg=taper_deg)
    profile["axial_direction"] = axial_direction
    return profile


def fit_completed_scan(scan):
    """Use the scanner's geometry snapshot, with defaults for older snapshots."""
    return fit_machine(scan["rows"], scan["seed"], scan["axial_direction"],
                       radius_mm=scan.get("radius_mm", NOMINAL_RADIUS),
                       taper_deg=scan.get("taper_deg", NOMINAL_TAPER_DEG))


def validate_machine_profile(model, points, max_rms=.05, max_error=.15):
    """Measure radial errors against a frozen machine profile without refitting."""
    points = np.asarray(points,dtype=float)
    if points.ndim != 2 or points.shape[1] != 4 or not len(points) or not np.isfinite(points).all():
        raise ValueError("validation requires finite XYZ/A samples")
    if not all(np.isfinite(v) and v>0 for v in (max_rms,max_error)):
        raise ValueError("invalid validation thresholds")
    direction = model.axial_direction
    errors = model.residuals(points*[direction,1,1,direction])

    def stats(values):
        return dict(samples=len(values),mean_mm=float(np.mean(values)),
                    rms_mm=float(np.sqrt(np.mean(values**2))),
                    max_abs_mm=float(np.max(np.abs(values))))

    total = stats(errors)
    angles = np.round(points[:,3] % 360.,3) % 360.
    worst = int(np.argmax(np.abs(errors)))
    return dict(
        status="within_thresholds" if total["rms_mm"]<=max_rms and
        total["max_abs_mm"]<=max_error else "outside_thresholds",
        **total,
        limits_mm={"rms":max_rms,"max_abs":max_error},
        per_angle=[dict(angle_deg=float(a),**stats(errors[angles==a])) for a in np.unique(angles)],
        worst_xyza=points[worst].tolist(),
    )
