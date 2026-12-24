import math
from types import SimpleNamespace
import pytest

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
                           accel_t=0.,cruise_t=distance/speed,decel_t=0.,
                           start_v=speed,cruise_v=speed,end_v=speed)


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


def test_surface_and_flow_evaluator_exposes_planned_speed_loss():
    records = [
        Record((0.,0.,1.,0.),0.,60.,1,"start"),
        Record((0.,0.,1.,10.),.4,600.,1,"print",20.),
        Record((0.,0.,1.,20.),.4,600.,1,"print",20.),
    ]

    def acceleration_limited_move(head,start,end,speed):
        move = example_move(head,start,end,speed)
        if end[4] == 10.:
            # Simulate a short move whose native trapezoid takes twice the
            # emitted-feed duration after acceleration and deceleration.
            move.accel_t = move.decel_t = 1.
            move.cruise_t = 0.
        return move

    extruder = SimpleNamespace(check_move=lambda *args:None,max_extrude_ratio=1.,
                               filament_area=2.,nozzle_diameter=.4)
    rotary = SimpleNamespace(check_move=lambda *args:None,pos_min=None,pos_max=None)
    report = audit_records(
        records,acceleration_limited_move,OfflineQueue(),
        SimpleNamespace(extra_axes=(extruder,rotary)),
        SimpleNamespace(check_move=lambda *args:None))
    rates = report["deposition_rate_evaluation"]
    assert rates["status"] == "available"
    assert rates["moves"] == 2
    assert rates["planned_surface_mm_s"]["min"] == pytest.approx(10.)
    assert rates["planned_surface_mm_s"]["max"] == pytest.approx(20.)
    assert rates["planned_flow_mm3_s"]["min"] == pytest.approx(.4)
    assert rates["planned_flow_mm3_s"]["max"] == pytest.approx(.8)
    assert rates["moves_below_90_percent_target"] == 1
    assert rates["slowest_moves"][0]["record"] == 2


def test_continuous_crown_ring_reduces_time_weighted_surface_rate_variation():
    radius = 60.
    surface_length = 2*math.pi*radius
    target_surface_speed = 20.
    target_a_speed = target_surface_speed*180/(math.pi*radius)
    acceleration = 60. # degrees/s^2; all moves begin/end at rest

    def evaluate(segments):
        records = [Record((0.,0.,1.,0.),0.,60.,1,"start")]
        for index in range(1,segments+1):
            angle = 360.*index/segments
            surface = surface_length/segments
            records.append(Record((0.,0.,1.,angle),.1/segments,
                                  target_a_speed*60,1,"print",surface))

        def planned_a_move(head,start,end,speed):
            move = example_move(head,start,end,speed)
            peak = min(speed,math.sqrt(acceleration*move.move_d))
            ramp_distance = peak*peak/acceleration
            cruise_distance = max(0.,move.move_d-ramp_distance)
            move.start_v = move.end_v = 0.
            move.cruise_v = peak
            move.accel = acceleration
            move.accel_t = move.decel_t = peak/acceleration
            move.cruise_t = cruise_distance/peak
            return move

        extruder = SimpleNamespace(check_move=lambda *args:None,max_extrude_ratio=1.,
                                   filament_area=2.4,nozzle_diameter=.4)
        rotary = SimpleNamespace(check_move=lambda *args:None,pos_min=None,pos_max=None)
        return audit_records(records,planned_a_move,OfflineQueue(),
                             SimpleNamespace(extra_axes=(extruder,rotary)),
                             SimpleNamespace(check_move=lambda *args:None))

    segmented = evaluate(120)
    continuous = evaluate(1)
    old = segmented["deposition_rate_evaluation"]["time_weighted_instantaneous"]
    new = continuous["deposition_rate_evaluation"]["time_weighted_instantaneous"]
    assert old["status"] == new["status"] == "available"
    assert new["fraction_of_emitted_target"]["coefficient_of_variation"] < (
        old["fraction_of_emitted_target"]["coefficient_of_variation"]*.25)
    assert new["fraction_of_emitted_target"]["p05"] > (
        old["fraction_of_emitted_target"]["p05"]+.5)
