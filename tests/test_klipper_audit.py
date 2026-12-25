import math
import os
from pathlib import Path
from types import SimpleNamespace
import pytest

from cyl_probe.klipper_audit import PlannerRejection, audit_records, native_planner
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


def example_move(head, start, end, speed, surface_distance=None):
    dx,dy,dz,de,da = (b-a for a,b in zip(start,end))
    xyz = math.hypot(dx,dy,dz)
    distance = surface_distance or xyz or max(abs(de),abs(da))
    delta = (dx,dy,dz,de,da)
    return SimpleNamespace(end_pos=end,move_d=distance,
                           is_kinematic_move=bool(xyz or surface_distance),
                           axes_d=delta,axes_r=[d/distance for d in delta],
                           accel=getattr(head,"max_accel",1.),
                           max_cruise_v2=speed**2,delta_v2=2*distance*getattr(head,"max_accel",1.),
                           mcr_delta_v2=2*distance*getattr(head,"mcr_pseudo_accel",1.),
                           min_move_t=distance/speed,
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
                         SimpleNamespace(extra_axes=(extruder,rotary),max_velocity=1000.,
                                         max_accel=100.,mcr_pseudo_accel=50.),core)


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


def test_rotary_surface_distance_avoids_xyz_chord_cross_section_false_rejection():
    filament_area=math.pi*(1.75/2)**2
    max_ratio=15./filament_area
    def check_extruder(move,axis):
        axis_r=move.axes_r[axis]
        axis_d=move.axes_d[axis]
        if axis_r>max_ratio and axis_d>.4*max_ratio:
            raise PlannerRejection("Move exceeds maximum extrusion")
    extruder=SimpleNamespace(check_move=check_extruder,max_extrude_ratio=max_ratio,
                             filament_area=filament_area,nozzle_diameter=.4)
    rotary=SimpleNamespace(check_move=lambda *args:None,pos_min=None,pos_max=None)
    core=SimpleNamespace(check_move=lambda *args:None)
    records=[
        Record((228.646894,23.862570,167.909273,0.),0.,4800.,1,"start"),
        Record((228.634746,23.800534,167.948997,-90.250003),3.0082986,
               3.854543,1,"print",92.972228841),
    ]
    report=audit_records(records,example_move,OfflineQueue(),
        SimpleNamespace(extra_axes=(extruder,rotary),max_velocity=300.,
                        max_accel=3000.,mcr_pseudo_accel=1500.),core)
    assert report["stock_rejections"]=={}
    assert report["worst_xy_move_equivalent_extrusion_mm2"]==pytest.approx(.0778276)
    assert report["deposition_rate_evaluation"]["target_surface_mm_s"]["median"]==pytest.approx(80.)


def test_surface_and_flow_evaluator_exposes_planned_speed_loss():
    records = [
        Record((0.,0.,1.,0.),0.,60.,1,"start"),
        Record((0.,0.,1.,10.),.4,600.,1,"print",20.),
        Record((0.,0.,1.,20.),.4,600.,1,"print",20.),
    ]

    def acceleration_limited_move(head,start,end,speed,surface_distance=None):
        move = example_move(head,start,end,speed,surface_distance)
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
        SimpleNamespace(extra_axes=(extruder,rotary),max_velocity=1000.,
                        max_accel=100.,mcr_pseudo_accel=50.),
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

        def planned_a_move(head,start,end,speed,surface_distance=None):
            move = example_move(head,start,end,speed,surface_distance)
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


def test_native_lookahead_distinguishes_legacy_rotary_junction_stutter():
    checkout = os.environ.get("CYL_PROBE_TEST_KLIPPER_TREE")
    if not checkout:
        pytest.skip("Set CYL_PROBE_TEST_KLIPPER_TREE to replay native Klipper lookahead")
    settings = dict(
        printer=dict(kinematics="corexy", max_velocity=300., max_accel=2600.),
        extruder=dict(nozzle_diameter=.4, filament_diameter=1.75),
        rotary=dict(limit_velocity=90., limit_accel=300., accel=300.,
                    instantaneous_corner_velocity=5.),
        xyz_limits=[(0.,300.)]*3,
    )
    records = [Record((10.,10.,100.,0.),0.,60.,1,"start")]
    for index in range(1, 81):
        # Small reversals in the gantry correction with steady rotation.
        endpoint = (10.+.002*index, 10.+.02*(index%2), 100., 10.*index)
        xyz = math.dist(endpoint[:3], records[-1].axes[:3])
        surface = 9.
        records.append(Record(endpoint,.3,60*xyz*70./surface,1,"print",surface))
    settings["rotary"]["surface_junctions"] = False
    legacy = audit_records(records,*native_planner(Path(checkout),settings))
    settings["rotary"]["surface_junctions"] = True
    updated = audit_records(records,*native_planner(Path(checkout),settings))
    assert legacy["stock_rejections"] == updated["stock_rejections"] == {}
    old, = legacy["multi_turn_deposition"]
    new, = updated["multi_turn_deposition"]
    assert old["turns"] == pytest.approx(800/360)
    assert old["target_surface_mm_s"]["min"] == pytest.approx(70.)
    assert old["axis_limited_moves"] == new["axis_limited_moves"] == 0
    assert old["interior_moves_below_90"] >= 70
    assert old["planned_surface_mm_s"]["p05"] < 25.
    assert new["planned_surface_mm_s"]["p05"] > 68.
