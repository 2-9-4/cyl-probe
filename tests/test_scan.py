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
