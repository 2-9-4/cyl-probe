"""Bounded robust fit and explicit diagnostic gates."""
import numpy as np
from scipy.optimize import least_squares
from .geometry import Model, NOMINAL_TAPER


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


def fit(points, seed_center, max_rms=0.10, max_error=0.30):
    points = np.asarray(points, dtype=float)
    seed = np.asarray(seed_center, dtype=float)
    if points.ndim != 2 or points.shape[1] != 4 or len(points) < 44:
        raise ValueError("need at least 44 XYZ/A samples")
    if seed.shape != (3,) or not np.all(np.isfinite(seed)) or not np.all(np.isfinite(points)):
        raise ValueError("invalid or nonfinite data")
    if max_rms <= 0 or max_error <= 0 or not np.isfinite([max_rms,max_error]).all():
        raise ValueError("invalid residual thresholds")
    angles = np.unique(np.round(points[:,3] % 360, 3))
    gaps = np.diff(np.r_[angles, angles[0]+360])
    if len(angles) < 4 or max(gaps) > 120:
        raise ValueError("need diverse A angles spanning a full revolution")
    azimuth_coverage,per_angle_span=transverse_coverage(points,seed)
    if np.ptp(points[:,0]) < 100 or azimuth_coverage < 180 or per_angle_span < 5:
        raise ValueError("insufficient axial/transverse coverage")
    x,y,z = seed
    p0 = np.array([y,z,0,0,0,0,0,0,0,60,NOMINAL_TAPER])
    lo = p0 + np.array([-20,-20,-.15,-.15,-12,-8,-8,-.08,-.08,-10,-.06])
    hi = p0 + np.array([20,20,.15,.15,12,8,8,.08,.08,10,.06])
    scales = np.array([1,1,.01,.01,1,1,1,.01,.01,1,.01])
    def residual(p):
        return Model(x,p).residuals(points)
    result = least_squares(residual,p0,bounds=(lo,hi),x_scale=scales,
                           loss="soft_l1",f_scale=.05,max_nfev=2000)
    model = Model(x,result.x)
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
    report = dict(schema_version=1, status="rejected" if reasons else "diagnostic_only",
                  reasons=reasons, sample_count=len(points), rms_mm=rms,
                  max_abs_mm=maximum, rank=rank, condition=condition,
                  transverse_azimuth_coverage_deg=azimuth_coverage,
                  minimum_per_angle_span_deg=per_angle_span,
                  collar_samples=int(np.sum(t<0)), taper_samples=int(np.sum(t>=0)),
                  **model.describe())
    return model, report
