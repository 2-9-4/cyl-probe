import gzip
import io
import json
from pathlib import Path
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from cyl_probe.fixtures import synthetic
from cyl_probe.print_export import executable_gcode
from cyl_probe.toolpath import Process, compile_job, job_from_dict, limits_from_dict, read_object
from cyl_probe.web import Moonraker, PreviewServer, Profiles, print_options

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.mark.parametrize("wrapped",[False,True])
def test_moonraker_upload_response(monkeypatch,wrapped):
    item = {"item":{"path":"cyl-probe-dry-runs/job.dry.gcode"}}
    payload = {"result":item} if wrapped else item
    def response(request,timeout):
        assert request.full_url.endswith("/server/files/upload")
        assert b'name="print"\r\n\r\nfalse' in request.data
        return io.BytesIO(json.dumps(payload).encode())
    monkeypatch.setattr("cyl_probe.web.urlopen",response)
    assert Moonraker().upload("job.dry.gcode",b";DRY G90\n") == item["item"]["path"]


class FakeMoonraker:
    def __init__(self):
        _,points = synthetic()
        self.scan = {"rows":points.tolist(),"seed":[115,150,75],"axial_direction":1}
        self.uploaded = []

    def completed_scan(self):
        return self.scan

    def rotary_limits(self):
        return {"a_speed":60.,"a_accel":1200.,"radius":60.,"print_accel_override":True}

    def planner_settings(self):
        return {"printer": {}, "rotary": {"limit_velocity":60., "limit_accel":1200.},
                "extruder": {"min_extrude_temp":170,"max_temp":270},
                "bed": {"max_temp":110}}

    def upload(self, filename, gcode, directory="cyl-probe-dry-runs"):
        self.uploaded.append((filename,gcode))
        return directory + "/" + filename


def test_print_options_expose_rotary_travel_anchor_and_z_controls():
    job = job_from_dict(json.loads((EXAMPLES/"grid.cylpath.json").read_text()))
    limits = limits_from_dict(read_object(EXAMPLES/"rotary-limits.synthetic.json"))
    _,updated,process = print_options(
        job,limits,{"a_travel_speed":420,"anchor_overtravel_deg":22.5,"z_offset":-.75},
        default_a_speed=510)
    assert updated.a_speed == 510
    assert process.a_travel_speed == 420
    assert process.first_layer_anchor_overtravel == 22.5
    assert process.z_offset == -.75

    cuff_doc = json.loads((EXAMPLES/"grid.cylpath.json").read_text())
    cuff_doc["print"]["anchor_ring_width_mm"] = 4
    cuff_job = job_from_dict(cuff_doc)
    _,_,default_process = print_options(cuff_job,limits,{})
    assert default_process.cuff_anchor_distance == pytest.approx(cuff_job.width)
    assert default_process.grid_path_order == "auto"
    assert default_process.theta_spiral_orphans == "drop"
    _,_,custom_process = print_options(
        cuff_job,limits,{"cuff_anchor_distance_mm":1.25,"theta_spiral_orphans":"anchor"})
    assert custom_process.cuff_anchor_distance == 1.25
    assert custom_process.theta_spiral_orphans == "anchor"
    with pytest.raises(ValueError,match="Invalid grid path order"):
        print_options(job,limits,{"grid_path_order":"spiral"})
    with pytest.raises(ValueError,match="Theta spiral remnants"):
        print_options(job,limits,{"theta_spiral_orphans":True})


def test_rotary_acceleration_is_bounded_and_carried_into_print_start():
    job = job_from_dict(json.loads((EXAMPLES/"grid.cylpath.json").read_text()))
    limits = limits_from_dict(read_object(EXAMPLES/"rotary-limits.synthetic.json"))
    _,_,process = print_options(job,limits,{"a_accel":800},default_a_accel=1200)
    assert process.a_accel == 800
    with pytest.raises(ValueError,match="registered Klipper limit"):
        print_options(job,limits,{"a_accel":1201},default_a_accel=1200)

    from cyl_probe.toolpath import compile_job
    model,_ = synthetic()
    text = compile_job(job,model,limits)
    output = executable_gcode(text,model,210,0,10,800)
    assert "CYL_PRINT_BEGIN Z=" in output
    assert "A_ACCEL=800.000000" in output.splitlines()[1]


def test_print_export_uses_surface_distance_for_rotary_deposition():
    job = job_from_dict(json.loads((EXAMPLES/"grid.cylpath.json").read_text()))
    limits = limits_from_dict(read_object(EXAMPLES/"rotary-limits.synthetic.json"))
    model,_ = synthetic()
    dry = compile_job(job,model,limits,process=Process(flow=.98))
    output = executable_gcode(dry,model,210,0)
    print_moves = [line for line in output.splitlines() if line.startswith("CYL_G1 ")]
    assert print_moves
    for line in print_moves:
        parameters = dict(word.split("=", 1) for word in line.split()[1:])
        assert {"L", "X", "Y", "Z", "A", "E", "F"} == parameters.keys()
        assert all(float(parameters[key]) > 0 for key in ("L", "E", "F"))
    assert not any(line.startswith("G1 ") and "surface_mm=" in line
                   for line in output.splitlines())


def test_old_loaded_scanner_keeps_slicer_compatible_without_accel_override():
    job = job_from_dict(json.loads((EXAMPLES/"grid.cylpath.json").read_text()))
    limits = limits_from_dict(read_object(EXAMPLES/"rotary-limits.synthetic.json"))
    _,_,process = print_options(job,limits,{},default_a_speed=60,
                                a_accel_supported=False)
    assert process.a_accel is None
    with pytest.raises(ValueError,match="updated Klipper scanner module to be loaded"):
        print_options(job,limits,{"a_accel":400},default_a_speed=60,
                      a_accel_supported=False)


def test_preview_and_upload_with_latest_scan(tmp_path, monkeypatch):
    moonraker = FakeMoonraker()
    _, points = synthetic(radius_mm=60.4,taper_deg=5.)
    moonraker.scan.update(rows=points.tolist(),radius_mm=60.4,taper_deg=5.)
    saved_path = tmp_path/"profile.json"
    profiles = Profiles(saved_path,moonraker)
    limits = limits_from_dict(read_object(EXAMPLES/"rotary-limits.synthetic.json"))
    with PreviewServer(0,profiles,limits) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            job = (EXAMPLES/"grid.cylpath.json").read_bytes()
            headers = {"Origin":base,"X-Job-Name":"grid.cylpath.json"}
            with pytest.raises(HTTPError,match="403"):
                urlopen(Request(base+"/api/compile",data=job))
            with urlopen(Request(base+"/api/compile",data=job,headers=headers)) as response:
                result = json.load(response)
            assert result["profile"]["points"] == 252
            assert result["summary"]["timing"]["seconds"] > 0
            saved_profile = read_object(saved_path)
            assert (saved_profile["radius_mm"],saved_profile["taper_deg"]) == (60.4,5.)
            assert not moonraker.uploaded
            job_url = base+"/jobs/"+result["job"]
            with urlopen(job_url+"/preview") as response:
                html = response.read()
                assert b"Reconstructed from emitted physical XYZA/E" in html
            with urlopen(Request(job_url+"/preview",headers={"Accept-Encoding":"gzip, deflate"})) as response:
                assert response.headers["Content-Encoding"] == "gzip"
                assert gzip.decompress(response.read()) == html
            with urlopen(job_url+"/download") as response:
                gcode = response.read()
            assert all(line.startswith(b";") for line in gcode.splitlines())
            vase = dict(vase_pitch_mm=.4,vase_length_mm=12.,first_layer_flow_ratio=.9,
                        release_gap_mm=.025,first_layer_height=.22,uniform_speed=True)
            with urlopen(Request(base+"/api/compile",data=job,
                         headers={**headers,"X-Print-Options":json.dumps(vase)})) as response:
                wall = json.load(response)
            assert wall["vase_pitch_mm"] == .4
            assert wall["axial_placement"]["end"]-wall["axial_placement"]["start"] == pytest.approx(12.)
            assert wall["summary"]["deposition_runs"] == 2  # purge plus continuous wall
            assert wall["summary"]["layers"] == 1
            assert wall["first_layer_radial_mm"] == pytest.approx(.245)
            assert wall["summary"]["surface_length_mm"]>6000
            assert not moonraker.uploaded
            with urlopen(Request(job_url+"/upload",data=b"",headers=headers)) as response:
                assert json.load(response)["path"].startswith("cyl-probe-dry-runs/grid-")
            assert moonraker.uploaded[0][1] == gcode
            options = dict(layers=2,flow_percent=80,max_flow=1.0,first_layer_fan=25,fan=60)
            with urlopen(Request(base+"/api/compile",data=job,
                         headers={**headers,"X-Print-Options":json.dumps(options)})) as response:
                customized = json.load(response)
            assert customized["summary"]["layers"]==2
            assert customized["peak_flow_mm3_s"]==pytest.approx(1.,abs=.001)
            with urlopen(base+"/jobs/"+customized["job"]+"/download") as response:
                customized_gcode = response.read()
            assert b";DRY M106 S64 ; layer=1\n" in customized_gcode
            assert b";DRY M106 S153 ; layer=2\n" in customized_gcode
            assert customized_gcode.endswith(b";DRY M107\n; END DRY RUN\n")
            monkeypatch.setattr(server,"estimate",lambda *args: {"stock_rejections":{}})
            upload_url = base+"/jobs/"+customized["job"]+"/upload-print"
            temp = {"hotend":215,"bed":55,"later_hotend":205,"later_bed":0}
            headers["Content-Type"] = "application/json"
            for invalid in ({"later_hotend":169},{"later_bed":111}):
                with pytest.raises(HTTPError,match="400"):
                    urlopen(Request(upload_url,data=json.dumps({**temp,**invalid}).encode(),
                                    headers=headers))
            assert len(moonraker.uploaded)==1
            with urlopen(Request(upload_url,data=json.dumps(temp).encode(),
                                 headers=headers)) as response:
                assert json.load(response)["path"].startswith("cyl-probe-prints/grid-")
            printed = moonraker.uploaded[-1][1]
            assert b"M190 S55\nM109 S215\n" in printed
            change = b"M104 S205\nM140 S0\n"
            assert printed.count(change)==1
            before,after = printed.split(change)
            assert b"CYL_G1 " in before and b"CYL_G1 " in after
            assert b"M106 S153 ; layer=2\n" in before
        finally:
            server.shutdown()
            thread.join()
    moonraker.scan = dict(moonraker.scan,rows=moonraker.scan["rows"][:60])
    profiles.refresh()
    assert profiles.current()[1].startswith("Latest scan was rejected")
    assert Profiles(saved_path,moonraker).current()[0]["sample_count"] == 252


def test_print_options_caps_print_and_travel_at_running_rotary_limit():
    job = job_from_dict(json.loads((EXAMPLES/"grid.cylpath.json").read_text()))
    limits = limits_from_dict(json.loads((EXAMPLES/"rotary-limits.synthetic.json").read_text()))
    _, updated, process = print_options(
        job, limits, {"a_speed":100, "a_travel_speed":110}, default_a_speed=90)
    assert updated.a_speed == process.a_travel_speed == 90


def test_web_controls_respect_machine_caps_and_validate_first_layer():
    job = job_from_dict(read_object(EXAMPLES/"grid.cylpath.json"))
    limits = limits_from_dict(read_object(EXAMPLES/"rotary-limits.synthetic.json"))
    options = dict(spiral_cuffs=True,cuff_width_mm=3.,retract_mm=.25,retract_speed=30.,
                   surface_speed=110,xy_speed=160,z_speed=30,first_layer_speed=120,
                   uniform_speed=True,first_layer_height=.24,first_layer_flow_ratio=.92,
                   crown_tolerance_mm=.006,release_gap_mm=.02)
    updated,lim,proc = print_options(job,limits,options,
                                     printer=dict(max_velocity=100,max_z_velocity=10))
    assert updated.speed == lim.xyz_speed == proc.first_layer_speed == 100
    assert lim.z_speed == 10 and lim.retract == .25 and lim.retract_speed == 30
    assert proc.first_layer_height == .24 and proc.first_layer_flow == .92
    assert proc.spiral_cuffs and proc.uniform_speed and updated.anchor_ring_width == 3.
    assert proc.crown_tolerance == .006 and proc.release_gap == .02
    for invalid in (dict(uniform_speed=1),dict(spiral_cuffs="on"),dict(first_layer_height=.5),
                    dict(release_gap_mm=-.01),dict(first_layer_flow_ratio=float("nan")),
                    dict(cuff_width_mm=110),dict(retract_mm=-1),dict(vase_pitch_mm=0)):
        with pytest.raises(ValueError):
            print_options(job,limits,invalid)


def test_independent_flow_and_link_controls():
    job = job_from_dict(read_object(EXAMPLES/"grid.cylpath.json"))
    limits = limits_from_dict(read_object(EXAMPLES/"rotary-limits.synthetic.json"))
    opts = dict(first_layer_flow_ratio=.94,flow_ratio=.97,cuff_flow_ratio=.87,
                first_layer_cuff_flow_ratio=.88,cuff_width_mm=2,axial_link_mm=3,
                lock_cuff_seams=True)
    _,_,process = print_options(job,limits,opts)
    assert (process.flow,process.first_layer_flow)==(.97,.94)
    assert (process.cuff_flow,process.first_layer_cuff_flow)==(.87,.88)
    assert process.axial_link_mm==3 and process.lock_cuff_seams
    for key,bad in (("axial_link_mm",-1),("axial_link_mm",21),("cuff_flow_ratio",0),
                    ("first_layer_cuff_flow_ratio",float("nan")),("lock_cuff_seams","off")):
        with pytest.raises(ValueError):
            print_options(job,limits,{**opts,key:bad})


def test_reusable_export_before_scan_and_after_rescan(tmp_path):
    from cyl_probe.portable import decode_job
    moon = FakeMoonraker()
    first = moon.scan
    moon.scan = None
    profiles = Profiles(tmp_path/"none.json",moon)
    limits = limits_from_dict(read_object(EXAMPLES/"rotary-limits.synthetic.json"))
    source = (EXAMPLES/"grid.cylpath.json").read_bytes()
    with PreviewServer(0,profiles,limits) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            options = dict(layers=2,release_gap_mm=.02,grid_path_order="theta_first",
                           theta_spiral_orphans="anchor")
            def post(action,hotend=210):
                headers = {"Origin":base, "X-Job-Name":"art.cylpath.json",
                           "X-Print-Options":json.dumps(options),
                           "X-Print-Targets":json.dumps(dict(hotend=hotend,bed=0,junction=4))}
                with urlopen(Request(base+"/api/"+action,data=source,headers=headers)) as r:
                    return r.read()
            output = post("portable")
            assert not moon.uploaded and profiles.current()[0] is None
            with pytest.raises(HTTPError,match="400"):
                post("portable",300)
            with pytest.raises(HTTPError,match="400"):
                post("upload-portable")
            assert not moon.uploaded
            rotary = moon.rotary_limits()
            moon.rotary_limits = lambda:dict(rotary,portable_jobs=True,axial_direction=1,
                                              transition_x=115,shaft_y=150,shaft_z=75,taper_angle=5)
            preview = json.loads(post("compile"))
            assert preview["nominal"] and not preview["planner_available"]
            assert profiles.current()[0] is None
            with pytest.raises(HTTPError,match="400"):
                urlopen(Request(base+"/jobs/"+preview["job"]+"/upload-print",
                                data=b'{"hotend":210}',headers={"Origin":base}))
            result = json.loads(post("upload-portable"))
            assert result["start_z"] == limits.safe_z
            assert result["path"].endswith(".rotary.gcode")
            assert moon.uploaded[0][1] == output
            moon.scan = first
            profiles.refresh()
            assert post("portable") == output
            path = tmp_path/"test.gcode"
            path.write_bytes(output)
            recipe,_ = decode_job(path,output.splitlines()[0].split(b"=")[1].decode())
            assert recipe["options"] == options
            assert recipe["targets"]["junction"] == 4
        finally:
            server.shutdown()
            thread.join()
