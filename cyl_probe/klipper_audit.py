"""Run selected native Klipper planning methods in an offline CoreXY model.

No Printer, MCU, heater, reactor, step generator, or G-code interface is
initialized. The model assumes a homed/registered machine, raw absolute
XYZA and relative E at unity overrides, and extrusion at working heat.
"""
from collections import Counter
from array import array
from itertools import groupby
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
    from klipper_extras.cyl_probe_scan import install_surface_move_support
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
    head._cyl_probe_surface_max_radius = a.get("surface_radius_max",60.)
    head._cyl_probe_rotary_junctions = a.get("surface_junctions",True)
    install_surface_move_support(toolhead)
    def make_move(head,start,end,speed,surface_distance=None):
        if surface_distance is None:
            return toolhead.Move(head,start,end,speed)
        head._cyl_probe_surface_distance = surface_distance
        try:
            return toolhead.Move(head,start,end,speed)
        finally:
            head._cyl_probe_surface_distance = None
    return make_move,toolhead.LookAheadQueue(),head,core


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
    rate_values = {key:array("d") for key in (
        "target_surface_mm_s","planned_surface_mm_s",
        "target_flow_mm3_s","planned_flow_mm3_s")}
    moves_below_90 = 0
    slowest = []
    ratio_bins = [0.] * 1000
    ratio_seconds = ratio_sum = ratio_sq_sum = 0.
    ratio_min,ratio_max = math.inf,0.
    first = records[0].axes
    position = (first[0],first[1],first[2],0.,first[3])
    extruder, rotary = head.extra_axes
    cross_section_limit = extruder.max_extrude_ratio*extruder.filament_area
    spirals = []
    spiral_starts = {}
    for (layer, printing), group in groupby(
            enumerate(records, 1), lambda entry: (
                entry[1].layer, entry[1].kind == "print"
                and entry[1].surface_distance is not None)):
        if not printing:
            continue
        first_index, record = next(group)
        last_index = first_index
        for last_index, record in group:
            pass
        turns = abs(record.axes[3]-records[first_index-2].axes[3])/360.
        if turns > 1. + 1e-6:
            spiral = dict(layer=layer, first_record=first_index, last_record=last_index,
                          turns=turns, axis_limited_moves=0, interior_moves_below_90=0,
                          target=array("d"), planned=array("d"))
            spirals.append(spiral)
            spiral_starts[first_index] = spiral

    def flush(lazy=False):
        nonlocal planned_time,peak_a_speed,peak_e_speed
        nonlocal ratio_seconds,ratio_sum,ratio_sq_sum,ratio_min,ratio_max
        nonlocal moves_below_90,slowest
        for move in lookahead.flush(lazy=lazy):
            duration = move.accel_t+move.cruise_t+move.decel_t
            planned_time += duration
            planned_phases[move.audit_phase] += duration
            peak_a_speed = max(peak_a_speed,abs(move.axes_r[4])*move.cruise_v)
            peak_e_speed = max(peak_e_speed,abs(move.axes_r[3])*move.cruise_v)
            surface = getattr(move,"audit_surface_distance",None)
            if surface is not None and duration > 0.:
                flow_volume = move.audit_flow_volume
                rate_ratio = move.audit_target_seconds/duration
                sample = {
                    "record":move.audit_record,
                    "layer":move.audit_layer,
                    "target_surface_mm_s":move.audit_target_surface_rate,
                    "planned_surface_mm_s":surface/duration,
                    "target_flow_mm3_s":flow_volume/move.audit_target_seconds,
                    "planned_flow_mm3_s":flow_volume/duration,
                    "rate_ratio":rate_ratio,
                }
                for key in rate_values:
                    rate_values[key].append(sample[key])
                spiral = move.audit_spiral
                if spiral is not None:
                    spiral["target"].append(move.audit_target_surface_rate)
                    spiral["planned"].append(surface/duration)
                    spiral["axis_limited_moves"] += move.max_cruise_v2 < (.999*move.audit_target_surface_rate)**2
                    if spiral["first_record"] < move.audit_record < spiral["last_record"]:
                        spiral["interior_moves_below_90"] += rate_ratio < .9
                moves_below_90 += rate_ratio < .9
                if len(slowest) < 10 or rate_ratio < slowest[-1]["rate_ratio"]:
                    slowest.append(sample)
                    slowest.sort(key=lambda item:item["rate_ratio"])
                    del slowest[10:]
                command_speed = move.audit_command_speed
                def accumulate_ratio(value,seconds):
                    nonlocal ratio_seconds,ratio_sum,ratio_sq_sum,ratio_min,ratio_max
                    if seconds <= 0.:
                        return
                    ratio = max(0.,value/command_speed)
                    index = min(len(ratio_bins)-1,int(ratio*len(ratio_bins)/1.5))
                    ratio_bins[index] += seconds
                    ratio_seconds += seconds
                    ratio_sum += ratio*seconds
                    ratio_sq_sum += ratio*ratio*seconds
                    ratio_min = min(ratio_min,ratio)
                    ratio_max = max(ratio_max,ratio)

                # Klipper's trapezoid is linear in scalar move speed during
                # acceleration/deceleration. Sample those ramps by time and
                # weight each sample by its interval; cruise is exact.
                ramp_samples = 12
                if move.accel_t > 0.:
                    for sample in range(ramp_samples):
                        fraction = (sample+.5)/ramp_samples
                        velocity = move.start_v+(move.cruise_v-move.start_v)*fraction
                        accumulate_ratio(velocity,move.accel_t/ramp_samples)
                if move.cruise_t > 0.:
                    accumulate_ratio(move.cruise_v,move.cruise_t)
                if move.decel_t > 0.:
                    for sample in range(ramp_samples):
                        fraction = (sample+.5)/ramp_samples
                        velocity = move.cruise_v+(move.end_v-move.cruise_v)*fraction
                        accumulate_ratio(velocity,move.decel_t/ramp_samples)

    spiral = None
    for index, record in enumerate(records[1:],2):
        if spiral is not None and index > spiral["last_record"]:
            spiral = None
        if index in spiral_starts:
            spiral = spiral_starts[index]
        x,y,z,a = record.axes
        end = (x,y,z,position[3]+record.extrusion,a)
        start = position
        speed = record.feed/60.
        move = make_move(head,start,end,speed)
        if not move.move_d:
            position = move.end_pos
            continue
        target_seconds = move.move_d/speed
        target_surface_rate = None
        if record.kind == "print" and record.surface_distance is not None:
            target_surface_rate = record.surface_distance/target_seconds
            move = make_move(head,start,end,target_surface_rate,record.surface_distance)
        position = move.end_pos
        dx,dy,dz,de,da = move.axes_d
        move.audit_phase = (("z_travel" if dz else "a_travel" if da else "xy_travel")
                            if record.kind=="travel" else record.kind)
        if record.kind == "print" and record.surface_distance is not None:
            if target_seconds > 0.:
                move.audit_surface_distance = record.surface_distance
                move.audit_target_surface_rate = target_surface_rate
                move.audit_flow_volume = record.extrusion*extruder.filament_area
                move.audit_target_seconds = target_seconds
                move.audit_command_speed = target_surface_rate
                move.audit_record = index
                move.audit_layer = record.layer
                move.audit_spiral = spiral
        rotary_degrees += abs(da)
        nominal_time += target_seconds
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

    def distribution(samples):
        values = sorted(samples)
        if not values:
            return None
        def percentile(fraction):
            position = fraction*(len(values)-1)
            lower = math.floor(position)
            upper = math.ceil(position)
            return values[lower]+(values[upper]-values[lower])*(position-lower)
        average = sum(values)/len(values)
        variance = sum((value-average)**2 for value in values)/len(values)
        return {"mean":average,"min":values[0],"p05":percentile(.05),
                "median":percentile(.5),"p95":percentile(.95),"max":values[-1],
                "coefficient_of_variation":math.sqrt(variance)/average if average else 0.}

    if ratio_seconds:
        cumulative = 0.
        percentiles = {}
        for fraction in (.05,.5,.95):
            target_seconds = ratio_seconds*fraction
            cumulative = 0.
            for index,seconds in enumerate(ratio_bins):
                cumulative += seconds
                if cumulative >= target_seconds:
                    percentiles[f"p{int(fraction*100):02d}"] = (index+.5)*1.5/len(ratio_bins)
                    break
        ratio_mean = ratio_sum/ratio_seconds
        ratio_cv = math.sqrt(max(0.,ratio_sq_sum/ratio_seconds-ratio_mean**2))/ratio_mean
        instantaneous_rate_evaluation = {
            "status":"available",
            "seconds":ratio_seconds,
            "fraction_of_emitted_target":{
                "mean":ratio_mean,"min":ratio_min,"max":ratio_max,
                **percentiles,"coefficient_of_variation":ratio_cv,
            },
        }
    else:
        instantaneous_rate_evaluation = {
            "status":"missing_surface_annotations","seconds":0.,
            "fraction_of_emitted_target":None,
        }
    surface_rate_evaluation = {
        "status":"available" if rate_values["planned_surface_mm_s"] else "missing_surface_annotations",
        "moves":len(rate_values["planned_surface_mm_s"]),
        **{key:distribution(samples) for key,samples in rate_values.items()},
        "moves_below_90_percent_target":moves_below_90,
        "slowest_moves":[{key:sample[key] for key in (
            "record","layer","target_surface_mm_s","planned_surface_mm_s",
            "target_flow_mm3_s","planned_flow_mm3_s","rate_ratio")}
            for sample in slowest],
        "time_weighted_instantaneous":instantaneous_rate_evaluation,
    }
    for spiral in spirals:
        spiral["target_surface_mm_s"] = distribution(spiral.pop("target"))
        spiral["planned_surface_mm_s"] = distribution(spiral.pop("planned"))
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
        "deposition_rate_evaluation":surface_rate_evaluation,
        "multi_turn_deposition": [] if rejected else spirals,
        "surface_junctions":getattr(head,"_cyl_probe_rotary_junctions",True),
    }


def audit_gcode(text, model, klipper_tree, settings):
    records = parse_gcode(text,model)
    return audit_records(records,*native_planner(klipper_tree,settings))
