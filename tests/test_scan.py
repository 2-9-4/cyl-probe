import math
from types import SimpleNamespace
import pytest
from klipper_extras.cyl_probe_scan import (bounded_probe, nominal_plan, CylProbeScan,
                                           install_surface_move_support)
from cyl_probe.fixtures import plan
import numpy as np


class FakeSession:
    def __init__(self,h,fail=False):
        self.h=h
        self.fail=fail
        self.ended=False
        self.seen=None
    def run_probe(self,gcmd):
        self.seen=self.h.z_min_position
        if self.fail: raise RuntimeError("no trigger")
    def pull_probed_results(self): return ["contact"]
    def end_probe_session(self): self.ended=True


@pytest.mark.parametrize("fail",[False,True])
def test_scoped_bound(fail):
    h=SimpleNamespace(z_min_position=-3.)
    s=FakeSession(h,fail)
    p=SimpleNamespace(start_probe_session=lambda cmd:s)
    if fail:
        with pytest.raises(RuntimeError,match="no trigger"):
            bounded_probe(p,h,None,50.)
    else:
        assert bounded_probe(p,h,None,50.)=="contact"
    assert s.seen==50.
    assert s.ended
    assert h.z_min_position==-3.


def test_below_native_minimum():
    h=SimpleNamespace(z_min_position=0.)
    with pytest.raises(ValueError,match="native minimum"):
        bounded_probe(None,h,None,-1.)
    assert h.z_min_position==0.


@pytest.mark.parametrize("fast", [False, True])
def test_plan_matches_offline(fast):
    np.testing.assert_allclose(list(nominal_plan((115,150,75),fast_scan=fast)),
                               list(plan((115,150,75),fast_scan=fast)))


@pytest.mark.parametrize("direction", [-1, 1])
def test_fast_scan_retains_contacts_and_validation_pass(direction):
    args = dict(center=(115,150,75),axial_direction=direction,
                y_min=140,y_max=162,intermediate_angles=True)
    full = list(nominal_plan(**args))
    fast = list(nominal_plan(**args,fast_scan=True))
    assert len(fast) == 96+36
    assert fast[96:] == full[180:]
    assert [p for p in full if p in fast] == fast
    for a in (0,90,180,270):
        group = [p for p in fast if p[3]==a]
        assert len(group) == 24
        assert [sum(abs(p[0]-115-direction*t)<1e-8 for p in group)
                for t in (-12.5,-10,0,75,135,200)] == [5,5,3,5,3,3]
        for axis in range(3):
            for extreme in (min,max):
                assert extreme(p[axis] for p in group)==extreme(p[axis] for p in full)


def test_plan_supports_negative_x_axis():
    forward=list(nominal_plan((235,25,107),1))
    reverse=list(nominal_plan((235,25,107),-1))
    assert reverse[0][0] == pytest.approx(247.5)
    assert reverse[5][0] == pytest.approx(245.)
    assert reverse[10][0] == pytest.approx(240.)
    assert reverse[15][0] == pytest.approx(235.)
    assert all(p[1:] == q[1:] for p,q in zip(forward,reverse))
    with pytest.raises(ValueError,match="-1 or 1"):
        list(nominal_plan((235,25,107),0))


def test_plan_accepts_other_cylinder_shapes():
    points=list(nominal_plan((20,30,80),-1,radius=40,collar_length=20,
                             taper_length=100,taper_angle=10))
    assert len(points)==180
    # The added outer collar station is followed by the previous stations.
    assert points[0][0]==pytest.approx(20+50/3)
    assert points[5][0]==pytest.approx(20+40/3)
    assert points[15][0]==pytest.approx(20)
    assert points[17][2]==pytest.approx(120.)
    with pytest.raises(ValueError,match="cylinder shape"):
        list(nominal_plan((0,0,0),radius=20,taper_length=200,taper_angle=10))


def scan_fixture():
    s=object.__new__(CylProbeScan)
    s.xmin,s.xmax,s.ymin,s.ymax=0,350,0,350
    s.clearance,s.floor,s.window,s.max_travel=140,90,2,50
    s.approach_clearance=5
    return s,SimpleNamespace(z_min_position=-2),dict(
        axis_minimum=(0,0,-2),axis_maximum=(350,350,350))


def test_bounds():
    s,h,st=scan_fixture()
    assert s._bounds((115,150,130,0),1,h,st)==129
    for point in [(351,150,130,0),(115,150,89,0),(115,150,139,0),
                  (115,150,float("nan"),0)]:
        with pytest.raises(ValueError):
            s._bounds(point,1,h,st)
    with pytest.raises(ValueError,match="maximum"):
        s._bounds((115,150,100,0),1,h,st,160)


def test_conformal_approach_stays_above_window_and_below_clearance():
    s,_,_=scan_fixture()
    point=(115,150,100,0)
    approach=s._approach_z(point,-.5)
    assert approach==pytest.approx(106.5)
    assert approach-(point[2]-.5+s.window)==pytest.approx(5.)
    assert s._approach_z((115,150,137,0),-.5)==s.clearance


def test_invalidate():
    s,_,_=scan_fixture()
    s.armed=True
    s.invalidate()
    assert not s.armed
    assert s.fault


def test_operator_speed_values_have_no_plugin_ceiling():
    s=object.__new__(CylProbeScan)
    values={name:default for name,_,default,_,_ in s.SETTINGS}
    values.update({name:default for name,default in s.INTS})
    values.update({name:default for name,default in s.BOOLS})
    values.update(transition_x=220.,shaft_y=25.,shaft_z=108.531,
                  x_min=10.,x_max=240.,y_min=12.,y_max=35.,
                  clearance_z=175.,safe_min_z=140.,max_probe_travel=40.,
                  xy_speed=200.,z_speed=10.,a_speed=600.,a_accel=1200.,
                  probe_speed=5.,point_only=False,fixture_installed=True,
                  allow_fixture_g28=True)
    s._validate_settings(values,complete=True)


class FakeToolhead:
    def __init__(self,position):
        self.p=list(position)
        self.moves=[]
    def get_position(self): return list(self.p)
    def manual_move(self,coord,speed):
        self.moves.append((tuple(coord),speed))
        for i,v in enumerate(coord):
            if v is not None: self.p[i]=v
    def wait_moves(self): pass


class FakeCommand:
    def __init__(self,**params):
        self.params=params
        self.messages=[]
    def get_float(self,k,default=None): return float(self.params.get(k,default))
    def get_int(self,k,default=0,**kw): return int(self.params.get(k,default))
    def get(self,k,default=None): return self.params.get(k,default)
    def respond_info(self,s): self.messages.append(s)
    def error(self,s): return RuntimeError(s)


def test_surface_move_metric_is_scoped_and_keeps_native_axis_ratios():
    class NativeMove:
        def __init__(self,toolhead,start,end,speed):
            self.toolhead=toolhead
            self.axes_d=[b-a for a,b in zip(start,end)]
            xyz=math.sqrt(sum(delta*delta for delta in self.axes_d[:3]))
            self.move_d=xyz or max(abs(delta) for delta in self.axes_d[3:])
            self.is_kinematic_move=bool(xyz)
            self.accel=toolhead.max_accel if xyz else 99999999.
            self.junction_deviation=.01
            self.max_cruise_v2=min(speed,toolhead.max_velocity)**2
            self.min_move_t=self.move_d/math.sqrt(self.max_cruise_v2)
            self.axes_r=[delta/self.move_d for delta in self.axes_d]
            self.delta_v2=2*self.move_d*self.accel
            self.mcr_delta_v2=2*self.move_d*toolhead.mcr_pseudo_accel
            self.max_start_v2=0.
            self.max_mcr_start_v2=0.
            self.next_junction_v2=1e9
        def calc_junction(self,previous):
            self.native_junction_called=True

    extra=SimpleNamespace(calc_junction=lambda previous,current,index:1e9)
    th=SimpleNamespace(max_velocity=300.,max_accel=1000.,mcr_pseudo_accel=500.,
                       extra_axes=(extra,extra),_cyl_probe_surface_max_radius=60.)
    module=SimpleNamespace(Move=NativeMove)
    install_surface_move_support(module)

    ordinary=module.Move(th,(0.,0.,1.,0.,0.),(1.,0.,1.,0.,0.),20.)
    assert ordinary.move_d==1.
    assert not getattr(ordinary,"_cyl_probe_surface_move",False)

    th._cyl_probe_surface_distance=92.972228841
    rotary=module.Move(th,(228.646894,23.862570,167.909273,0.,0.),
                       (228.634746,23.800534,167.948997,3.0082986,-90.250003),80.)
    assert th._cyl_probe_surface_distance is None
    assert rotary.move_d==pytest.approx(92.972228841)
    assert rotary.is_kinematic_move
    assert rotary.axes_r[3]==pytest.approx(3.0082986/92.972228841)
    assert rotary.min_move_t==pytest.approx(92.972228841/80.)
    th._cyl_probe_surface_distance=200.
    with pytest.raises(ValueError,match="configured rotary envelope"):
        module.Move(th,(228.646894,23.862570,167.909273,0.,0.),
                    (228.634746,23.800534,167.948997,3.0082986,-90.250003),80.)

    th._cyl_probe_surface_distance=1.
    forward=module.Move(th,(0.,0.,1.,0.,0.),(1.,0.,1.,0.,0.),20.)
    th._cyl_probe_surface_distance=1.
    reverse=module.Move(th,(1.,0.,1.,0.,0.),(0.,0.,1.,0.,0.),20.)
    reverse.calc_junction(forward)
    assert reverse.max_start_v2==0.

    # A near-pure rotary move may reverse its tiny XYZ correction or lose
    # that correction entirely while A and E continue in the same direction.
    th._cyl_probe_surface_distance=20.
    first=module.Move(th,(0.,0.,1.,0.,0.),(.04,0.,1.,.6,20.),80.)
    th._cyl_probe_surface_distance=20.
    second=module.Move(th,(.04,0.,1.,.6,20.),(0.,0.,1.,1.2,40.),80.)
    second.calc_junction(first)
    assert second.max_start_v2==pytest.approx(80.**2)
    th._cyl_probe_surface_distance=20.
    third=module.Move(th,(0.,0.,1.,1.2,40.),(0.,0.,1.,1.8,60.),80.)
    third.calc_junction(second)
    assert third.max_start_v2==pytest.approx(80.**2)
    th._cyl_probe_surface_distance=20.
    rotary_reverse=module.Move(th,(0.,0.,1.,1.8,60.),(0.,0.,1.,2.4,40.),80.)
    rotary_reverse.calc_junction(third)
    assert rotary_reverse.max_start_v2==0.
    th._cyl_probe_rotary_junctions=False
    third.calc_junction(second)
    assert third.max_start_v2==0.


def test_cyl_fit_uses_buffered_rows_and_configured_seed(monkeypatch):
    import cyl_probe.calibration as calibration
    s=object.__new__(CylProbeScan)
    s.rows=[(1.,2.,3.,4.)]*44
    s.loaded_scan=None
    s.transition_x,s.shaft_y,s.shaft_z=220.,25.,107.
    s.axial_direction=1
    s.radius,s.taper_angle=60.4,5.
    seen={}
    def fake_fit(rows,seed,max_rms,max_error,**geometry):
        seen.update(rows=rows,seed=seed,max_rms=max_rms,max_error=max_error,**geometry)
        return None,{"status":"diagnostic_only","sample_count":len(rows)}
    monkeypatch.setattr(calibration,"fit",fake_fit)
    cmd=FakeCommand()
    s.fit_scan(cmd)
    np.testing.assert_allclose(seen["seed"],(220.,25.,107.))
    assert len(seen["rows"])==44
    assert (seen["radius_mm"],seen["taper_deg"])==(60.4,5.)
    assert "diagnostic_only" in cmd.messages[0]


def test_cyl_fit_allows_explicit_seed_override(monkeypatch):
    import cyl_probe.calibration as calibration
    s=object.__new__(CylProbeScan)
    s.loaded_scan=None
    s.rows=[(1.,2.,3.,4.)]*44
    s.transition_x,s.shaft_y,s.shaft_z=220.,25.,107.
    s.axial_direction=1
    s.radius,s.taper_angle=60.,5.
    seen={}
    def fake_fit(rows,seed,*thresholds,**geometry):
        seen["seed"]=seed
        return None,{"status":"rejected"}
    monkeypatch.setattr(calibration,"fit",fake_fit)
    s.fit_scan(FakeCommand(SEED_X=232,SEED_Y=24.5,SEED_Z=106.8))
    np.testing.assert_allclose(seen["seed"],(232.,24.5,106.8))


def test_cyl_fit_reflects_negative_x_axis_and_angle(monkeypatch):
    import cyl_probe.calibration as calibration
    s=object.__new__(CylProbeScan)
    s.loaded_scan=None
    s.rows=[(10.,20.,30.,90.)]*44
    s.transition_x,s.shaft_y,s.shaft_z=220.,25.,107.
    s.axial_direction=-1
    s.radius,s.taper_angle=60.,5.
    seen={}
    def fake_fit(rows,seed,*thresholds,**geometry):
        seen["rows"]=rows
        seen["seed"]=seed
        return None,{"status":"rejected","shaft_origin_mm":[-220.,25.,107.],
                     "transition_center_a0_mm":[-228.,25.,107.],
                     "shaft_direction":[1.,0.,0.],
                     "mandrel_direction_a0":[1.,0.,0.],
                     "shaft_reference_x_mm":-220.,"parameters":[1.]}
    monkeypatch.setattr(calibration,"fit",fake_fit)
    cmd=FakeCommand()
    s.fit_scan(cmd)
    np.testing.assert_allclose(seen["rows"][0],(-10.,20.,30.,-90.))
    np.testing.assert_allclose(seen["seed"],(-220.,25.,107.))
    assert '"shaft_origin_mm": [\n    220.0' in cmd.messages[0]
    assert '"shaft_reference_x_mm": 220.0' in cmd.messages[0]
    assert '"axial_direction": -1' in cmd.messages[0]
    assert '"parameters"' not in cmd.messages[0]


def test_cyl_fit_reads_saved_csv_without_buffered_rows(tmp_path,monkeypatch):
    import cyl_probe.calibration as calibration
    s=object.__new__(CylProbeScan)
    s.rows=[]
    s.transition_x,s.shaft_y,s.shaft_z=220.,25.,107.
    s.axial_direction=1
    s.radius,s.taper_angle=60.,5.
    path=tmp_path/"scan.csv"
    path.write_text("x,y,z,a\n"+"\n".join(["1,2,3,0"]*44)+"\n")
    seen={}
    def fake_fit(rows,seed,*thresholds,**geometry):
        seen["rows"]=rows
        return None,{"status":"rejected"}
    monkeypatch.setattr(calibration,"fit",fake_fit)
    cmd=FakeCommand(FILE=str(path))
    s.fit_scan(cmd)
    assert len(seen["rows"])==44
    assert str(path) in cmd.messages[0]


def measurement_fixture(monkeypatch,fail=False):
    import klipper_extras.cyl_probe_scan as mod
    s,h,st=scan_fixture()
    s.armed=True
    s.point_only=False
    s.cold_probe=True
    s.cold_probe_active=False
    s._cold_check=lambda:None
    s.legacy_rotary=False
    s.test_passed=True
    s.rows=[]
    s.index=0
    s.fault=None
    s.points=[(115,150,130,90),(120,150,130,90)]
    s.z_speed,s.xy_speed,s.a_speed,s.probe_speed=3,15,15,2
    s.gcode=SimpleNamespace(create_gcode_command=lambda *args:object())
    th=FakeToolhead([110,145,140,12,0])
    s._preflight=lambda:(th,object(),h,4,1.,th.get_position(),st)
    s._state=lambda th,idx,require_clear=True:(th.get_position(),st)
    def probe(p,helper,cmd,lower):
        assert lower==129
        assert th.p[2]==138
        assert th.p[3]==12  # E untouched
        th.p[2]=131
        if fail: raise RuntimeError("no trigger")
        return SimpleNamespace(bed_x=th.p[0],bed_y=th.p[1],bed_z=130.)
    monkeypatch.setattr(mod,"bounded_probe",probe)
    return s,th


def test_staged_move_order(monkeypatch):
    s,th=measurement_fixture(monkeypatch)
    s.run(FakeCommand(COUNT=1))
    assert s.rows==[(115,150,130.,90)]
    assert s.index==1
    assert th.moves==[
        ((None,None,140),3),
        ((None,None,None,None,90),15),
        ((115,150,None),15),
        ((None,None,138),3),
        ((None,None,140),3)]
    assert th.p==[115,150,140,12,90]


def test_probe_failure_stops_batch(monkeypatch):
    s,th=measurement_fixture(monkeypatch,True)
    with pytest.raises(RuntimeError,match="no automatic recovery"):
        s.run(FakeCommand(COUNT=2,CONFIRM=1))
    assert not s.armed
    assert s.index==0 and not s.rows
    assert len(th.moves)==4  # no retract, no second point
    assert th.p[2]==131


def test_probe_xy_microstep_quantization_is_tolerated(monkeypatch):
    s,th=measurement_fixture(monkeypatch)
    import klipper_extras.cyl_probe_scan as mod
    def quantized(probe,helper,cmd,lower):
        th.p[2]=131
        return SimpleNamespace(bed_x=th.p[0]+.006,
                               bed_y=th.p[1]-.006,bed_z=130.)
    monkeypatch.setattr(mod,"bounded_probe",quantized)
    s.run(FakeCommand(COUNT=1))
    assert s.index==1
    assert s.rows[0]==pytest.approx((115.006,149.994,130.,90))


def test_probe_xy_diagnostic_reports_large_offset(monkeypatch):
    s,th=measurement_fixture(monkeypatch)
    import klipper_extras.cyl_probe_scan as mod
    def displaced(probe,helper,cmd,lower):
        th.p[2]=131
        return SimpleNamespace(bed_x=th.p[0]+.03,
                               bed_y=th.p[1],bed_z=130.)
    monkeypatch.setattr(mod,"bounded_probe",displaced)
    with pytest.raises(RuntimeError,match="delta X=0.030000"):
        s.run(FakeCommand(COUNT=1))


def test_scan_requires_point_test(monkeypatch):
    s,th=measurement_fixture(monkeypatch)
    s.test_passed=False
    with pytest.raises(RuntimeError,match="successful CYL_TEST_POINT"):
        s.run(FakeCommand(COUNT=1))
    assert not s.armed
    assert not th.moves


def test_manual_point_no_xy_a(monkeypatch):
    s,th=measurement_fixture(monkeypatch)
    s.test_passed=False
    s.test_point(FakeCommand(EXPECTED_Z=130))
    assert s.test_passed
    assert th.moves==[((None,None,138),3),((None,None,140),3)]
    assert th.p==[110,145,140,12,0]


def test_legacy_bound_restore():
    from klipper_extras.cyl_probe_scan import LegacyBound
    raw=SimpleNamespace(z_position=-8.)
    h=LegacyBound(raw)
    session=FakeSession(h,True)
    probe=SimpleNamespace(start_probe_session=lambda cmd:session)
    with pytest.raises(RuntimeError,match="no trigger"):
        bounded_probe(probe,h,None,15.)
    assert session.seen==15.
    assert raw.z_position==-8.


def test_legacy_contact_and_rotation(monkeypatch):
    from klipper_extras.cyl_probe_scan import LegacyBound
    import klipper_extras.cyl_probe_scan as mod
    s,th=measurement_fixture(monkeypatch)
    s.legacy_rotary=True
    s.a_accel=30
    h=LegacyBound(SimpleNamespace(z_position=-8.))
    s._preflight=lambda:(th,object(),h,4,-.55,th.get_position(),
                        dict(axis_minimum=(0,0,-8),axis_maximum=(350,350,330)))
    rotations=[]
    def rotate(a,speed,accel,sync):
        assert th.p[2]==140
        rotations.append((a,speed,accel,sync))
        th.p[4]=a
    s.rotary=SimpleNamespace(do_move=rotate)
    def contact(probe,helper,cmd,lower):
        assert lower==pytest.approx(127.45)
        return [th.p[0],th.p[1],129.45]
    monkeypatch.setattr(mod,"bounded_probe",contact)
    s.run(FakeCommand(COUNT=1))
    assert rotations==[(90,15,30,True)]
    assert s.rows[0]==pytest.approx((115,150,130,90))


def test_point_only_never_scans(monkeypatch):
    s,th=measurement_fixture(monkeypatch)
    s.point_only=True
    with pytest.raises(RuntimeError,match="Point-only"):
        s.run(FakeCommand(COUNT=1))
    assert not th.moves


def setup_fixture():
    s=object.__new__(CylProbeScan)
    s.rotary_name="rotary"
    s.settings={name:default for name,attr,default,lo,hi in s.SETTINGS}
    s.settings.update({name:default for name,default in s.INTS})
    s.settings.update(dict(s.BOOLS))
    s._apply_settings(s.settings)
    s.rows=[]
    s.index=0
    s.armed=False
    s.test_passed=False
    return s


class SetupCommand(FakeCommand):
    def get_command_parameters(self): return self.params
    def get_int(self,k,default=0,**kw):
        v=int(self.params.get(k,default))
        if v<kw.get("minval",v) or v>kw.get("maxval",v):
            raise RuntimeError("invalid int")
        return v


def test_unset_and_runtime_update():
    s=setup_fixture()
    with pytest.raises(ValueError,match="Missing setting"):
        s._validate_settings(s.settings,complete=True)
    s.configure(SetupCommand(POINT_ONLY=0,FIXTURE_INSTALLED=1,CONFIRM=1,
        TRANSITION_X=115,SHAFT_Y=150,SHAFT_Z=75,X_MIN=90,X_MAX=320,
        Y_MIN=110,Y_MAX=190,CLEARANCE_Z=145,SAFE_MIN_Z=100,MAX_PROBE_TRAVEL=45))
    s._validate_settings(s.settings,complete=True)
    assert len(s.points)==180 and s.cold_probe
    old=dict(s.settings)
    with pytest.raises(RuntimeError,match="must be less"):
        s.configure(SetupCommand(X_MIN=400))
    assert s.settings==old
    s.armed=True
    with pytest.raises(RuntimeError,match="Disarm"):
        s.configure(SetupCommand(SHAFT_Y=151))


def test_fixture_confirmation_and_data_reset():
    s=setup_fixture()
    with pytest.raises(RuntimeError,match="CONFIRM"):
        s.configure(SetupCommand(FIXTURE_INSTALLED=1))
    s.rows=[(1,2,3,0)]
    with pytest.raises(RuntimeError,match="RESET"):
        s.configure(SetupCommand(CONTACT_WINDOW=1))
    s.configure(SetupCommand(CONTACT_WINDOW=1,RESET=1))
    assert not s.rows and s.window==1


def test_cold_gate():
    s=setup_fixture()
    temps={"extruder":{"temperature":25,"target":0},
           "heater_bed":{"temperature":25,"target":0}}
    heaters=SimpleNamespace(lookup_heater=lambda n:SimpleNamespace(get_status=lambda t:temps[n]))
    s.printer=SimpleNamespace(lookup_object=lambda n:heaters,
        get_reactor=lambda:SimpleNamespace(monotonic=lambda:0))
    s._cold_check()
    temps["extruder"]["target"]=150
    with pytest.raises(ValueError,match="extruder"):
        s._cold_check()
    temps["extruder"]["target"]=0
    temps["heater_bed"]["temperature"]=60
    with pytest.raises(ValueError,match="heater_bed"):
        s._cold_check()


def test_fixture_guard():
    s=setup_fixture()
    calls=[]
    handlers={"G28":lambda cmd:calls.append("home"),
              "QUAD_GANTRY_LEVEL":lambda cmd:calls.append("level")}
    def register(name,fn):
        if fn is None: return handlers.pop(name,None)
        handlers[name]=fn
    s.gcode=SimpleNamespace(register_command=register)
    s._install_guards()
    handlers["G28"](FakeCommand())
    s.fixture_installed=True
    with pytest.raises(RuntimeError,match="blocked"):
        handlers["QUAD_GANTRY_LEVEL"](FakeCommand())
    assert calls==["home"]


def test_fixture_g28_requires_explicit_safe_path():
    s=setup_fixture()
    calls=[]
    handlers={"G28":lambda cmd:calls.append("home"),
              "PROBE":lambda cmd:calls.append("probe")}
    def register(name,fn):
        if fn is None: return handlers.pop(name,None)
        handlers[name]=fn
    s.gcode=SimpleNamespace(register_command=register)
    s.fixture_installed=True
    s._install_guards()
    with pytest.raises(RuntimeError,match="blocked"):
        handlers["G28"](FakeCommand())
    s.settings["fixture_installed"]=True
    s.settings["point_only"]=False
    s.settings["allow_fixture_g28"]=True
    s._apply_settings(s.settings)
    s._install_guards()
    handlers["G28"](FakeCommand())
    with pytest.raises(RuntimeError,match="blocked"):
        handlers["PROBE"](FakeCommand())
    assert calls==["home"]


def test_dry_run_reports_extremes_without_moving():
    s=setup_fixture()
    s.configure(SetupCommand(POINT_ONLY=0,FIXTURE_INSTALLED=1,CONFIRM=1,
        TRANSITION_X=220,SHAFT_Y=25,SHAFT_Z=107,X_MIN=0,X_MAX=240,
        Y_MIN=0,Y_MAX=65,AXIAL_DIRECTION=-1,CLEARANCE_Z=175,SAFE_MIN_Z=140,
        MAX_PROBE_TRAVEL=40))
    th=SimpleNamespace(get_status=lambda t:dict(
        axis_minimum=(0,0,-8,0),axis_maximum=(350,359,330,0)))
    probe=SimpleNamespace(get_offsets=lambda:(0.,0.,0.))
    s.printer=SimpleNamespace(lookup_object=lambda name,default=None: {
        "probe":probe,"toolhead":th}.get(name,default),
        get_reactor=lambda:SimpleNamespace(monotonic=lambda:0.))
    cmd=FakeCommand()
    s.dry_run(cmd)
    report=cmd.messages[-1]
    assert "NO MOTION; 180 points" in report
    assert "X_MIN: X20.000" in report
    assert "X_MAX: X232.500" in report
    assert "LOW_TRIGGER_END" in report and "rawZ=141.808" in report
    assert "Per-point conformal approach Z range" in report
    assert "from approach 9.000" in report
    assert "Dry bounds: PASS" in report
    s.configure(SetupCommand(FAST_SCAN=1,PROBE_APPROACH_CLEARANCE=2))
    s.dry_run(cmd)
    fast=cmd.messages[-1]
    assert "NO MOTION; 96 points" in fast
    assert "Dry bounds: PASS" in fast
    assert "rawZ=141.808" in fast and "from approach 6.000" in fast
    def duration(message):
        return float(message.split("Nominal feed-only ")[1].split()[0])
    assert duration(fast) < duration(report)*.65


def test_dry_run_identifies_out_of_travel_points():
    s=setup_fixture()
    s.configure(SetupCommand(POINT_ONLY=0,FIXTURE_INSTALLED=1,CONFIRM=1,
        TRANSITION_X=220,SHAFT_Y=25,SHAFT_Z=107,X_MIN=0,X_MAX=240,
        Y_MIN=-15,Y_MAX=65,AXIAL_DIRECTION=-1,CLEARANCE_Z=175,SAFE_MIN_Z=140,
        MAX_PROBE_TRAVEL=40))
    th=SimpleNamespace(get_status=lambda t:dict(
        axis_minimum=(0,0,-8,0),axis_maximum=(350,359,330,0)))
    probe=SimpleNamespace(get_offsets=lambda:(0.,0.,0.))
    s.printer=SimpleNamespace(lookup_object=lambda name,default=None: {
        "probe":probe,"toolhead":th}.get(name,default),
        get_reactor=lambda:SimpleNamespace(monotonic=lambda:0.))
    cmd=FakeCommand()
    s.dry_run(cmd)
    assert "28 points outside machine XYZ limits" in cmd.messages[-1]


def test_intermediate_angles_add_a_sparse_validation_pass():
    plan_args = ((227,25,108.531),-1)
    plan = list(nominal_plan(*plan_args,y_min=12,y_max=35,intermediate_angles=True))
    calibration = list(nominal_plan(*plan_args,y_min=12,y_max=35))
    assert plan[:180] == calibration
    assert len(plan) == 216
    assert {p[3] for p in plan[180:]} == {45,135,225,315}
    calibration_xyz = {p[:3] for p in calibration}
    for angle in (45,135,225,315):
        section = [p for p in plan[180:] if p[3] == angle]
        assert len(section) == 9
        assert len({p[0] for p in section}) == 3
        assert all(p[:3] in calibration_xyz for p in section)


def test_fit_holds_out_intermediate_angles_for_reverse_x():
    import json
    from cyl_probe.fixtures import synthetic

    truth, points = synthetic()
    s = object.__new__(CylProbeScan)
    s.loaded_scan = None
    s.transition_x,s.shaft_y,s.shaft_z = -115.,150.,75.
    s.axial_direction = -1
    s.radius,s.taper_angle = 60.,5.
    extra = [(angle, truth.point(50,angle,angle)) for angle in (45,135,225,315)]
    s.rows = (points * [-1,1,1,-1]).tolist()
    s.rows.extend((-point[0],point[1],point[2],-angle) for angle,point in extra)
    cmd = FakeCommand(HOLDOUT_INTERMEDIATE=1)
    s.fit_scan(cmd)
    report = json.loads(cmd.messages[-1].split("\n",1)[1])
    assert report["sample_count"] == len(points)
    holdout = report["intermediate_angle_holdout"]
    assert holdout["sample_count"] == len(extra)
    assert holdout["angles_deg"] == [45,135,225,315]
    assert holdout["max_abs_mm"] < .02


def test_scan_dump_reports_path_and_protects_existing_file(tmp_path,monkeypatch):
    s = object.__new__(CylProbeScan)
    s.rows = [(10.,20.,30.,90.)]
    s.loaded_scan = None
    monkeypatch.setenv("HOME",str(tmp_path))
    automatic = FakeCommand()
    s.dump(automatic)
    path, = (tmp_path/"cyl-probe-data").glob("scan-*.csv")
    assert str(path) in automatic.messages[-1]
    assert automatic.messages[0].startswith("x,y,z,a\n")

    destination = tmp_path/"named-scan.csv"
    explicit = FakeCommand(FILE=str(destination))
    s.dump(explicit)
    assert str(destination) in explicit.messages[-1]
    assert path.read_bytes()==destination.read_bytes()
    with pytest.raises(RuntimeError,match="File exists"):
        s.dump(explicit)


def test_load_saved_scan_keeps_motion_state_and_selects_diagnostics(tmp_path):
    import json
    from cyl_probe.fixtures import synthetic

    _,points = synthetic(radius_mm=60.4,taper_deg=5.1)
    s = setup_fixture()
    s.loaded_scan = None
    s.cold_probe_active = False
    s.transition_x,s.shaft_y,s.shaft_z = 115.,150.,75.
    s.axial_direction = 1
    s.radius,s.taper_angle = 60.4,5.1
    s.rows = [(1.,2.,3.,0.)]
    s.points = [(1.,2.,3.,0.),(4.,5.,6.,90.)]
    s.index = 1
    scan = tmp_path/"reverse.csv"
    np.savetxt(scan,points*[-1,1,1,-1],delimiter=",",header="x,y,z,a",comments="")
    cmd = FakeCommand(FILE=str(scan),AXIAL_DIRECTION=-1,SEED_X=-115)
    s.load_scan(cmd)
    assert str(scan) in cmd.messages[-1]
    assert not s.armed and not s.test_passed and s.index == 1
    assert s.rows == [(1.,2.,3.,0.)] and s.axial_direction == 1
    assert s.get_status(0)["completed_scan"]["path"] == str(scan)
    assert s.get_status(0)["completed_scan"]["radius_mm"] == 60.4
    s.radius,s.taper_angle = 61.,5.

    fit_cmd = FakeCommand()
    s.fit_scan(fit_cmd)
    fit = json.loads(fit_cmd.messages[0].split("\n",1)[1])
    assert fit["status"] == "diagnostic_only" and fit["axial_direction"] == -1
    assert (fit["radius_mm"],fit["taper_deg"]) == (60.4,5.1)
    assert fit["sample_count"] == len(points) and str(scan) in fit["source"]

    invalid = tmp_path/"invalid.csv"
    invalid.write_text("x,y,z,a\n1,2,nan,90\n")
    with pytest.raises(RuntimeError,match="four finite numbers"):
        s.load_scan(FakeCommand(FILE=str(invalid)))
    assert s.loaded_scan["path"] == str(scan)
    s.armed = True
    with pytest.raises(RuntimeError,match="Disarm"):
        s.load_scan(cmd)
    s.armed = False
    s.load_scan(FakeCommand(CLEAR=1))
    assert s.get_status(0)["completed_scan"] is None


@pytest.mark.parametrize("angle", [0., 270.])
def test_print_begin_checks_registered_angle_after_loading_probe_objects(angle):
    scanner = object.__new__(CylProbeScan)
    scanner.print_armed = True
    scanner.print_corner = None
    scanner.legacy_rotary = scanner.point_only = scanner.armed = False
    scanner.fixture_installed = True
    scanner.a_accel = 50.
    scanner.rotary = SimpleNamespace(instant_corner_v=1.,gaxis_limit_accel=40.)
    toolhead = SimpleNamespace()
    scanner._objects = lambda: (toolhead, object(), object(), 4, 0.)
    scanner._state = lambda *args: ((20., 35., 172., 0., angle), {})
    scanner._watch_motors = lambda th: None
    objects = {"toolhead":toolhead,"gcode_move": SimpleNamespace(base_position=[0.] * 5)}
    scanner.printer = SimpleNamespace(lookup_object=objects.get)
    commands = []
    scanner.gcode = SimpleNamespace(run_script_from_command=commands.append)
    cmd = FakeCommand(Z=172., A=0., JUNCTION=2., A_ACCEL=30.)
    if angle:
        with pytest.raises(RuntimeError, match="physically indexed A0"):
            scanner.print_begin(cmd)
        assert not commands
    else:
        scanner.print_begin(cmd)
        assert scanner.rotary.instant_corner_v == 2.
        assert scanner.rotary.gaxis_limit_accel == 30.
        assert commands == ["M220 S100\nM221 S100"]
        scanner.print_end(None)
        assert scanner.rotary.instant_corner_v == 1.
        assert scanner.rotary.gaxis_limit_accel == 40.
    assert not scanner.print_armed


def test_print_begin_rejects_rotary_acceleration_above_registered_limit():
    scanner = object.__new__(CylProbeScan)
    scanner.print_armed = True
    scanner.print_corner = None
    scanner.legacy_rotary = scanner.point_only = scanner.armed = False
    scanner.fixture_installed = True
    scanner.a_accel = 50.
    scanner.rotary = SimpleNamespace(instant_corner_v=1.,gaxis_limit_accel=40.)
    scanner._objects = lambda: (object(),object(),object(),4,0.)
    scanner._state = lambda *args: ((20.,35.,172.,0.,0.),{})
    scanner._watch_motors = lambda th: None
    scanner.printer = SimpleNamespace(
        lookup_object=lambda name,default=None: SimpleNamespace(base_position=[0.]*5)
        if name=="gcode_move" else default)
    commands=[]
    scanner.gcode = SimpleNamespace(run_script_from_command=commands.append)
    with pytest.raises(RuntimeError,match="Invalid rotary start parameters"):
        scanner.print_begin(FakeCommand(Z=172.,A=0.,JUNCTION=2.,A_ACCEL=41.))
    assert scanner.rotary.gaxis_limit_accel == 40.
    assert not commands


def test_cyl_g1_requires_print_mode_and_scopes_surface_distance():
    scanner=object.__new__(CylProbeScan)
    scanner.print_corner=None
    with pytest.raises(RuntimeError,match="active CYL_PRINT_BEGIN"):
        scanner.print_g1(FakeCommand(L=10.,E=.3))

    toolhead=SimpleNamespace(_cyl_probe_surface_distance=None)
    seen=[]
    gcode_move=SimpleNamespace(cmd_G1=lambda command: seen.append(
        toolhead._cyl_probe_surface_distance))
    scanner.print_corner=(object(),1.,100.)
    scanner.printer=SimpleNamespace(lookup_object=lambda name:
        {"toolhead":toolhead,"gcode_move":gcode_move}[name])
    scanner.print_g1(FakeCommand(L=92.97,E=3.0))
    assert seen==[92.97]
    assert toolhead._cyl_probe_surface_distance is None


def test_invalidate_restores_temporary_print_acceleration_and_corner_limit():
    scanner = object.__new__(CylProbeScan)
    rotary = SimpleNamespace(instant_corner_v=10.,gaxis_limit_accel=200.)
    scanner.print_corner = (rotary,1.,800.)
    scanner.armed = True
    scanner.print_armed = True
    scanner.invalidate()
    assert rotary.instant_corner_v == 1.
    assert rotary.gaxis_limit_accel == 800.
    # Keep the print lock set after an interruption so scan/home commands stay
    # blocked until the operator runs CYL_PRINT_END.
    assert scanner.print_corner is not None
