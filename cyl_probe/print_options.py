"""Process overrides shared by the preview and rotary job compiler."""
from dataclasses import replace
import math

from .toolpath import Process, number


def print_options(job, limits, options, *, default_a_speed=None, default_a_accel=None,
                  a_accel_supported=True, printer=None):
    if options is None:
        options = {}
    if not isinstance(options,dict):
        raise ValueError("Print settings must be a JSON object")

    def value(key, lo, hi, default=None):
        return number(options[key],key,lo,hi) if key in options else default

    def flag(key):
        setting = options.get(key,False)
        if type(setting) is not bool:
            raise ValueError(f"{key} must be true or false")
        return setting

    printer = printer or {}
    max_velocity = printer.get("max_velocity",math.inf)
    vase_pitch = value("vase_pitch_mm",.05,230)
    layers = value("layers",1,32,job.layers)
    if layers != int(layers):
        raise ValueError("layers must be integral")
    height = value("layer_height",.05,1,job.height)
    width = value("bead_width",height,3,job.width)
    if width < height:
        raise ValueError("bead width must be at least the layer height")
    cuff = value("cuff_width_mm",0,(job.end-job.start)/2,job.anchor_ring_width)
    if vase_pitch is not None:
        cuff = 0.
    job = replace(job,layers=int(layers),height=height,width=width,anchor_ring_width=cuff,
                  speed=min(max_velocity,value("surface_speed",.1,300,job.speed)))
    a_speed = value("a_speed",.1,600,
                    default_a_speed if default_a_speed is not None else limits.a_speed)
    a_travel_speed = value("a_travel_speed",.1,600,a_speed)
    if default_a_speed is not None:
        a_speed = min(a_speed,default_a_speed)
        a_travel_speed = min(a_travel_speed,default_a_speed)
    if not a_accel_supported and "a_accel" in options:
        raise ValueError("Per-job A acceleration requires the updated Klipper scanner module to be loaded")
    a_accel = value("a_accel",.1,100_000,default_a_accel)
    if default_a_accel is not None and a_accel > default_a_accel+1e-9:
        raise ValueError("A acceleration cannot exceed the currently registered Klipper limit")
    limits = replace(limits,xyz_speed=min(max_velocity,value("xy_speed",.1,600,limits.xyz_speed)),
                     z_speed=min(max_velocity,printer.get("max_z_velocity",math.inf),
                                 value("z_speed",.1,30,limits.z_speed)),
                     retract=value("retract_mm",0,5,limits.retract),
                     retract_speed=value("retract_speed",.1,50,limits.retract_speed),
                     a_speed=a_speed)
    first_fan = value("first_layer_fan",0,100)
    flow = value("flow_ratio",.01,2,value("flow_percent",1,200,100)/100)
    process = Process(
        purge_cuff=True,
        flow=flow,
        cuff_flow=value("cuff_flow_ratio",.01,2),
        first_layer_cuff_flow=value("first_layer_cuff_flow_ratio",.01,2),
        axial_link_mm=value("axial_link_mm",0,20,0.),
        lock_cuff_seams=flag("lock_cuff_seams"),
        max_flow=value("max_flow",.01,100),
        first_layer_speed=min(max_velocity,value("first_layer_speed",.1,300,job.speed)),
        first_layer_flow=value("first_layer_flow_ratio",.01,2),
        first_layer_height=value("first_layer_height",.05,min(1.,width)),
        release_gap=value("release_gap_mm",0,.3,0.),
        crown_tolerance=value("crown_tolerance_mm",.002,.02,.01),
        uniform_speed=flag("uniform_speed"),
        spiral_cuffs=flag("spiral_cuffs"),
        vase_pitch=vase_pitch,
        vase_length=value("vase_length_mm",.05,230),
        first_layer_fan=first_fan,
        fan=value("fan",0,100,0. if first_fan is not None else None),
        optimize_order=flag("optimize_order"),
        grid_path_order=options.get("grid_path_order","auto"),
        theta_spiral_orphans=options.get("theta_spiral_orphans","drop"),
        alternate_path_orientation=flag("alternate_path_orientation"),
        no_hop_under_mm=value("no_hop_under_mm",0,100,8.),
        travel_margin=value("travel_margin",0,10),
        a_travel_speed=a_travel_speed,
        a_accel=a_accel,
        z_offset=value("z_offset",-10,10,0.),
        first_layer_anchor_overtravel=value("anchor_overtravel_deg",0,90,0.),
        cuff_anchor_distance=value(
            "cuff_anchor_distance_mm",0,230,
            min(job.width,job.anchor_ring_width) if job.anchor_ring_width else 0.),
    )
    return job,limits,process


def print_targets(options, settings):
    extruder = settings["extruder"]
    bounds = extruder["min_extrude_temp"], extruder["max_temp"]
    bed_max = settings["bed"].get("max_temp", 0)
    hotend = number(options.get("hotend"), "First-layer hotend temperature", *bounds)
    bed = number(options.get("bed", 0), "First-layer bed temperature", 0, bed_max)
    return dict(hotend=hotend, bed=bed,
                later_hotend=number(options.get("later_hotend", hotend),
                                    "Later-layer hotend temperature", *bounds),
                later_bed=number(options.get("later_bed", bed),
                                 "Later-layer bed temperature", 0, bed_max),
                junction=number(options.get("junction", 10), "A junction speed", 0, 100))
