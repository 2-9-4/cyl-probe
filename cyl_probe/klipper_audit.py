"""Run selected native Klipper planning methods in an offline CoreXY model.

No Printer, MCU, heater, reactor, step generator, or G-code interface is
initialized. The model assumes a homed/registered machine, raw absolute
XYZA and relative E at unity overrides, and extrusion at working heat.
"""
from collections import Counter
import math
import sys
from types import SimpleNamespace

from .toolpath_preview import parse_gcode


class PlannerRejection(Exception):
    pass


def native_planner(klipper_tree, settings):
    klippy = klipper_tree.resolve() / "klippy"
    if not (klippy / "toolhead.py").is_file():
        raise ValueError("Choose a Klipper source checkout with --klipper-tree")
    if str(klippy) not in sys.path:
        sys.path.insert(0,str(klippy))
    import toolhead
    from kinematics.corexy import CoreXYKinematics
    from kinematics.extruder import PrinterExtruder
    from extras.manual_stepper import ManualStepper
    if toolhead.__file__ is None or toolhead.__file__ != str(klippy / "toolhead.py"):
        raise ValueError("Imported toolhead differs from the selected Klipper checkout")

    printer,e,a = (settings[key] for key in ("printer","extruder","rotary"))
    if printer["kinematics"] != "corexy":
        raise ValueError("This audit models Klipper CoreXY only")
    errors = SimpleNamespace(command_error=PlannerRejection)
    nozzle = e["nozzle_diameter"]
    filament_area = math.pi*(e["filament_diameter"]/2)**2
    default_ratio = 4*nozzle**2/filament_area

    core = object.__new__(CoreXYKinematics)
    core.limits = settings["xyz_limits"]
    core.max_z_velocity = printer.get("max_z_velocity",printer["max_velocity"])
    core.max_z_accel = printer.get("max_z_accel",printer["max_accel"])
    extruder = object.__new__(PrinterExtruder)
    extruder.printer = errors
    extruder.heater = SimpleNamespace(can_extrude=True)
    extruder.nozzle_diameter = nozzle
    extruder.filament_area = filament_area
    extruder.max_extrude_ratio = e.get("max_extrude_cross_section",4*nozzle**2)/filament_area
    extruder.max_e_dist = e.get("max_extrude_only_distance",50.)
    extruder.max_e_velocity = e.get("max_extrude_only_velocity",printer["max_velocity"]*default_ratio)
    extruder.max_e_accel = e.get("max_extrude_only_accel",printer["max_accel"]*default_ratio)
    extruder.instant_corner_v = e.get("instantaneous_corner_velocity",1.)
    rotary = object.__new__(ManualStepper)
    rotary.pos_min = a.get("position_min")
    rotary.pos_max = a.get("position_max")
    rotary.gaxis_limit_velocity = a["limit_velocity"]
    rotary.gaxis_limit_accel = a["limit_accel"]
    rotary.accel = a["accel"]
    rotary.instant_corner_v = a.get("instantaneous_corner_velocity",1.)

    accel = printer["max_accel"]
    head = SimpleNamespace(
        printer=errors,
        max_velocity=printer["max_velocity"],
        max_accel=accel,
        junction_deviation=printer.get("square_corner_velocity",5.)**2*(math.sqrt(2.)-1.)/accel,
        mcr_pseudo_accel=accel*(1.-printer.get("minimum_cruise_ratio",.5)),
        extra_axes=(extruder,rotary),
    )
    return toolhead.Move,toolhead.LookAheadQueue(),head,core


def audit_records(records, make_move, lookahead, head, core):
    rejected = Counter()
    first_rejections = {}
    deposition = Counter()
    nominal_time = planned_time = 0.
    rotary_degrees = 0.
    worst_area = 0.
    high_ratio_allowance = 0
    peak_a_speed = peak_e_speed = 0.
    planned_phases = Counter()
    first = records[0].axes
    position = (first[0],first[1],first[2],0.,first[3])
    extruder, rotary = head.extra_axes
    cross_section_limit = extruder.max_extrude_ratio*extruder.filament_area

    def flush(lazy=False):
        nonlocal planned_time,peak_a_speed,peak_e_speed
        for move in lookahead.flush(lazy=lazy):
            duration = move.accel_t+move.cruise_t+move.decel_t
            planned_time += duration
            planned_phases[move.audit_phase] += duration
            peak_a_speed = max(peak_a_speed,abs(move.axes_r[4])*move.cruise_v)
            peak_e_speed = max(peak_e_speed,abs(move.axes_r[3])*move.cruise_v)

    for index, record in enumerate(records[1:],2):
        x,y,z,a = record.axes
        move = make_move(head,position,(x,y,z,position[3]+record.extrusion,a),record.feed/60.)
        position = move.end_pos
        if not move.move_d:
            continue
        dx,dy,dz,de,da = move.axes_d
        move.audit_phase = (("z_travel" if dz else "a_travel" if da else "xy_travel")
                            if record.kind=="travel" else record.kind)
        rotary_degrees += abs(da)
        nominal_time += move.move_d/(record.feed/60.)
        if record.kind == "print":
            deposition["xyz_and_a" if move.is_kinematic_move and da else
                       "xyz_only" if move.is_kinematic_move else "a_only"] += 1
            if dx or dy:
                area = move.axes_r[3]*extruder.filament_area
                worst_area = max(worst_area,area)
                if (area>cross_section_limit
                    and de<=extruder.nozzle_diameter*extruder.max_extrude_ratio):
                    high_ratio_allowance += 1
            else:
                deposition["without_xy_pressure_advance"] += 1
        try:
            if move.is_kinematic_move:
                core.check_move(move)
            for axis, extra in enumerate(head.extra_axes,3):
                if move.axes_d[axis]:
                    extra.check_move(move,axis)
        except PlannerRejection as error:
            message = str(error).splitlines()[0]
            # Klipper geometry errors include the endpoint coordinates.
            category = message.split(":",1)[0].split(" (",1)[0]
            rejected[category] += 1
            first_rejections.setdefault(category,{"record":index,"layer":record.layer,
                                                   "xyza":record.axes,"detail":message})
        if not rejected and lookahead.add_move(move):
            flush(lazy=True)

    if not rejected:
        flush()
    return {
        "status":"rejected_by_planner" if rejected else "static_checks_only",
        "records":len(records),
        "deposition":dict(deposition),
        "stock_rejections":dict(rejected),
        "first_rejections":first_rejections,
        "worst_xy_move_equivalent_extrusion_mm2":worst_area,
        "stock_cross_section_limit_mm2":cross_section_limit,
        "above_cross_section_allowed_by_small_extrusion":high_ratio_allowance,
        "stock_a_bounds_deg":[rotary.pos_min,rotary.pos_max],
        "a_range_deg":[min(r.axes[3] for r in records),max(r.axes[3] for r in records)],
        "a_total_travel_turns":rotary_degrees/360.,
        "feed_only_seconds":nominal_time,
        "lookahead_seconds":None if rejected else planned_time,
        "lookahead_phases_seconds":None if rejected else dict(planned_phases),
        "peak_planned_a_deg_s":None if rejected else peak_a_speed,
        "peak_planned_e_mm_s_before_pressure_advance":None if rejected else peak_e_speed,
    }


def audit_gcode(text, model, klipper_tree, settings):
    records = parse_gcode(text,model)
    return audit_records(records,*native_planner(klipper_tree,settings))
