"""Shared Klipper settings snapshot for web and print-time preflight."""


def planner_settings(status):
    config = status["configfile"]["settings"]
    head = status["toolhead"]
    def fields(section, keys):
        source = config[section]
        return {key:source[key] for key in keys.split() if key in source}

    planner_keys = ("max_velocity","max_accel","minimum_cruise_ratio","square_corner_velocity")
    printer = fields("printer"," ".join((*planner_keys,"kinematics","max_z_velocity","max_z_accel")))
    printer.update({key:head[key] for key in planner_keys if key in head})
    scanner = status["cyl_probe_scan"]
    rotary_name = config.get("cyl_probe_scan",{}).get("rotary_stepper","rotary")
    rotary = dict(fields("manual_stepper "+rotary_name,"position_min position_max accel"),
                  limit_velocity=scanner["a_speed"],
                  limit_accel=scanner["a_accel"],
                  surface_radius_max=scanner["radius"],
                  surface_junctions=scanner.get("surface_junctions") is True)
    extruder = fields("extruder","nozzle_diameter filament_diameter max_extrude_cross_section "
                     "max_extrude_only_distance max_extrude_only_velocity max_extrude_only_accel "
                     "instantaneous_corner_velocity min_extrude_temp max_temp")
    return dict(printer=printer,extruder=extruder,rotary=rotary,
                bed=fields("heater_bed","max_temp") if "heater_bed" in config else {},
                xyz_limits=list(zip(head["axis_minimum"][:3],head["axis_maximum"][:3])))
