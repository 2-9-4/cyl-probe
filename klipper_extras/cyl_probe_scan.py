"""Experimental bounded rotary probing for upstream PrinterProbe.
No external dependencies. Only explicit CYL_* commands move hardware.
"""
import hashlib
import inspect
import math

# Reviewed upstream git blob; do not relax without reviewing probe internals.
PROBE_BLOB = "b295dac262679e260a0dfc4ad09e3d27bba055eb"
LEGACY_PROBE_BLOB = "c467e181e4d54e3c656e57897912cef2c7459baa"
LEGACY_ROTARY_BLOB = "40db4a50316ec2746b0f392644d9cb141d25659c"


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
STATIONS = (-10., -5., 0., 5., 30., 75., 135., 200.)
ANGLES = (0., 90., 180., 270.)
FRACTIONS = (-.50, -.33, -.17, 0., .17, .33, .50)


def nominal_plan(center):
    x,y,z = center
    for a in ANGLES:
        for t in STATIONS:
            r = 60. - math.tan(math.radians(5))*max(0.,t)
            for f in FRACTIONS:
                yield (x+t,y+r*f,z+r*math.sqrt(1-f*f),a)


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
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object("gcode")
        self.point_only = config.getboolean("point_only", False)
        self.center = ((0.,0.,0.) if self.point_only else
                       tuple(config.getfloat(k) for k in
                             ("transition_x","shaft_y","shaft_z")))
        self.xmin,self.xmax,self.ymin,self.ymax = (
            config.getfloat(k) for k in ("x_min","x_max","y_min","y_max"))
        self.clearance = config.getfloat("clearance_z")
        self.floor = config.getfloat("safe_min_z")
        self.window = config.getfloat("contact_window", above=0., maxval=5.)
        self.max_travel = config.getfloat("max_probe_travel", above=0.)
        self.xy_speed = config.getfloat("xy_speed", 15., above=0., maxval=50.)
        self.z_speed = config.getfloat("z_speed", 3., above=0., maxval=10.)
        self.a_speed = config.getfloat("a_speed", 15., above=0., maxval=60.)
        self.probe_speed = config.getfloat("probe_speed", 2., above=0., maxval=5.)
        self.rotary_name = config.get("rotary_stepper", "rotary")
        vals = (*self.center,self.xmin,self.xmax,self.ymin,self.ymax,
                self.clearance,self.floor,self.window,self.max_travel,
                self.xy_speed,self.z_speed,self.a_speed,self.probe_speed)
        if not all(math.isfinite(v) for v in vals) or not (
            self.xmin < self.xmax and self.ymin < self.ymax
            and self.floor < self.clearance):
            raise config.error("Invalid cyl_probe_scan envelope")
        self.points = [] if self.point_only else list(nominal_plan(self.center))
        self.a_accel = config.getfloat("a_accel", 30., above=0., maxval=180.)
        if not math.isfinite(self.a_accel):
            raise config.error("Invalid rotary acceleration")
        self.rotary = None
        self.legacy_rotary = False
        self.rows = []
        self.index = 0
        self.armed = False
        self.test_passed = False
        self.watched_enables = set()
        self.fault = None
        for event in ("klippy:shutdown","stepper_enable:motor_off",
                      "klippy:disconnect","homing:home_rails_begin"):
            self.printer.register_event_handler(event,self.invalidate)
        for name,func in (
            ("CYL_CHECK",self.check),("CYL_ARM",self.arm),
            ("CYL_DISARM",self.disarm),("CYL_TEST_POINT",self.test_point),
            ("CYL_SCAN_RUN",self.run),("CYL_SCAN_STATUS",self.status),
            ("CYL_SCAN_DUMP",self.dump)):
            self.gcode.register_command(name,func)

    def invalidate(self,*args):
        self.armed = False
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
                if (type(rotary).__name__ != "ManualStepper"
                    or git_blob(inspect.getfile(type(rotary))) != LEGACY_ROTARY_BLOB):
                    raise ValueError("Unreviewed legacy manual_stepper")
                self.legacy_rotary = True
            else:
                axes = th.get_extra_axes()
                if rotary not in axes or rotary.get_axis_gcode_id() != "A":
                    raise ValueError("Register configured rotary stepper as A first")
                idx = axes.index(rotary)
                if idx < 4:
                    raise ValueError("Unexpected A index")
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
            raise ValueError("Manually move to verified clearance Z first")
        return p,st

    def _bounds(self,point,zoffset,helper,st, start_z=None):
        x,y,expected,a = point
        if not all(math.isfinite(v) for v in point):
            raise ValueError("Nonfinite point")
        if not (self.xmin <= x <= self.xmax and self.ymin <= y <= self.ymax):
            raise ValueError("Point outside reviewed XY envelope")
        lo = expected + zoffset - self.window
        hi = expected + zoffset + self.window
        if lo < max(self.floor,helper.z_min_position) or hi >= self.clearance:
            raise ValueError("Contact window outside reviewed Z envelope")
        if (self.clearance if start_z is None else start_z)-lo > self.max_travel:
            raise ValueError("Probe travel exceeds configured maximum")
        mn,mx = st["axis_minimum"],st["axis_maximum"]
        if not (mn[0]<=x<=mx[0] and mn[1]<=y<=mx[1]
                and mn[2]<=lo and self.clearance<=mx[2]):
            raise ValueError("Point outside kinematic limits")
        return lo

    def _preflight(self):
        th,probe,helper,idx,offset = self._objects()
        p,st = self._state(th,idx)
        for point in self.points:
            self._bounds(point,offset,helper,st)
        rotary = self.rotary
        if rotary is not None:
            if self.legacy_rotary and not (-.002 <= p[idx] <= 270.002):
                raise ValueError("Legacy rotary must remain in approved 0..270 degree arc")
            for a in ANGLES:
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

    def arm(self,gcmd):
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
        self.index = 0
        self.test_passed = False
        self.fault = None
        self.armed = True
        gcmd.respond_info("CYL_ARM: armed; first use CYL_TEST_POINT")

    def disarm(self,gcmd):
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
        lo = self._bounds(point,offset,helper,st,p[2] if not move else None)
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
        p,_ = self._state(th,idx)
        self._require_armed()
        if max(abs(p[0]-x),abs(p[1]-y),abs(p[idx]-a)) > .002:
            raise ValueError("Unexpected XY/A before probe")
        self._bounds(point,offset,helper,st,p[2])
        result = bounded_probe(probe,helper,cmd,lo)
        self._require_armed()
        # Older native sessions report trigger coordinates, not bed contact.
        xyz = ((result[0],result[1],result[2]-offset) if isinstance(helper,LegacyBound)
               else (result.bed_x,result.bed_y,result.bed_z))
        if not all(math.isfinite(v) for v in xyz):
            raise ValueError("Nonfinite probe result")
        p,_ = self._state(th,idx,False)
        if max(abs(xyz[0]-x),abs(xyz[1]-y),abs(p[idx]-a)) > .002:
            raise ValueError("Unexpected XY/A after probe")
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

    def dump(self,gcmd):
        gcmd.respond_info("x,y,z,a\n"+"\n".join(
            ",".join("%.9f"%v for v in row) for row in self.rows))


def load_config(config):
    return CylProbeScan(config)
