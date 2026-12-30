import numpy as np
import pytest
from cyl_probe.calibration import fit, validate_machine_profile
from cyl_probe.fixtures import synthetic, plan, STATIONS, ANGLES
from cyl_probe.geometry import surface_length, NOMINAL_TAPER, Model


@pytest.mark.parametrize("concentric",[True,False])
def test_recover(concentric):
    geometry = dict(radius_mm=60.4,taper_deg=5.)
    truth,points = synthetic(concentric=concentric,**geometry)
    model,report = fit(points,[115,150,75],**geometry)
    assert report["status"] == "diagnostic_only", report
    assert report["fit_mode"] == "fixed_geometry" and report["rank"] == 9
    assert report["rms_mm"] < .02
    assert report["radius_mm"] == 60.4 and report["taper_deg"] == 5.
    np.testing.assert_array_equal(model.p[9:],truth.p[9:])
    shaft_reference = truth.shaft_origin + truth.p[4]*truth.frame[:,0]
    assert np.linalg.norm(model.shaft_origin-shaft_reference) < .1
    assert np.linalg.norm(model.frame[:,0]-truth.frame[:,0]) < .002
    assert np.linalg.norm(model.center[1:]-truth.center[1:]) < .4
    assert np.linalg.norm(model.direction-truth.direction) < .002


def test_noise_free():
    truth,points = synthetic(noise=0)
    model,report = fit(points,[115,150,75])
    assert report["status"] == "diagnostic_only", report
    np.testing.assert_allclose(model.point(45,32,165),truth.point(45,32,165),atol=1e-5)
    np.testing.assert_allclose(model.residuals(points),0,atol=1e-8)


def test_transition_recovery_with_uncertain_seed_x():
    truth,points = synthetic(noise=0)
    _,reference = fit(points,[115,150,75])
    for seed_x in (65,165):
        _,report = fit(points,[seed_x,150,75])
        assert report["status"] == "diagnostic_only"
        np.testing.assert_allclose(report["transition_center_a0_mm"],
                                   reference["transition_center_a0_mm"],atol=1e-5)
        assert abs(report["shaft_reference_x_mm"]-seed_x)>20


def test_frozen_profile_validation_in_reverse_machine_frame():
    truth,points = synthetic(noise=0)
    model = Model(truth.x,truth.p,-1)
    machine = points*[-1,1,1,-1]
    assert validate_machine_profile(model,machine)["rms_mm"]<1e-9
    machine[0,2] += .25
    report = validate_machine_profile(model,machine)
    assert report["status"]=="outside_thresholds"
    assert report["worst_xyza"]==machine[0].tolist()


def test_reject_single_angle():
    _,points = synthetic()
    with pytest.raises(ValueError,match="A angles"):
        fit(points[points[:,3]==0],[115,150,75])


def test_reject_no_collar():
    _,points = synthetic()
    _,report = fit(points[points[:,0]>140],[115,150,75])
    assert report["status"] == "rejected"


def test_fit_narrow_machine_y_band_with_rotary_coverage():
    seed=np.array([115.,150.,75.])
    truth=Model(seed[0],np.array([seed[1],seed[2],0,0,0,0,0,0,0,
                                  60.,NOMINAL_TAPER]))
    points=[]
    for a in ANGLES:
        for t in STATIONS:
            radius=60.-NOMINAL_TAPER*max(0.,t)
            fmin=max(-.5,-13./radius)
            fmax=min(.5,10./radius)
            for i in range(7):
                f=fmin+i*(fmax-fmin)/6.
                phi=np.rad2deg(np.arcsin(f))-a
                points.append([*truth.point(t,phi,a),a])
    points=np.asarray(points)
    assert np.ptp(points[:,1]) < 35
    model,report=fit(points,seed)
    assert report["status"]=="diagnostic_only",report
    assert report["transverse_azimuth_coverage_deg"]>180
    assert report["minimum_per_angle_span_deg"]>5
    np.testing.assert_allclose(model.p,truth.p,atol=1e-5)


def test_reject_outlier():
    _,points = synthetic()
    points[0,2] += 5
    _,report = fit(points,[115,150,75])
    assert report["status"] == "rejected"


def test_plan():
    p = list(plan([115,150,75]))
    assert len(p)==180
    assert all(np.isfinite(row).all() for row in p)


def test_surface_metric():
    assert surface_length(0,0,0,360,60) == pytest.approx(120*np.pi)
    assert surface_length(230,230,0,360,60) == pytest.approx(2*np.pi*(60-215*NOMINAL_TAPER))
    assert surface_length(0,230,0,0,60) == pytest.approx(15+215/np.cos(np.deg2rad(5)))
    assert surface_length(0,230,0,720,60) == pytest.approx(surface_length(230,0,720,0,60))
