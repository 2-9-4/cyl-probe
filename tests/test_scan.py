from types import SimpleNamespace
import pytest
from klipper_extras.cyl_probe_scan import bounded_probe, nominal_plan, CylProbeScan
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


def test_plan_matches_offline():
    np.testing.assert_allclose(list(nominal_plan((115,150,75))),list(plan((115,150,75))))


def scan_fixture():
    s=object.__new__(CylProbeScan)
    s.xmin,s.xmax,s.ymin,s.ymax=0,350,0,350
    s.clearance,s.floor,s.window,s.max_travel=140,90,2,50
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


def test_invalidate():
    s,_,_=scan_fixture()
    s.armed=True
    s.invalidate()
    assert not s.armed
    assert s.fault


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
    def get_float(self,k): return float(self.params[k])
    def get_int(self,k,default=0,**kw): return int(self.params.get(k,default))
    def respond_info(self,s): self.messages.append(s)
    def error(self,s): return RuntimeError(s)


def measurement_fixture(monkeypatch,fail=False):
    import klipper_extras.cyl_probe_scan as mod
    s,h,st=scan_fixture()
    s.armed=True
    s.point_only=False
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
        assert th.p[2]==140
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
        ((None,None,140),3)]
    assert th.p==[115,150,140,12,90]


def test_probe_failure_stops_batch(monkeypatch):
    s,th=measurement_fixture(monkeypatch,True)
    with pytest.raises(RuntimeError,match="no automatic recovery"):
        s.run(FakeCommand(COUNT=2,CONFIRM=1))
    assert not s.armed
    assert s.index==0 and not s.rows
    assert len(th.moves)==3  # no retract, no second point
    assert th.p[2]==131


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
    assert th.moves==[((None,None,140),3)]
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
