"""Experimental bounded rotary probing for upstream PrinterProbe.
Numerical dependencies are loaded lazily by CYL_FIT only. Only explicit
CYL_* commands move hardware.
"""
import hashlib
import inspect
import json
import math
import os
import sys
import csv
import tempfile

# Reviewed upstream git blob; do not relax without reviewing probe internals.
PROBE_BLOB = "b295dac262679e260a0dfc4ad09e3d27bba055eb"
LEGACY_PROBE_BLOB = "c467e181e4d54e3c656e57897912cef2c7459baa"
LEGACY_ROTARY_BLOB = "40db4a50316ec2746b0f392644d9cb141d25659c"


def scan_path(filename):
    return os.path.abspath(os.path.expanduser(filename))


def apply_surface_distance(move, toolhead, distance):
    """Use material distance as Klipper's scalar move metric for CYL_G1."""
    if not math.isfinite(distance) or distance <= 0. or not any(move.axes_d):
        raise ValueError("Invalid rotary surface move distance")
    speed = min(math.sqrt(max(0., move.max_cruise_v2)), toolhead.max_velocity)
    if not math.isfinite(speed) or speed <= 0.:
        raise ValueError("Invalid rotary surface move speed")
    max_radius = getattr(toolhead,"_cyl_probe_surface_max_radius",None)
    if max_radius is None or not math.isfinite(max_radius) or max_radius <= 0.:
        raise ValueError("Rotary surface radius is unavailable")
    xyz_distance = math.sqrt(sum(delta*delta for delta in move.axes_d[:3]))
    angle_distance = abs(move.axes_d[4]) if len(move.axes_d) > 4 else 0.
    if not (xyz_distance or angle_distance):
        raise ValueError("CYL_G1 requires XYZ or rotary motion")
    possible_surface_distance = xyz_distance + max_radius*math.radians(angle_distance)
    if distance > possible_surface_distance + max(.05,possible_surface_distance*.001):
        raise ValueError("CYL_G1 surface distance exceeds the configured rotary envelope")
    move.is_kinematic_move = True
    move.accel = toolhead.max_accel
    move.move_d = distance
    move.axes_r = [delta/distance for delta in move.axes_d]
    move.max_cruise_v2 = speed*speed
    move.min_move_t = distance/speed
    move.delta_v2 = 2.*distance*move.accel
    move.mcr_delta_v2 = 2.*distance*toolhead.mcr_pseudo_accel
    move._cyl_probe_surface_move = True


def surface_tangent(move):
    """Direction in surface millimeters, including the circumferential component."""
    xyz = move.axes_r[:3]
    xyz_squared = sum(value * value for value in xyz)
    rotary_delta = move.axes_d[4]
    if rotary_delta and xyz_squared < 1.:
        rotary = math.copysign(math.sqrt(1. - xyz_squared), rotary_delta)
        return (*xyz, rotary)
    norm = math.sqrt(xyz_squared)
    return (*(value / norm for value in xyz), 0.)


def surface_junction_limit(move, previous, limit):
    # Apply Klipper's approximated centripetal junction calculation to
    # surface directions. Native A/E limits still use real axis ratios.
    cosine = -sum(a * b for a, b in zip(surface_tangent(move), surface_tangent(previous)))
    sin_half = math.sqrt(max(.5 * (1. - cosine), 0.))
    cos_half = math.sqrt(max(.5 * (1. + cosine), 0.))
    if sin_half >= 1. or not cos_half:
        return limit
    radius_factor = sin_half / (1. - sin_half)
    length_factor = .25 * sin_half / cos_half
    return min(limit,
               radius_factor * move.junction_deviation * move.accel,
               radius_factor * previous.junction_deviation * previous.accel,
               length_factor * move.delta_v2, length_factor * previous.delta_v2)


def install_surface_move_support(toolhead_module):
    """Add a one-move metric override; ordinary Klipper moves stay identical."""
    base = toolhead_module.Move
    if getattr(base, "_cyl_probe_surface_aware", False):
        return

    class SurfaceAwareMove(base):
        _cyl_probe_surface_aware = True

        def __init__(self, toolhead, start_pos, end_pos, speed):
            distance = getattr(toolhead, "_cyl_probe_surface_distance", None)
            if distance is not None:
                toolhead._cyl_probe_surface_distance = None
            super().__init__(toolhead, start_pos, end_pos, speed)
            if distance is not None:
                apply_surface_distance(self, toolhead, distance)

        def calc_junction(self, prev_move):
            current_surface = getattr(self, "_cyl_probe_surface_move", False)
            previous_surface = getattr(prev_move, "_cyl_probe_surface_move", False)
            if not current_surface and not previous_surface:
                return super().calc_junction(prev_move)
            if current_surface != previous_surface:
                self.max_start_v2 = 0.
                self.max_mcr_start_v2 = 0.
                return
            rotary_junctions = getattr(self.toolhead, "_cyl_probe_rotary_junctions", True)
            if not rotary_junctions:
                # Offline audit of a running scanner that predates surface
                # junctions. Its planner used only the unit XYZ directions.
                self_xyz = math.hypot(*self.axes_d[:3])
                prev_xyz = math.hypot(*prev_move.axes_d[:3])
                if self_xyz and prev_xyz:
                    self_ratio, prev_ratio = self.axes_r[:3], prev_move.axes_r[:3]
                    self.axes_r[:3] = [value/self_xyz for value in self.axes_d[:3]]
                    prev_move.axes_r[:3] = [value/prev_xyz for value in prev_move.axes_d[:3]]
                    try:
                        return super().calc_junction(prev_move)
                    finally:
                        self.axes_r[:3], prev_move.axes_r[:3] = self_ratio, prev_ratio
                if bool(self_xyz) != bool(prev_xyz):
                    self.max_start_v2 = 0.
                    self.max_mcr_start_v2 = 0.
                    return
            extra_limits = [axis.calc_junction(prev_move, self, index+3)
                            for index, axis in enumerate(self.toolhead.extra_axes)]
            max_start_v2 = min(
                [self.max_cruise_v2, prev_move.max_cruise_v2,
                 prev_move.next_junction_v2,
                 prev_move.max_start_v2+prev_move.delta_v2] + extra_limits)
            if rotary_junctions:
                max_start_v2 = surface_junction_limit(self, prev_move, max_start_v2)
            self.max_start_v2 = max_start_v2
            self.max_mcr_start_v2 = min(
                max_start_v2, prev_move.max_mcr_start_v2+prev_move.mcr_delta_v2)

    toolhead_module.Move = SurfaceAwareMove


def read_scan_csv(path):
    with open(path,newline="") as stream:
        reader = csv.reader(stream)
        if next(reader,None) != ["x","y","z","a"]:
            raise ValueError("CSV header must be x,y,z,a")
        rows = []
        for row in reader:
            if not row:
                continue
            try:
                values = tuple(map(float,row))
                if len(values) != 4 or not all(map(math.isfinite,values)):
                    raise ValueError
            except ValueError:
                raise ValueError("CSV line %d must contain four finite numbers"%reader.line_num)
            rows.append(values)
    if not rows:
        raise ValueError("CSV contains no scan rows")
    return rows


class LegacyBound:
    """Expose the older session endpoint under the modern adapter name."""
    def __init__(self, session):
        self.session = session

    @property
    def z_min_position(self):
        return self.session.z_position

    @z_min_position.setter
    def z_min_position(self, value):
        self.session.z_position = value
TAPER_STATION_FRACTIONS = (0., 5./215., 30./215., 75./215., 135./215., 200./215.)
ANGLES = (0., 90., 180., 270.)
INTERMEDIATE_ANGLES = (45., 135., 225., 315.)
VALIDATION_STATIONS = (1, 6, 8)
FAST_STATIONS = (0, 1, 3, 6, 7, 8)
FAST_WIDE_STATIONS = (0, 1, 6)
FRACTIONS = (-.50, -.33, -.17, 0., .17, .33, .50)
PROBE_XY_TOLERANCE = .02
A_POSITION_TOLERANCE = .002


def nominal_plan(center, axial_direction=1, radius=60., collar_length=15.,
                 taper_length=215., taper_angle=5., y_min=None,y_max=None,
                 intermediate_angles=False, fast_scan=False):
    x,y,z = center
    if axial_direction not in (-1, 1):
        raise ValueError("axial_direction must be -1 or 1")
    if (not all(math.isfinite(v) for v in
                (radius,collar_length,taper_length,taper_angle))
            or radius <= 0 or collar_length <= 0 or taper_length <= 0
            or not (0 < taper_angle < 45)
            or radius-math.tan(math.radians(taper_angle))*taper_length <= 0):
        raise ValueError("Invalid cylinder shape parameters")
    # Add an outer collar station so measured data can confirm the constant-
    # radius region even when the fitted transition differs from its seed.
    stations=(-5.*collar_length/6.,-2.*collar_length/3.,
              -collar_length/3.,0.) + tuple(
        f*taper_length for f in TAPER_STATION_FRACTIONS[1:])
    angles = ANGLES + INTERMEDIATE_ANGLES if intermediate_angles else ANGLES
    for a in angles:
        validation = a in INTERMEDIATE_ANGLES
        station_indices = VALIDATION_STATIONS if validation else (
            FAST_STATIONS if fast_scan else range(len(stations)))
        for index in station_indices:
            t = stations[index]
            r = radius - math.tan(math.radians(taper_angle))*max(0.,t)
            f_min=(-.5 if y_min is None else max(-.5,(y_min-y)/r))
            f_max=(.5 if y_max is None else min(.5,(y_max-y)/r))
            if f_min >= f_max:
                raise ValueError("Y bounds leave no transverse probe coverage")
            fractions=(FRACTIONS if f_min<=-.5 and f_max>=.5 else
                       tuple(f_min+i*(f_max-f_min)/6. for i in range(7)))
            sparse = validation or (fast_scan and index not in FAST_WIDE_STATIONS)
            transverse = (0, 3, 6) if sparse else (0, 2, 3, 4, 6)
            for i in transverse:
                f = fractions[i]
                yield (x+axial_direction*t,y+r*f,z+r*math.sqrt(1-f*f),a)


def git_blob(path):
    with open(path, "rb") as f:
        data = f.read()
    return hashlib.sha1(("blob %d\0" % len(data)).encode()+data).hexdigest()


def reviewed_helper(probe):
    if type(probe).__name__ != "PrinterProbe":
        raise ValueError("Only standard [probe] supported")
    actual = git_blob(inspect.getfile(type(probe)))
    if actual == LEGACY_PROBE_BLOB:
        session = probe.probe_session
        if (type(session).__name__ != "ProbeSessionHelper"
            or session.multi_probe_pending):
            raise ValueError("Unsupported or busy legacy probe session")
        return LegacyBound(session)
    if actual != PROBE_BLOB:
        raise ValueError("Unsupported probe.py blob %s" % actual)
    wrapper = probe.mcu_probe
    helper = wrapper.homing_helper
    if (type(wrapper).__name__ != "ProbeEndstopWrapper"
        or type(helper).__name__ != "DescendToEndstopHelper"
        or probe.probe_session.hw_probe_session is not None):
        raise ValueError("Unsupported or busy probe session")
    return helper


def bounded_probe(probe, helper, gcmd, lower):
    """Use native session, scoped endpoint override; restore even on failure."""
    original = helper.z_min_position
    if not math.isfinite(lower) or lower < original:
        raise ValueError("Probe endpoint below native minimum")
    session = None
    try:
        helper.z_min_position = lower
        session = probe.start_probe_session(gcmd)
        session.run_probe(gcmd)
        results = session.pull_probed_results()
        if len(results) != 1:
            raise ValueError("Expected exactly one averaged result")
        return results[0]
    finally:
        try:
            if session is not None:
                session.end_probe_session()
        finally:
            helper.z_min_position = original


class CylProbeScan:
    SETTINGS = (
        ("transition_x","transition_x",None,None,None),
        ("shaft_y","shaft_y",None,None,None),
        ("shaft_z","shaft_z",None,None,None),
        ("radius","radius",60.,.01,None),
        ("collar_length","collar_length",15.,.01,None),
        ("taper_length","taper_length",215.,.01,None),
        ("taper_angle","taper_angle",5.,.01,44.99),
        ("x_min","xmin",None,None,None),("x_max","xmax",None,None,None),
        ("y_min","ymin",None,None,None),("y_max","ymax",None,None,None),
        ("clearance_z","clearance",None,None,None),
        ("safe_min_z","floor",None,None,None),
        ("contact_window","window",2.,.01,5.),
        ("probe_approach_clearance","approach_clearance",5.,.1,None),
        ("max_probe_travel","max_travel",None,.01,None),
        # Speeds are machine-specific operator settings. Klipper's own
        # stepper/kinematic limits remain authoritative; do not impose a
        # second arbitrary ceiling here.
        ("xy_speed","xy_speed",15.,.01,None),
        ("z_speed","z_speed",3.,.01,None),
        ("a_speed","a_speed",15.,.01,None),
        ("a_accel","a_accel",30.,.01,None),
        ("probe_speed","probe_speed",2.,.01,None),
        ("cold_max_temp","cold_max_temp",40.,20.,45.),
    )
    INTS = (("axial_direction",1),)
    BOOLS = (("point_only",True),("fixture_installed",False),
             ("cold_probe",True),("allow_fixture_g28",False),
             ("intermediate_angles",False),("fast_scan",False))
    BLOCKED = ("G28","QUAD_GANTRY_LEVEL","BED_MESH_CALIBRATE",
               "BED_MESH_PROFILE","PRINT_START","PRINT_END",
               "PROBE","PROBE_ACCURACY","PROBE_CALIBRATE")
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object("gcode")
        self.rotary_name = config.get("rotary_stepper", "rotary")
        self.settings = {name:config.getfloat(name,default)
                         for name,attr,default,lo,hi in self.SETTINGS}
        self.settings.update({name:config.getint(name,default)
                              for name,default in self.INTS})
        self.settings.update({name:config.getboolean(name,default)
                              for name,default in self.BOOLS})
        self.cold_probe_active = False
        try:
            self._apply_settings(self.settings)
        except ValueError as e:
            raise config.error(str(e))
        self.printer.register_event_handler("klippy:ready",self._install_guards)
        self.rotary = None
        self.legacy_rotary = False
        self.rows = []
        self.loaded_scan = None
        self.index = 0
        self.armed = False
        self.test_passed = False
        self.print_armed = False
        self.print_corner = None
        self.watched_enables = set()
        self.fault = None
        for event in ("klippy:shutdown","stepper_enable:motor_off",
                      "klippy:disconnect","homing:home_rails_begin"):
            self.printer.register_event_handler(event,self.invalidate)
        for name,func in (
            ("CYL_CHECK",self.check),("CYL_ARM",self.arm),
            ("CYL_DRY_RUN",self.dry_run),
            ("CYL_CONFIG",self.configure),("CYL_CONFIG_SHOW",self.show_config),
            ("CYL_DISARM",self.disarm),("CYL_TEST_POINT",self.test_point),
            ("CYL_HOME",self.home),
            ("CYL_SCAN_RUN",self.run),("CYL_SCAN_STATUS",self.status),
            ("CYL_SCAN_DUMP",self.dump),("CYL_SCAN_LOAD",self.load_scan),
            ("CYL_FIT",self.fit_scan),("CYL_PRINT_ARM",self.print_arm),
            ("CYL_PRINT_BEGIN",self.print_begin),("CYL_PRINT_END",self.print_end),
            ("CYL_G1",self.print_g1)):
            self.gcode.register_command(name,func)

        # The installed extra is a symlink into the project checkout.
        root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
        if root not in sys.path:
            sys.path.insert(0, root)
        from klipper_extras.cyl_job import CylJob
        self.job = CylJob(self, config.get("job_limits", "~/cyl-probe-data/web-limits.json"))

    def _validate_settings(self, values, complete=False):
        for name,attr,default,lo,hi in self.SETTINGS:
            v=values[name]
            if v is None:
                if complete and (not values["point_only"] or name not in
                                 ("transition_x","shaft_y","shaft_z")):
                    raise ValueError("Missing setting: "+name)
                continue
            if not math.isfinite(v) or (lo is not None and v<lo) or (hi is not None and v>hi):
                raise ValueError("Invalid setting: "+name)
        for name,default in self.INTS:
            if values[name] not in (-1, 1):
                raise ValueError("Invalid setting: "+name+" (use -1 or 1)")
        radius,angle,length=(values["radius"],values["taper_angle"],
                             values["taper_length"])
        if (radius is not None and angle is not None and length is not None
            and radius-math.tan(math.radians(angle))*length <= 0):
            raise ValueError("Taper ends at zero or negative radius")
        for a,b in (("x_min","x_max"),("y_min","y_max"),("safe_min_z","clearance_z")):
            if values[a] is not None and values[b] is not None and values[a]>=values[b]:
                raise ValueError(a+" must be less than "+b)
        if complete:
            if values["point_only"] == values["fixture_installed"]:
                raise ValueError("Point-only requires fixture removed; rotary requires FIXTURE_INSTALLED=1")
            if values["fixture_installed"] and not values["cold_probe"]:
                raise ValueError("Cold probing required for current PLA fixture")
        if values["allow_fixture_g28"] and not values["fixture_installed"]:
            raise ValueError("allow_fixture_g28 requires fixture_installed=1")

    def _apply_settings(self, values):
        self._validate_settings(values)
        self.settings=dict(values)
        for name,attr,default,lo,hi in self.SETTINGS:
            setattr(self,attr,values[name])
        for name,default in self.INTS:
            setattr(self,name,values[name])
        for name,default in self.BOOLS:
            setattr(self,name,values[name])
        center=(self.transition_x,self.shaft_y,self.shaft_z)
        self.center=center
        self.points=[] if self.point_only or None in center else list(
            nominal_plan(center,self.axial_direction,self.radius,
                         self.collar_length,self.taper_length,self.taper_angle,
                         self.ymin,self.ymax,self.intermediate_angles,self.fast_scan))

    def configure(self,gcmd):
        if self.armed:
            raise gcmd.error("Disarm before changing settings")
        raw=gcmd.get_command_parameters()
        if not raw:
            return self.show_config(gcmd)
        keys={name.upper() for name,attr,default,lo,hi in self.SETTINGS}
        keys.update(name.upper() for name,default in self.INTS)
        keys.update(name.upper() for name,default in self.BOOLS)
        unknown=set(raw)-keys-{"RESET","CONFIRM"}
        if unknown:
            raise gcmd.error("Unknown settings: "+", ".join(sorted(unknown)))
        if self.rows and not gcmd.get_int("RESET",0,minval=0,maxval=1):
            raise gcmd.error("Dump existing samples; RESET=1 required to change settings")
        values=dict(self.settings)
        for name,attr,default,lo,hi in self.SETTINGS:
            if name.upper() in raw:
                values[name]=gcmd.get_float(name.upper())
        for name,default in self.INTS:
            if name.upper() in raw:
                values[name]=gcmd.get_int(name.upper())
        for name,default in self.BOOLS:
            if name.upper() in raw:
                values[name]=bool(gcmd.get_int(name.upper(),minval=0,maxval=1))
        if values["fixture_installed"] != self.fixture_installed:
            if gcmd.get_int("CONFIRM",0,minval=0,maxval=1)!=1:
                raise gcmd.error("CONFIRM=1 required to change physical fixture declaration")
            if values["fixture_installed"]:
                values["cold_probe"]=True
        try:
            self._apply_settings(values)
        except ValueError as e:
            raise gcmd.error(str(e))
        self.rows=[]
        self.index=0
        self.test_passed=False
        self.fault=None
        self.show_config(gcmd)

    def show_config(self,gcmd):
        lines=["[cyl_probe_scan]", "rotary_stepper: "+self.rotary_name]
        for name,val in self.settings.items():
            if val is None:
                lines.append("# "+name+": UNSET")
            else:
                lines.append("%s: %s"%(name,int(val) if isinstance(val,bool) else val))
        gcmd.respond_info("Runtime settings only; copy to cfg to persist:\n"+"\n".join(lines))

    def get_status(self,eventtime):
        completed = ({"rows":self.rows,"seed":self.center,
                      "axial_direction":self.axial_direction,
                      "radius_mm":self.radius,"taper_deg":self.taper_angle}
                     if self.points and self.index == len(self.points) else None)
        return dict(self.settings,armed=self.armed,
                    cold_probe_active=self.cold_probe_active,
                    print_accel_override=True, surface_junctions=True, portable_jobs=True,
                    points=len(self.points),index=self.index,
                    completed_scan=self.loaded_scan or completed)

    def _install_guards(self):
        toolhead_module = sys.modules.get("toolhead")
        if toolhead_module is not None:
            install_surface_move_support(toolhead_module)
        # Wrap only existing commands after all config objects are initialized.
        # Never replace emergency stop or cancel commands.
        for name in self.BLOCKED:
            old=self.gcode.register_command(name,None)
            if old is not None:
                def guard(gcmd,old=old,name=name):
                    if (self.fixture_installed
                        and not (name == "G28" and self.allow_fixture_g28)):
                        # Clearing mesh is intentionally not blocked.
                        raise gcmd.error(name+" blocked: rotary fixture installed; use reviewed rotary procedure")
                    return old(gcmd)
                self.gcode.register_command(name,guard)

        cancel = self.gcode.register_command("CANCEL_PRINT",None)
        if cancel is not None:
            self.gcode.register_command("CANCEL_PRINT",lambda gcmd: self._print_cancel(gcmd,cancel))
        for name in ("PAUSE","RESUME"):
            ordinary = self.gcode.register_command(name,None)
            if ordinary is not None:
                def pause_or_resume(gcmd,ordinary=ordinary,name=name):
                    if self.print_corner is None and self.job.path is None:
                        return ordinary(gcmd)
                    native = self.printer.lookup_object("pause_resume")
                    return getattr(native,"cmd_"+name)(gcmd)
                self.gcode.register_command(name,pause_or_resume)

    def print_arm(self,gcmd):
        scan_first = bool(gcmd.get_int("SCAN_FIRST",0,minval=0,maxval=1))
        if (self.print_corner is not None or self.job.path is not None
                or self.armed != scan_first or not self.fixture_installed):
            raise gcmd.error("Finish the current job or scan and declare the rotary fixture")
        if gcmd.get_int("CONFIRM",0) != 1:
            raise gcmd.error("CONFIRM=1 confirms the physical A reference and reviewed print route")
        if scan_first and (not self.test_passed or self.index or self.rows or not self.cold_probe
                           or self.point_only or self.legacy_rotary):
            raise gcmd.error("Scan-first requires fresh cold arm, native A and passed point test")
        self.job.scan_first = scan_first
        self.print_armed = True
        gcmd.respond_info("Rotary print armed for one start" +
                          (" including cold scan and return to A0" if scan_first else ""))

    def print_begin(self,gcmd):
        if not self.print_armed or self.print_corner is not None:
            raise gcmd.error("Prepare the fixture and run CYL_PRINT_ARM CONFIRM=1 first")
        self.print_armed = False
        try:
            th,_,_,idx,_ = self._objects()
            if self.legacy_rotary or self.point_only or not self.fixture_installed or self.armed:
                raise ValueError("Print requires native A, installed fixture and disarmed scanner")
            position,_ = self._state(th,idx)
            z = gcmd.get_float("Z")
            a = gcmd.get_float("A")
            corner = gcmd.get_float("JUNCTION")
            rotary = self.rotary
            requested_a_accel = gcmd.get_float("A_ACCEL",rotary.gaxis_limit_accel)
            accel_ceiling = min(self.a_accel,rotary.gaxis_limit_accel)
            if (not all(map(math.isfinite,(z,a,corner,requested_a_accel)))
                    or not 0.<=corner<=100. or requested_a_accel<=0.
                    or requested_a_accel>accel_ceiling+1e-9):
                raise ValueError("Invalid rotary start parameters")
            if abs(position[2]-z)>.02 or abs(position[idx]-a)>.002:
                raise ValueError("Stage at job clearance Z%.3f and physically indexed A%.3f"%(z,a))
            movement = self.printer.lookup_object("gcode_move")
            if any(abs(movement.base_position[i])>1e-6 for i in (0,1,2,idx)):
                raise ValueError("Clear XYZ and A coordinate offsets")
            mesh = self.printer.lookup_object("bed_mesh",None)
            if mesh is not None and mesh.get_mesh() is not None:
                raise ValueError("Clear the flat bed mesh before starting")
            self._watch_motors(th)
        except (ValueError,AttributeError,IndexError) as error:
            raise gcmd.error(str(error))
        self.print_corner = (rotary,rotary.instant_corner_v,rotary.gaxis_limit_accel)
        th._cyl_probe_surface_max_radius = getattr(self,"radius",60.)
        self.rotary.instant_corner_v = corner
        self.rotary.gaxis_limit_accel = requested_a_accel
        self.gcode.run_script_from_command("M220 S100\nM221 S100")

    def print_end(self,gcmd):
        self._finish_print()
        self.gcode.run_script_from_command("M18")

    def _finish_print(self):
        self.gcode.run_script_from_command("M400\nTURN_OFF_HEATERS\nM107")
        toolhead = self.printer.lookup_object("toolhead")
        toolhead._cyl_probe_surface_distance = None
        toolhead._cyl_probe_surface_max_radius = None
        self._restore_print_limits(clear=True)
        self.print_armed = False

    def print_g1(self,gcmd):
        if self.print_corner is None:
            raise gcmd.error("CYL_G1 requires an active CYL_PRINT_BEGIN")
        try:
            distance = gcmd.get_float("L",None)
            extrusion = gcmd.get_float("E",None)
            if (distance is None or not math.isfinite(distance) or distance <= 0.
                    or extrusion is None or not math.isfinite(extrusion) or extrusion <= 0.):
                raise ValueError("CYL_G1 requires positive surface distance and extrusion")
            toolhead = self.printer.lookup_object("toolhead")
            if getattr(toolhead,"_cyl_probe_surface_distance",None) is not None:
                raise ValueError("Nested CYL_G1 surface move")
            toolhead._cyl_probe_surface_distance = distance
            try:
                self.printer.lookup_object("gcode_move").cmd_G1(gcmd)
            finally:
                toolhead._cyl_probe_surface_distance = None
        except (ValueError,TypeError) as error:
            raise gcmd.error(str(error))

    def _print_cancel(self,gcmd,ordinary):
        active_job = self.job.path is not None
        self.job.abort()
        if self.print_corner is None and not active_job:
            return ordinary(gcmd)
        self.printer.lookup_object("pause_resume").cmd_CANCEL_PRINT(gcmd)
        self._finish_print()

    def _cold_check(self):
        if not self.cold_probe:
            return
        heaters=self.printer.lookup_object("heaters")
        now=self.printer.get_reactor().monotonic()
        for name in ("extruder","heater_bed"):
            st=heaters.lookup_heater(name).get_status(now)
            temp,target=st["temperature"],st["target"]
            if (not math.isfinite(temp) or not math.isfinite(target)
                or target!=0 or temp>self.cold_max_temp or temp<=0):
                raise ValueError("%s must be off and cooled to <= %.1f C (actual %.1f, target %.1f)"%
                                 (name,self.cold_max_temp,temp,target))

    def _restore_print_limits(self,clear=False):
        if getattr(self,"print_corner",None) is not None:
            rotary,corner,accel = self.print_corner
            rotary.instant_corner_v = corner
            rotary.gaxis_limit_accel = accel
            if clear:
                self.print_corner = None

    def invalidate(self,*args):
        if getattr(self,"job",None) is not None:
            self.job.abort()
        self.armed = False
        self.print_armed = False
        self._restore_print_limits()
        self.fault = "Homing, shutdown, disconnect or motor-off event"

    def _motor_state(self, print_time, enabled):
        if not enabled:
            self.invalidate()

    def _watch_motors(self, th):
        rotary = self.rotary
        enable = self.printer.lookup_object('stepper_enable')
        for stepper in list(th.get_kinematics().get_steppers())+(list(rotary.get_steppers()) if rotary is not None else []):
            name = stepper.get_name()
            tracker = enable.lookup_enable(name)
            if not tracker.is_motor_enabled():
                raise ValueError('Motor not enabled: '+name)
            if name not in self.watched_enables:
                tracker.register_state_callback(self._motor_state)
                self.watched_enables.add(name)

    def _objects(self):
        th = self.printer.lookup_object("toolhead")
        probe = self.printer.lookup_object("probe")
        helper = reviewed_helper(probe)
        self.rotary = None
        self.legacy_rotary = False
        idx = 4
        if not self.point_only:
            rotary = self.printer.lookup_object("manual_stepper "+self.rotary_name)
            self.rotary = rotary
            if isinstance(helper, LegacyBound):
                if self.intermediate_angles:
                    raise ValueError("Intermediate angles require native rotary registration")
                if (type(rotary).__name__ != "ManualStepper"
                    or git_blob(inspect.getfile(type(rotary))) != LEGACY_ROTARY_BLOB):
                    raise ValueError("Unreviewed legacy manual_stepper")
                self.legacy_rotary = True
            else:
                axes = th.get_extra_axes()
                if rotary not in axes or rotary.get_axis_gcode_id() != "A":
                    raise ValueError("Register configured rotary stepper as A first")
                idx = axes.index(rotary)
                if idx != 4:
                    raise ValueError("Rotary A must be the first extra axis after E")
        offsets = probe.get_offsets()
        if len(offsets) != 3 or not all(math.isfinite(v) for v in offsets):
            raise ValueError("Invalid probe offsets")
        if abs(offsets[0]) > 1e-6 or abs(offsets[1]) > 1e-6:
            raise ValueError("Only zero XY-offset nozzle probing supported")
        if self.printer.lookup_object("axis_twist_compensation",None) is not None:
            raise ValueError("Disable axis_twist_compensation for raw geometry")
        return th,probe,helper,idx,offsets[2]

    def _state(self,th,idx,require_clear=True):
        if self.printer.is_shutdown():
            raise ValueError("Printer shutdown")
        th.wait_moves()
        st = th.get_status(self.printer.get_reactor().monotonic())
        if not set("xyz").issubset(st["homed_axes"]):
            raise ValueError("XYZ must be homed")
        p = list(th.get_position())
        if self.point_only or self.legacy_rotary:
            if self.legacy_rotary:
                self.rotary.sync_print_time()
                th.wait_moves()
            p = p[:4] + [0. if self.point_only else self.rotary.get_position()[0]]
        if len(p) <= idx or not all(math.isfinite(v) for v in p):
            raise ValueError("Invalid toolhead position")
        if require_clear and p[2] < self.clearance-1e-5:
            raise ValueError("Current Z%.3f is below clearance_z=%.3f. "
                             "Stage at the verified clearance Z before retrying." %
                             (p[2],self.clearance))
        return p,st

    def _bounds(self,point,zoffset,helper,st, start_z=None):
        x,y,expected,a = point
        if not all(math.isfinite(v) for v in point):
            raise ValueError("Nonfinite point")
        if not (self.xmin <= x <= self.xmax and self.ymin <= y <= self.ymax):
            raise ValueError("Point outside reviewed XY envelope")
        lo = expected + zoffset - self.window
        hi = expected + zoffset + self.window
        floor = max(self.floor,helper.z_min_position)
        if lo < floor:
            setting = ("safe_min_z" if self.floor >= helper.z_min_position
                       else "probe minimum Z")
            raise ValueError("Contact window at X%.3f Y%.3f A%.3f ends at raw Z%.3f, "
                             "below %s=%.3f. Review contact_window and the expected "
                             "contact Z before changing the lower limit." %
                             (x,y,a,lo,setting,floor))
        if hi >= self.clearance:
            raise ValueError("Contact window at X%.3f Y%.3f A%.3f reaches raw Z%.3f, "
                             "which must be below clearance_z=%.3f. Review clearance_z "
                             "against the fixture sweep, and check radius, shaft_z "
                             "and contact_window against the measured geometry." %
                             (x,y,a,hi,self.clearance))
        if (self.clearance if start_z is None else start_z)-lo > self.max_travel:
            raise ValueError("Probe travel exceeds configured maximum")
        mn,mx = st["axis_minimum"],st["axis_maximum"]
        if not (mn[0]<=x<=mx[0] and mn[1]<=y<=mx[1]
                and mn[2]<=lo and self.clearance<=mx[2]):
            raise ValueError("Point outside kinematic limits")
        return lo

    def _approach_z(self,point,zoffset):
        # Stay above the high end of the accepted contact window by the
        # configured margin, unless ordinary clearance is already lower.
        return min(self.clearance,
                   point[2]+zoffset+self.window+self.approach_clearance)

    def _preflight(self):
        self._validate_settings(self.settings,complete=True)
        self._cold_check()
        mesh=self.printer.lookup_object("bed_mesh",None)
        if mesh is not None and mesh.get_mesh() is not None:
            raise ValueError("Clear active flat-bed mesh with BED_MESH_CLEAR")
        th,probe,helper,idx,offset = self._objects()
        p,st = self._state(th,idx)
        for point in self.points:
            self._bounds(point,offset,helper,st,
                         self._approach_z(point,offset))
        rotary = self.rotary
        if rotary is not None:
            if self.legacy_rotary and not (-.002 <= p[idx] <= 270.002):
                raise ValueError("Legacy rotary must remain in approved 0..270 degree arc")
            for a in sorted({point[3] for point in self.points}):
                lo,hi = getattr(rotary,"pos_min",None),getattr(rotary,"pos_max",None)
                if ((lo is not None and a < lo) or (hi is not None and a > hi)):
                    raise ValueError("Scan A outside configured rotary limits")
        return th,probe,helper,idx,offset,p,st

    def check(self,gcmd):
        try:
            _,_,_,idx,offset,p,_ = self._preflight()
        except (ValueError,AttributeError,OSError,KeyError,TypeError) as e:
            raise gcmd.error(str(e))
        gcmd.respond_info("CYL_CHECK: reviewed probe API, %d nominal points; "
                           "A index=%d A=%.4f Z=%.4f Z offset=%.4f. "
                          "Software checks only; operator must verify entire swept envelope."
                          %(len(self.points),idx,p[idx],p[2],offset))

    def dry_run(self,gcmd):
        """Report the planned extremes without requiring homing or moving."""
        try:
            self._validate_settings(self.settings,complete=True)
            if not self.points:
                raise ValueError("Rotary geometry is not configured")
            probe=self.printer.lookup_object("probe")
            offsets=probe.get_offsets()
            if len(offsets)!=3 or not all(math.isfinite(v) for v in offsets):
                raise ValueError("Invalid probe offsets")
            zoff=offsets[2]
            th=self.printer.lookup_object("toolhead")
            st=th.get_status(self.printer.get_reactor().monotonic())
            amin,amax=st["axis_minimum"],st["axis_maximum"]
            def pick(key,which):
                return min(self.points,key=key) if which=="min" else max(self.points,key=key)
            extremes={
                "X_MIN":pick(lambda p:p[0],"min"),
                "X_MAX":pick(lambda p:p[0],"max"),
                "Y_MIN":pick(lambda p:p[1],"min"),
                "Y_MAX":pick(lambda p:p[1],"max"),
                "CONTACT_Z_MIN":pick(lambda p:p[2],"min"),
                "CONTACT_Z_MAX":pick(lambda p:p[2],"max"),
            }
            endpoints=[(p,p[2]+zoff-self.window,p[2]+zoff+self.window)
                       for p in self.points]
            approach_zs=[self._approach_z(p,zoff) for p in self.points]
            # Compare plans at nominal trigger heights and requested feeds.
            # Include both legs to full clearance and all inter-point travel.
            descent=sum(z-p[2]-zoff for z,p in zip(approach_zs,self.points))
            lift=sum(2*(self.clearance-z) for z in approach_zs)+descent
            xy=sum(math.hypot(p[0]-q[0],p[1]-q[1])
                   for p,q in zip(self.points,self.points[1:]))
            rotation=sum(abs(p[3]-q[3]) for p,q in zip(self.points,self.points[1:]))
            seconds=(descent/self.probe_speed+lift/self.z_speed+
                     xy/self.xy_speed+rotation/self.a_speed)
            low=min(endpoints,key=lambda row:row[1])
            high=max(endpoints,key=lambda row:row[2])
            angles=sorted({point[3] for point in self.points})
            lines=["CYL_DRY_RUN: NO MOTION; %d points; angles %s deg"%
                   (len(self.points),", ".join("%g"%a for a in angles)),
                   "Configured clearance Z=%.3f; probe offset Z=%.3f; window=%.3f"%
                   (self.clearance,zoff,self.window),
                   "Per-point conformal approach Z range=[%.3f, %.3f]; configured margin above accepted window=%.3f"%
                   (min(approach_zs),max(approach_zs),self.approach_clearance),
                   "Nominal feed-only %.1f s (probe %.1f mm, other Z %.1f mm, XY %.1f mm, A %.1f deg). Excludes staging, machine caps, acceleration and waits."%
                   (seconds,descent,lift,xy,rotation),
                   "XY limits X[%.3f, %.3f] Y[%.3f, %.3f]; machine XYZ limits X[%.3f, %.3f] Y[%.3f, %.3f] Z[%.3f, %.3f]"%
                   (self.xmin,self.xmax,self.ymin,self.ymax,
                    amin[0],amax[0],amin[1],amax[1],amin[2],amax[2])]
            for name,p in extremes.items():
                lines.append("%s: X%.3f Y%.3f Z%.3f A%.1f"%
                             ((name,*p)))
            lines.append("LOW_TRIGGER_END: X%.3f Y%.3f expectedZ=%.3f A%.1f rawZ=%.3f; travel from clearance %.3f, from approach %.3f"%
                         (low[0][0],low[0][1],low[0][2],low[0][3],low[1],
                          self.clearance-low[1],
                          self._approach_z(low[0],zoff)-low[1]))
            lines.append("HIGH_TRIGGER_END: X%.3f Y%.3f expectedZ=%.3f A%.1f rawZ=%.3f"%
                         (high[0][0],high[0][1],high[0][2],high[0][3],high[2]))
            outside_config=0
            outside_machine=0
            for p in self.points:
                if not (self.xmin<=p[0]<=self.xmax and self.ymin<=p[1]<=self.ymax):
                    outside_config+=1
                if not (amin[0]<=p[0]<=amax[0] and amin[1]<=p[1]<=amax[1]
                        and amin[2]<=p[2]+zoff-self.window
                        and self.clearance<=amax[2]):
                    outside_machine+=1
            issues=[]
            rotary=self.printer.lookup_object("manual_stepper "+self.rotary_name,None)
            a_min=getattr(rotary,"pos_min",None)
            a_max=getattr(rotary,"pos_max",None)
            if ((a_min is not None and angles[0]<a_min)
                or (a_max is not None and angles[-1]>a_max)):
                issues.append("scan A outside configured rotary limits")
            if outside_config:
                issues.append("%d points outside configured XY bounds"%outside_config)
            if outside_machine:
                issues.append("%d points outside machine XYZ limits"%outside_machine)
            if low[1]<self.floor:
                issues.append("lowest raw probe endpoint is below safe_min_z=%.3f"%self.floor)
            lowest_approach=self._approach_z(low[0],zoff)
            if lowest_approach-low[1]>self.max_travel:
                issues.append("probe travel from conformal approach exceeds MAX_PROBE_TRAVEL")
            if high[2]>=self.clearance:
                issues.append("highest raw probe endpoint must be below clearance_z=%.3f"%
                              self.clearance)
            lines.append("Dry bounds: "+("PASS" if not issues else "REVIEW: "+"; ".join(sorted(set(issues)))))
            lines.append("This report checks configured coordinates only; inspect physical clearance and miss-safe endpoints before arming.")
        except (ValueError,AttributeError,OSError,KeyError,TypeError) as e:
            raise gcmd.error(str(e))
        gcmd.respond_info("\n".join(lines))

    def arm(self,gcmd):
        if self.print_corner is not None:
            raise gcmd.error("Finish the rotary print before arming the scanner")
        self.print_armed = False
        self.armed = False
        if gcmd.get_int("CONFIRM",0) != 1:
            raise gcmd.error("CONFIRM=1 asserts physical A index zero and reviewed clearance/envelope")
        try:
            th,_,_,idx,offset,p,st = self._preflight()
            self._watch_motors(th)
            if abs(p[idx]) > .001:
                raise ValueError("Arm requires physically indexed A=0")
        except (ValueError,AttributeError,OSError,KeyError,TypeError) as e:
            raise gcmd.error(str(e))
        if self.rows and not gcmd.get_int("RESET",0,minval=0,maxval=1):
            raise gcmd.error("Dump existing rows before ARM RESET=1")
        self.rows = []
        self.loaded_scan = None
        self.index = 0
        self.test_passed = False
        self.fault = None
        self.armed = True
        gcmd.respond_info("CYL_ARM: armed; first use CYL_TEST_POINT")

    def home(self,gcmd):
        """Run the owner-reviewed installed-fixture route and one point test."""
        if self.print_corner is not None:
            raise gcmd.error("Finish the rotary print before homing")
        if gcmd.get_int("CONFIRM",0,minval=0,maxval=1) != 1:
            raise gcmd.error("Use CYL_HOME CONFIRM=1 EXPECTED_Z=<contact Z> after inspecting the fixture")
        try:
            expected_z=gcmd.get_float("EXPECTED_Z")
        except Exception:
            raise gcmd.error("EXPECTED_Z=<reviewed nozzle-contact Z> is required")
        if not math.isfinite(expected_z):
            raise gcmd.error("EXPECTED_Z must be finite")
        if self.rows:
            raise gcmd.error("Dump existing samples before CYL_HOME; it re-indexes and resets the scan")
        if self.armed:
            raise gcmd.error("CYL_HOME requires a disarmed scanner")
        if not self.fixture_installed or not self.allow_fixture_g28:
            values=dict(self.settings)
            values.update(fixture_installed=True,point_only=False,cold_probe=True,
                          allow_fixture_g28=True)
            try:
                self._apply_settings(values)
            except ValueError as e:
                raise gcmd.error(str(e))
        if self.point_only:
            raise gcmd.error("CYL_HOME requires rotary mode (POINT_ONLY=0)")
        try:
            self._validate_settings(self.settings,complete=True)
        except ValueError as e:
            raise gcmd.error(str(e))
        self.armed=False
        self.test_passed=False
        self.fault=None
        # This is the physically reviewed route: homing ends at the park
        # location; lift vertically before any horizontal travel.
        self.gcode.run_script_from_command(
            "MANUAL_STEPPER STEPPER=%s GCODE_AXIS="%self.rotary_name)
        self.gcode.run_script_from_command("G28")
        self.gcode.run_script_from_command("G90")
        self.gcode.run_script_from_command("G0 Z175")
        self.gcode.run_script_from_command("G0 X235 Y25")
        # Establish rotary zero while stationary, then register its native A
        # axis using the operator's configured limits.
        self.gcode.run_script_from_command(
            "MANUAL_STEPPER STEPPER=%s ENABLE=1 SET_POSITION=0"%self.rotary_name)
        self.gcode.run_script_from_command(
            "MANUAL_STEPPER STEPPER=%s GCODE_AXIS=A LIMIT_VELOCITY=%s LIMIT_ACCEL=%s"%
            (self.rotary_name,self.a_speed,self.a_accel))
        self.arm(self.gcode.create_gcode_command("CYL_ARM","",{"CONFIRM":"1"}))
        self.test_point(self.gcode.create_gcode_command(
            "CYL_TEST_POINT","",{"EXPECTED_Z":str(expected_z)}))

    def disarm(self,gcmd):
        if getattr(self,"job",None) is not None and self.print_corner is None:
            self.job.abort()
        self.armed = False
        gcmd.respond_info("CYL_DISARM: disarmed; no motion")

    def _require_armed(self):
        if not self.armed:
            raise ValueError("Not armed; inspect state and re-index before rearming")

    def _rotate(self,th,idx,a):
        if self.point_only:
            raise ValueError("Point-only mode cannot rotate")
        if self.legacy_rotary:
            if a not in ANGLES:
                raise ValueError("Legacy rotation outside reviewed scan angles")
            self.rotary.do_move(a,self.a_speed,self.a_accel,sync=True)
        else:
            th.manual_move([None]*idx+[a],self.a_speed)
        th.wait_moves()

    def _measure(self,gcmd,point,move):
        self._require_armed()
        th,probe,helper,idx,offset,p,st = self._preflight()
        x,y,expected,a = point
        lo = self._bounds(point,offset,helper,st,
                          self._approach_z(point,offset))
        # Explicitly single sample first-test mode, no automatic retries.
        cmd = self.gcode.create_gcode_command("CYL_BOUNDED_PROBE","",{
            "PROBE_SPEED":str(self.probe_speed),"SAMPLES":"1",
            "SAMPLES_TOLERANCE_RETRIES":"0"})
        if move:
            # Only move between points with nozzle at reviewed clearance.
            th.manual_move([None,None,self.clearance],self.z_speed)
            th.wait_moves()
            self._require_armed()
            self._rotate(th,idx,a)
            self._require_armed()
            th.manual_move([x,y,None],self.xy_speed)
            th.wait_moves()
        p,_ = self._state(th,idx,False)
        self._require_armed()
        if max(abs(p[0]-x),abs(p[1]-y),abs(p[idx]-a)) > .002:
            raise ValueError("Unexpected XY/A before probe")
        approach_z=self._approach_z(point,offset)
        if p[2] > approach_z+.001:
            th.manual_move([None,None,approach_z],self.z_speed)
            th.wait_moves()
            p,_ = self._state(th,idx,False)
            self._require_armed()
        self._bounds(point,offset,helper,st,p[2])
        self._cold_check()
        self.cold_probe_active = self.cold_probe
        try:
            result = bounded_probe(probe,helper,cmd,lo)
        finally:
            self.cold_probe_active = False
        self._cold_check()
        self._require_armed()
        # Older native sessions report trigger coordinates, not bed contact.
        xyz = ((result[0],result[1],result[2]-offset) if isinstance(helper,LegacyBound)
               else (result.bed_x,result.bed_y,result.bed_z))
        if not all(math.isfinite(v) for v in xyz):
            raise ValueError("Nonfinite probe result")
        p,_ = self._state(th,idx,False)
        dx,dy,da=xyz[0]-x,xyz[1]-y,p[idx]-a
        if max(abs(dx),abs(dy)) > PROBE_XY_TOLERANCE or abs(da)>A_POSITION_TOLERANCE:
            raise ValueError("Unexpected XY/A after probe: "
                "target X=%.6f Y=%.6f A=%.6f; result X=%.6f Y=%.6f A=%.6f; "
                "delta X=%.6f Y=%.6f A=%.6f; XY tolerance=%.3f A tolerance=%.3f"%
                (x,y,a,xyz[0],xyz[1],p[idx],dx,dy,da,
                 PROBE_XY_TOLERANCE,A_POSITION_TOLERANCE))
        if abs(xyz[2]-expected) > self.window:
            raise ValueError("Contact outside reviewed prediction window")
        th.manual_move([None,None,self.clearance],self.z_speed)
        th.wait_moves()
        self._require_armed()
        self._state(th,idx)
        return (*xyz,a)

    def _fail(self,gcmd,e):
        self.armed = False
        self.fault = str(e)
        raise gcmd.error("CYL fault; no automatic recovery motion: "+str(e))

    def test_point(self,gcmd):
        # Test at current XY/A; explicit predicted nozzle-contact Z required.
        try:
            self._require_armed()
            th,_,_,idx,_,p,_ = self._preflight()
            expected = gcmd.get_float("EXPECTED_Z")
            row = self._measure(gcmd,(p[0],p[1],expected,p[idx]),False)
        except Exception as e:
            self._fail(gcmd,e)
        self.test_passed = True
        gcmd.respond_info("CYL_TEST_POINT: %.6f,%.6f,%.6f,%.6f"%row)

    def run(self,gcmd):
        if self.point_only:
            raise gcmd.error("Point-only mode: automated scan disabled")
        count = gcmd.get_int("COUNT",1,minval=1,maxval=len(self.points))
        if count > 1 and gcmd.get_int("CONFIRM",0) != 1:
            raise gcmd.error("Multiple points require CONFIRM=1")
        try:
            self._require_armed()
            if not self.test_passed:
                raise ValueError('Run successful CYL_TEST_POINT after ARM first')
            for _ in range(min(count,len(self.points)-self.index)):
                row = self._measure(gcmd,self.points[self.index],True)
                self.rows.append(row)
                self.index += 1
                gcmd.respond_info("CYL_SCAN %d/%d: %.6f,%.6f,%.6f,%.6f" %
                                  (self.index,len(self.points),*row))
        except Exception as e:
            self._fail(gcmd,e)
        if self.index == len(self.points):
            self.armed = False
            gcmd.respond_info("CYL_SCAN complete; disarmed; dump CSV")

    def status(self,gcmd):
        gcmd.respond_info("CYL_SCAN armed=%s test_passed=%s points=%d/%d fault=%s" %
                          (self.armed,self.test_passed,self.index,len(self.points),self.fault))
        if self.loaded_scan:
            gcmd.respond_info("CYL_SCAN_LOAD active: %s"%self.loaded_scan["path"])

    def dump(self,gcmd):
        loaded = self.loaded_scan
        rows = loaded["rows"] if loaded else self.rows
        csv_text = "x,y,z,a\n"+"".join(
            ",".join("%.9f"%v for v in row)+"\n" for row in rows)
        filename = gcmd.get("FILE",None)
        if gcmd.get_int("CONSOLE_ONLY",0,minval=0,maxval=1):
            if filename is not None:
                raise gcmd.error("Choose FILE or CONSOLE_ONLY=1")
            gcmd.respond_info(csv_text.rstrip("\n"))
            return
        if not rows:
            raise gcmd.error("No scan rows to save")
        try:
            if filename is None:
                directory = scan_path("~/cyl-probe-data")
                os.makedirs(directory,exist_ok=True)
                stream = tempfile.NamedTemporaryFile(mode="w",newline="",dir=directory,
                                                     prefix="scan-",suffix=".csv",delete=False)
            else:
                stream = open(scan_path(filename),"x",newline="")
            with stream:
                stream.write(csv_text)
        except OSError as error:
            raise gcmd.error("CYL_SCAN_DUMP failed: "+str(error))
        if filename is None:
            gcmd.respond_info(csv_text.rstrip("\n"))
        gcmd.respond_info("CYL_SCAN_DUMP saved %d rows to %s"%(len(rows),stream.name))

    def load_scan(self,gcmd):
        if self.armed:
            raise gcmd.error("Disarm before loading a scan")
        filename = gcmd.get("FILE",None)
        if gcmd.get_int("CLEAR",0,minval=0,maxval=1):
            if filename is not None:
                raise gcmd.error("Choose FILE or CLEAR=1")
            self.loaded_scan = None
            gcmd.respond_info("CYL_SCAN_LOAD cleared; using the live scan buffer")
            return
        if not filename:
            raise gcmd.error("CYL_SCAN_LOAD FILE=/path/to/scan.csv is required")
        path = scan_path(filename)
        try:
            rows = read_scan_csv(path)
            seed = tuple(gcmd.get_float("SEED_"+axis,value) for axis,value in zip(
                "XYZ",(self.transition_x,self.shaft_y,self.shaft_z)))
            if not all(value is not None and math.isfinite(value) for value in seed):
                raise ValueError("A finite XYZ shaft seed is required")
            direction = gcmd.get_int("AXIAL_DIRECTION",self.axial_direction)
            if direction not in (-1,1):
                raise ValueError("AXIAL_DIRECTION must be -1 or 1")
        except (OSError,ValueError,csv.Error) as error:
            raise gcmd.error("CYL_SCAN_LOAD failed: "+str(error))
        self.loaded_scan = {"rows":rows,"seed":seed,"axial_direction":direction,"path":path,
                            "radius_mm":self.radius,"taper_deg":self.taper_angle}
        gcmd.respond_info("CYL_SCAN_LOAD loaded %d rows from %s; recorded angles used for diagnostics"
                          %(len(rows),path))

    def fit_scan(self,gcmd):
        """Run the diagnostic over buffered rows or a saved CSV dump."""
        try:
            repo_root=os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
            if repo_root not in sys.path:
                sys.path.insert(0,repo_root)
            from cyl_probe.calibration import fit
            import numpy as np
            csv_path=gcmd.get("FILE",None)
            loaded = self.loaded_scan if csv_path is None else None
            if csv_path is None:
                rows=loaded["rows"] if loaded else self.rows
                source="loaded CSV "+loaded["path"] if loaded else "buffered scan"
            else:
                path = scan_path(csv_path)
                rows = read_scan_csv(path)
                source="CSV file %s"%path
            if len(rows)<44:
                raise ValueError("CYL_FIT requires at least 44 samples")
            seed_default = loaded["seed"] if loaded else (self.transition_x,self.shaft_y,self.shaft_z)
            seed=np.array([gcmd.get_float("SEED_"+axis,value)
                           for axis,value in zip("XYZ",seed_default)],dtype=float)
            max_rms=gcmd.get_float("MAX_RMS",.10)
            max_error=gcmd.get_float("MAX_ERROR",.30)
            geometry = dict(radius_mm=self.radius,taper_deg=self.taper_angle)
            if loaded:
                geometry = {key:loaded[key] for key in geometry}
            points=np.asarray(rows,dtype=float)
            report_direction=loaded["axial_direction"] if loaded else self.axial_direction
            if report_direction == -1:
                # Fit's canonical frame points from collar toward the narrow
                # end along +X. Reflect X and A to preserve that convention.
                points=points.copy()
                points[:,0]*=-1.
                points[:,3]*=-1.
                seed=seed.copy()
                seed[0]*=-1.
            if gcmd.get_int("HOLDOUT_INTERMEDIATE",0,minval=0,maxval=1):
                # Compare intermediate angles to the cardinal-angle fit before
                # allowing those samples to influence the geometry.
                held_out=np.isin(np.abs(points[:,3]),INTERMEDIATE_ANGLES)
                if not held_out.any():
                    raise ValueError("No intermediate-angle samples to validate")
                model,report=fit(points[~held_out],seed,max_rms,max_error,**geometry)
                errors=model.residuals(points[held_out])
                report["intermediate_angle_holdout"]={
                    "sample_count":int(held_out.sum()),
                    "angles_deg":np.unique(np.abs(points[held_out,3])).tolist(),
                    "rms_mm":float(np.sqrt(np.mean(errors**2))),
                    "max_abs_mm":float(np.max(np.abs(errors))),
                }
            else:
                _,report=fit(points,seed,max_rms,max_error,**geometry)
            if report_direction == -1:
                for key in ("shaft_origin_mm","transition_center_a0_mm",
                            "shaft_direction","mandrel_direction_a0"):
                    report[key][0]*=-1.
                report["shaft_reference_x_mm"]*=-1.
                report["axial_direction"]=-1
                report.pop("parameters",None)
            else:
                report["axial_direction"]=1
            report["source"]=source
            gcmd.respond_info("CYL_FIT diagnostic only; no motion or file writes:\n"+
                              json.dumps(report,indent=2,allow_nan=False))
        except Exception as e:
            raise gcmd.error("CYL_FIT failed: "+str(e))


def load_config(config):
    return CylProbeScan(config)
