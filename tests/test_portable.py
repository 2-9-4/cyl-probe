"""Reusable file regressions, including Klipper's actual virtual SD dispatcher."""
from contextlib import nullcontext
from io import StringIO
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS
import time

import numpy as np
import pytest

from cyl_probe.calibration import fit_machine
from cyl_probe.fixtures import synthetic
from cyl_probe.portable import decode_job, encode_job, main, prepare
from cyl_probe.print_export import executable_gcode
from cyl_probe.toolpath import (Process, compile_job, job_from_dict, limits_from_dict,
                               model_from_profile, read_object)
from klipper_extras.cyl_probe_scan import CylProbeScan

EXAMPLES = Path(__file__).resolve().parents[1]/"examples"
LIMITS = EXAMPLES/"rotary-limits.synthetic.json"
SOURCE = read_object(EXAMPLES/"grid.cylpath.json")
TARGETS = dict(hotend=210, bed=50, later_hotend=205, later_bed=0)
TREE = os.environ.get("CYL_PROBE_TEST_KLIPPER_TREE")
native = pytest.mark.skipif(not TREE, reason="Set CYL_PROBE_TEST_KLIPPER_TREE for native SD tests")


def snapshot():
    return dict(printer=dict(kinematics="corexy", max_velocity=300., max_accel=2600.),
                extruder=dict(nozzle_diameter=.4, filament_diameter=1.75,
                              min_extrude_temp=170, max_temp=280),
                bed=dict(max_temp=110),
                rotary=dict(limit_velocity=60., limit_accel=300., accel=300.,
                            surface_radius_max=60.), xyz_limits=[[0.,400.]]*3)


def scan(direction=1, concentric=False, **geometry):
    _, points = synthetic(concentric=concentric, **geometry)
    if direction == -1:
        points[:,0] = 400-points[:,0]
        points[:,3] *= -1
    return dict(rows=points.tolist(), seed=[115 if direction==1 else 285,150,75],
                axial_direction=direction, **geometry)


def file_job(tmp_path, options=None):
    path = tmp_path/"test.rotary.gcode"
    data = encode_job(SOURCE, options or {}, TARGETS)
    path.write_bytes(data)
    digest = data.splitlines()[0].split(b"=")[1].decode()
    return path, digest


def test_file_contains_no_machine_moves_or_fit(tmp_path):
    path,digest = file_job(tmp_path, dict(layers=2, uniform_speed=True))
    data = path.read_bytes()
    assert all(line.startswith((b"CYL_JOB_BEGIN ",b"CYL_JOB_STEP ")) for line in data.splitlines())
    recipe,steps = decode_job(path,digest)
    assert steps+1 == len(data.splitlines())
    assert recipe == dict(version=1,source=SOURCE,targets=TARGETS,
                          options=dict(layers=2,uniform_speed=True))
    for broken in (data[:-40],data+b"G1 X99\n",data.replace(b"I=1 ",b"I=2 "),
                   data.replace(b";",b";X",1)):
        path.write_bytes(broken)
        with pytest.raises(ValueError):
            decode_job(path,digest)


@pytest.mark.parametrize("direction",[1,-1])
def test_same_file_refits_and_matches_fixed_export(tmp_path,monkeypatch,direction):
    recipe,_ = decode_job(*file_job(tmp_path))
    monkeypatch.setattr("cyl_probe.portable.audit_gcode",lambda *a: {"stock_rejections":{}})
    limits = limits_from_dict(read_object(LIMITS))
    outputs = []
    geometry = dict(radius_mm=60.4,taper_deg=5.)
    for concentric in (True,False):
        current = scan(direction,concentric,**geometry)
        info,commands = prepare(recipe,current,limits,snapshot(),None)
        profile = fit_machine(current["rows"],current["seed"],direction,**geometry)
        model = model_from_profile(profile)
        dry = compile_job(job_from_dict(SOURCE),model,limits,rotary_radius=60.,process=Process(purge_cuff=True))
        expected = executable_gcode(dry,model,a_accel=300.,**TARGETS)
        assert commands == expected.split("\n",1)[1]
        assert commands.count("\n") == info["commands"]
        assert commands.count("M104 S205\nM140 S0") == 1
        outputs.append((info["profile"],commands))
    assert outputs[0][0] != outputs[1][0] and outputs[0][1] != outputs[1][1]


def test_preflight_fails_closed(tmp_path,monkeypatch):
    recipe,_ = decode_job(*file_job(tmp_path))
    current = scan()
    limits = limits_from_dict(read_object(LIMITS))
    with pytest.raises(ValueError,match="44"):
        prepare(recipe,dict(current,rows=current["rows"][:10]),limits,snapshot(),None)
    rows = np.array(current["rows"])
    rows[0,2] += 1
    with pytest.raises(ValueError,match="Rejected rotary fit"):
        prepare(recipe,dict(current,rows=rows),limits,snapshot(),None)
    with pytest.raises(ValueError,match="temperature"):
        prepare(dict(recipe,targets={"hotend":300}),current,limits,snapshot(),None)
    monkeypatch.setattr("cyl_probe.portable.audit_gcode",lambda *a: {"stock_rejections":{"A":1}})
    with pytest.raises(ValueError,match="Planner rejected"):
        prepare(recipe,current,limits,snapshot(),None)


def test_scan_first_precheck_uses_scanner_clearance(tmp_path,monkeypatch,capsys):
    path,digest = file_job(tmp_path,dict(z_offset=.1))
    doc = read_object(LIMITS)
    del doc["safe_z_mm"]
    limits = tmp_path/"limits.json"
    limits.write_text(json.dumps(doc))
    request = dict(path=str(path),digest=digest,limits=str(limits),settings=snapshot(),
                   scan_first_clearance=171.,check_only=True)
    monkeypatch.setattr("sys.stdin",StringIO(json.dumps(request)))
    main()
    assert json.loads(capsys.readouterr().out) == {"checked":True}


def test_scan_first_precheck_for_running_klipper(tmp_path,monkeypatch,capsys):
    path,digest = file_job(tmp_path,dict(z_offset=.1))
    request = dict(path=str(path),digest=digest,limits=str(LIMITS),settings=snapshot(),
                   scan_clearance=170.1)
    monkeypatch.setattr("sys.stdin",StringIO(json.dumps(request)))
    main()
    assert json.loads(capsys.readouterr().out) == {"checked":True}
    request["scan_clearance"] = 171.
    monkeypatch.setattr("sys.stdin",StringIO(json.dumps(request)))
    with pytest.raises(ValueError,match="safe_z_mm.*z_offset.*clearance_z"):
        main()


class Mutex(nullcontext):
    def test(self):
        return False


class Harness:
    """Use real Klipper G-code, SD work loop, GCodeMove, scanner and subprocess.
    Substitute hardware, reactor scheduling and device-specific configuration.
    """
    def __init__(self, path, monkeypatch):
        monkeypatch.syspath_prepend(str(Path(TREE)/"klippy"))
        import gcode
        import toolhead
        from extras.gcode_move import GCodeMove
        from extras.virtual_sdcard import VirtualSD
        self.path = path
        self.actions = []
        self.result = []
        self.reactor = NS(mutex=Mutex, NOW=0., NEVER=1e10, monotonic=time.monotonic,
                          pause=lambda when: time.sleep(.005) if when else None,
                          unregister_timer=lambda timer: None)
        self.objects = {}
        self.printer = NS(get_start_args=lambda:{},get_reactor=lambda:self.reactor,
                          register_event_handler=lambda *a:None,send_event=lambda *a:None,
                          lookup_object=self.objects.get)
        config = dict(point_only=False,fixture_installed=True,clearance_z=170.,
                      a_speed=60.,a_accel=300.,job_limits=str(LIMITS),
                      transition_x=115.,shaft_y=150.,shaft_z=75.)
        cfg = NS(get=config.get,getfloat=config.get,getint=config.get,getboolean=config.get,
                 get_printer=lambda:self.printer)
        self.gc = self.objects["gcode"] = gcode.GCodeDispatch(self.printer)
        self.gm = self.objects["gcode_move"] = GCodeMove(cfg)
        for name in ("M190","M109","M104","M140","M400","M107","TURN_OFF_HEATERS"):
            self.gc.register_command(name,lambda cmd:self.actions.append(cmd.get_commandline()))
        self.gc._handle_ready()
        rotary = NS(gaxis_limit_velocity=60., gaxis_limit_accel=300., instant_corner_v=1.)
        self.pos = [12.,13.,170.,0.,0.]
        self.th = self.objects["toolhead"] = NS(move=self.move,get_position=lambda:list(self.pos))
        self.gm._handle_ready()
        self.gm.axis_map["A"] = 4
        self.gm.base_position.append(0.)
        s = self.s = CylProbeScan(cfg)
        def motor_off(cmd):
            self.actions.append(cmd.get_commandline())
            s.invalidate()
        self.gc.register_command("M18",motor_off)
        s.rotary = rotary
        s._objects = lambda:(self.th,None,None,4,0.)
        s._watch_motors = lambda th:None
        s._state = lambda *args:(list(self.pos),dict(axis_minimum=[0.]*3,axis_maximum=[400.]*3))
        settings = snapshot()
        config = dict(printer=settings["printer"],extruder=settings["extruder"],
                      heater_bed=settings["bed"], **{"manual_stepper rotary":{"accel":300.}})
        self.objects["configfile"] = NS(get_status=lambda t:dict(settings=config))
        sd = self.sd = self.objects["virtual_sdcard"] = object.__new__(VirtualSD)
        sd.current_file = path.open()
        sd.file_size,sd.file_position = path.stat().st_size,0
        sd.work_timer,sd.must_pause_work,sd.cmd_from_sd = True,False,False
        sd.reactor,sd.gcode = self.reactor,self.gc
        sd.print_stats = NS(note_start=lambda:None, note_error=self.result.append,
                            note_pause=lambda:self.result.append("paused"),
                            note_complete=lambda:self.result.append("complete"))
        sd.on_error_gcode = NS(render=lambda:"TURN_OFF_HEATERS")

    def move(self, pos, speed):
        self.pos[:] = pos
        self.actions.append((tuple(pos),speed,getattr(self.th,"_cyl_probe_surface_distance",None)))

    def run(self):
        self.sd.work_handler(0.)
        if self.sd.current_file:
            self.sd.current_file.close()
        return self.result[-1]


@native
@pytest.mark.parametrize("mode",["loaded","scan_first","partial","disarmed","bad_pose","corrupt",
                                  "planner","probe_fault","invalidate","corrupt_scan_first","shifted_scan_first"])
def test_native_virtual_sd_start_to_finish(tmp_path,monkeypatch,mode):
    path,_ = file_job(tmp_path,dict(layers=2,z_offset=.1 if mode=="shifted_scan_first" else 0))
    h = Harness(path,monkeypatch)
    s = h.s
    if mode == "shifted_scan_first":
        # The job offset and the limits file disagree with the live scanner Z.
        s.clearance = h.pos[2] = 171.
    current = scan()
    if mode == "corrupt_scan_first":
        path.write_bytes(path.read_bytes()[:-60])
    if mode.endswith("scan_first") or mode == "probe_fault":
        s.armed = True
        s.points = current["rows"]
        with pytest.raises(h.gc.error,match="point test"):
            h.gc.run_script("CYL_PRINT_ARM CONFIRM=1 SCAN_FIRST=1")
        s.test_passed = True
        h.gc.run_script("CYL_PRINT_ARM CONFIRM=1 SCAN_FIRST=1")
        def measure(cmd, point, move):
            assert mode in ("scan_first","shifted_scan_first","probe_fault")
            if mode == "probe_fault":
                raise ValueError("probe fault")
            assert move and not h.actions
            h.pos[4] = point[3]
            return point
        s._measure = measure
        s._cold_check = lambda:None
        def rotate(th, idx, a):
            assert h.pos[2] == s.clearance and a == 0. and s.index == len(s.points)
            h.pos[idx] = a
            h.actions.append("returned")
        s._rotate = rotate
    else:
        if mode == "partial":
            s.rows = current["rows"][:70]
            s.index = 70
        else:
            s.loaded_scan = current
        if mode != "disarmed":
            h.gc.run_script("CYL_PRINT_ARM CONFIRM=1")
        if mode == "bad_pose":
            h.pos[4] = 90.
        if mode == "corrupt":
            path.write_bytes(path.read_bytes()[:-60])
        if mode == "planner":
            h.objects["configfile"].get_status(0)["settings"]["manual_stepper rotary"]["position_max"] = -400.
        if mode == "invalidate":
            old_move = h.th.move
            def invalidate(pos,speed):
                old_move(pos,speed)
                s.invalidate()
            h.gm.move_with_transform = invalidate
    outcome = h.run()
    assert not s.print_armed and not s.armed and not s.job.path
    if mode not in ("loaded","scan_first","shifted_scan_first"):
        errors = {"corrupt_scan_first":"rotary job",
                  "probe_fault":"probe fault", "partial":"Complete a scan",
                  "disarmed":"CYL_PRINT_ARM", "bad_pose":"physically indexed",
                  "corrupt":"rotary job", "planner":"Planner rejected",
                  "invalidate":"Inactive or out-of-order"}
        assert errors[mode] in outcome
        if mode == "invalidate":
            assert len([x for x in h.actions if isinstance(x,tuple)]) == 1
        else:
            assert h.actions == ["TURN_OFF_HEATERS"]
        return
    assert outcome == "complete"
    offset = int(mode.endswith("scan_first"))
    if offset:
        assert h.actions[0] == "returned"
    assert h.actions[offset][0][2:] == (s.clearance,0.,0.)
    assert h.actions[offset+1:offset+4] == ["M400","M190 S50","M109 S210"]
    moves = [x for x in h.actions if isinstance(x,tuple)]
    assert any(length and length>0 for _,_,length in moves)
    assert h.pos[2] == s.clearance and h.pos[3] > 0.
    assert h.actions[-4:] == ["M400","TURN_OFF_HEATERS","M107","M18"]
    assert s.print_corner is None and s.rotary.instant_corner_v == 1.

@native
def test_cancel_during_preflight_never_runs_park_or_heaters(tmp_path,monkeypatch):
    path,_ = file_job(tmp_path)
    h = Harness(path,monkeypatch)
    h.s.loaded_scan = scan()
    h.gc.run_script("CYL_PRINT_ARM CONFIRM=1")
    h.sd.cmd_from_sd = True
    h.gc.run_script(path.read_text().splitlines()[0])
    worker = h.s.job.worker
    assert worker and not h.actions
    h.sd.cmd_from_sd = False
    h.objects["pause_resume"] = NS(cmd_CANCEL_PRINT=lambda cmd:h.actions.append("cancel"))
    h.s._print_cancel(None,lambda cmd:pytest.fail("ordinary park macro"))
    worker.wait(timeout=5)
    assert h.s.job.path is None and not h.s.print_armed
    assert h.actions == ["cancel","M400","TURN_OFF_HEATERS","M107"]
    h.sd.current_file.close()


def test_cli_needs_no_profile_or_printer(tmp_path, monkeypatch):
    from cyl_probe.__main__ import main
    output = tmp_path/"offline.rotary.gcode"
    opts = tmp_path/"process.json"
    opts.write_text('{"first_layer_height":0.23, "preserve_axial_position":true}')
    monkeypatch.setattr("sys.argv",["cyl_probe","portable",str(EXAMPLES/"grid.cylpath.json"),
                                   "--hotend","215","--later-hotend","205",
                                   "--options",str(opts),"--output",str(output)])
    assert main() == 0
    recipe,_ = decode_job(output,output.read_text().splitlines()[0].split("=")[1])
    assert recipe["source"] == SOURCE
    assert recipe["options"] == json.loads(opts.read_text())
    assert recipe["targets"] == dict(hotend=215.,later_hotend=205.,bed=0.,junction=10.)
