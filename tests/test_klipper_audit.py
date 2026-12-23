import math
from types import SimpleNamespace

from cyl_probe.klipper_audit import PlannerRejection, audit_records
from cyl_probe.toolpath_preview import Record


class OfflineQueue:
    def __init__(self):
        self.moves = []

    def add_move(self, move):
        self.moves.append(move)
        return False

    def flush(self, lazy=False):
        moves,self.moves = self.moves,[]
        return moves


def example_move(head, start, end, speed):
    dx,dy,dz,de,da = (b-a for a,b in zip(start,end))
    xyz = math.hypot(dx,dy,dz)
    distance = xyz or max(abs(de),abs(da))
    delta = (dx,dy,dz,de,da)
    return SimpleNamespace(end_pos=end,move_d=distance,is_kinematic_move=bool(xyz),
                           axes_d=delta,axes_r=[d/distance for d in delta],
                           accel_t=0.,cruise_t=distance/speed,decel_t=0.,cruise_v=speed)


def example_audit(check_extruder):
    extruder = SimpleNamespace(check_move=check_extruder,max_extrude_ratio=1.,filament_area=2.,
                               nozzle_diameter=.4)
    rotary = SimpleNamespace(check_move=lambda *args: None,pos_min=None,pos_max=None)
    core = SimpleNamespace(check_move=lambda *args: None)
    records = [
        Record((0.,0.,1.,0.),0.,60.,1,"start"),
        Record((1.,0.,1.,10.),.1,60.,1,"print"),
        Record((1.,0.,1.,20.),.1,600.,1,"print"),
    ]
    return audit_records(records,example_move,OfflineQueue(),
                         SimpleNamespace(extra_axes=(extruder,rotary)),core)


def test_report_preserves_mixed_and_a_only_deposition():
    report = example_audit(lambda *args: None)
    assert report["status"] == "static_checks_only"
    assert report["deposition"] == {"xyz_and_a":1,"a_only":1,"without_xy_pressure_advance":1}
    assert report["lookahead_seconds"] == 2.
    assert report["peak_planned_a_deg_s"] == 10.


def test_rejected_toolpath_does_not_report_print_time():
    def reject_xyz(move, axis):
        if move.is_kinematic_move:
            raise PlannerRejection("Move exceeds maximum extrusion (X vs Y)\nDetails")
    report = example_audit(reject_xyz)
    assert report["stock_rejections"] == {"Move exceeds maximum extrusion":1}
    assert report["first_rejections"]["Move exceeds maximum extrusion"]["record"] == 2
    assert report["lookahead_seconds"] is None
