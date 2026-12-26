"""Trusted-LAN rotary preview, planner estimates and operator-started uploads."""
import argparse
from collections import OrderedDict
from dataclasses import replace
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import math
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
import threading
from urllib.parse import urlsplit
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from .calibration import fit_machine
from .print_export import executable_gcode
from .toolpath import Process, compile_job, fit_design_placement, job_from_dict, limits_from_dict, model_from_profile, number, read_object
from .toolpath_preview import (fingerprint, html_from_data, preserve_header_metadata,
                               preview_data)
from .web_page import PAGE

MAX_UPLOAD = 8 * 1024 * 1024
MAX_JOB_CACHE = 48 * 1024 * 1024
MOONRAKER = "http://127.0.0.1:7125"


class Moonraker:
    def request(self, path, *, data=None, headers=None, timeout=10):
        req = Request(MOONRAKER + path, data=data, headers=headers or {})
        try:
            with urlopen(req, timeout=timeout) as response:
                payload = json.load(response)
                # File upload replies may return the item at the top level.
                return payload.get("result",payload)
        except HTTPError as error:
            raise ValueError(f"Moonraker returned HTTP {error.code} for {path}") from error
        except (URLError, TimeoutError) as error:
            raise ValueError(f"Moonraker is unavailable: {error.reason if isinstance(error, URLError) else error}") from error

    def completed_scan(self):
        status = self.request("/printer/objects/query?cyl_probe_scan=completed_scan")["status"]
        return status.get("cyl_probe_scan", {}).get("completed_scan")

    def rotary_limits(self):
        status = self.request(
            "/printer/objects/query?cyl_probe_scan=a_speed,a_accel,radius,print_accel_override,surface_junctions")["status"]
        return status["cyl_probe_scan"]

    def planner_settings(self):
        status = self.request(
            "/printer/objects/query?configfile=settings&toolhead=axis_minimum,axis_maximum,"
            "max_velocity,max_accel,minimum_cruise_ratio,square_corner_velocity"
            "&cyl_probe_scan=a_speed,a_accel,radius,surface_junctions"
        )["status"]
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

    def upload(self, filename, gcode, directory="cyl-probe-dry-runs"):
        boundary = uuid4().hex
        fields = b"".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            for key,value in (("root","gcodes"),("path",directory),("print","false"))
        )
        file_header = (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            'Content-Type: application/octet-stream\r\n\r\n'
        ).encode()
        result = self.request("/server/files/upload",
                              data=fields+file_header+gcode+f"\r\n--{boundary}--\r\n".encode(),
                              headers={"Content-Type":f"multipart/form-data; boundary={boundary}"},
                              timeout=60)
        return result["item"]["path"]


class Profiles:
    def __init__(self, path, moonraker):
        self.path = path
        self.moonraker = moonraker
        self.lock = threading.Lock()
        self.seen_scan = None
        self.profile = read_object(path) if path.exists() else None
        if self.profile is not None:
            model_from_profile(self.profile)
        self.note = "Saved profile" if self.profile else "Waiting for a completed scan"
        self.fit_note = None

    def refresh(self):
        with self.lock:
            try:
                scan = self.moonraker.completed_scan()
            except ValueError as error:
                self.note = str(error)
                return
            if scan is None:
                self.note = "Saved profile" if self.profile else "Waiting for a completed scan"
                return
            if scan != self.seen_scan:
                try:
                    profile = fit_machine(scan["rows"],scan["seed"],scan["axial_direction"])
                    if profile["reasons"]:
                        raise ValueError(", ".join(profile["reasons"]))
                    profile["source"] = ("Loaded scan: "+Path(scan["path"]).name
                                         if scan.get("path") else "Latest completed scan")
                    temporary = self.path.with_suffix(".tmp")
                    temporary.write_text(json.dumps(profile,indent=2,allow_nan=False)+"\n")
                    temporary.replace(self.path)
                    self.profile = profile
                    self.fit_note = None
                except (ValueError, KeyError, TypeError) as error:
                    self.fit_note = f"Latest scan was rejected: {error}"
                except OSError as error:
                    self.note = f"Could not save the new profile: {error.strerror}"
                    return
                self.seen_scan = scan
            self.note = self.fit_note or self.profile["source"]

    def current(self):
        with self.lock:
            return self.profile,self.note


class PreviewServer(ThreadingHTTPServer):
    def __init__(self, port, profiles, limits, klipper_tree=None, host="127.0.0.1"):
        self.profiles = profiles
        self.limits = limits
        self.klipper_tree = klipper_tree
        self.compile_slot = threading.Lock()
        self.jobs_lock = threading.Lock()
        self.jobs = OrderedDict()
        self.local_hostnames = {
            socket.gethostname().lower(),
            socket.gethostname().lower()+".local",
        }
        super().__init__((host,port),Handler)

    def compile(self, name, body, options=None):
        if not self.compile_slot.acquire(blocking=False):
            raise ValueError("A preview is compiling. Try again when it finishes.")
        try:
            self.profiles.refresh()
            profile,note = self.profiles.current()
            if profile is None:
                raise ValueError(note)
            model = model_from_profile(profile)
            job = job_from_dict(json.loads(body))
            rotary = self.profiles.moonraker.rotary_limits()
            accel_override_supported = rotary.get("print_accel_override") is True
            job,limits,process = print_options(
                job,self.limits,options,default_a_speed=rotary["a_speed"],
                default_a_accel=rotary["a_accel"] if accel_override_supported else None,
                printer=self.profiles.moonraker.planner_settings().get("printer",{}),
                a_accel_supported=accel_override_supported)
            file_start = job.start
            if not (options or {}).get("preserve_axial_position",False):
                job = fit_design_placement(job,model)
            gcode = compile_job(job,model,limits,process=process,source_name=name,
                                rotary_radius=rotary["radius"])
            start = job.start if process.vase_length is None else max(
                job.start,job.end-process.vase_length)
            data = preview_data(gcode,model)
            summary = data["summary"]
            # cylpath angles are unwrapped. Never silently shorten intentional
            # long arcs. Flag imported wrap candidates before printing.
            if process.vase_pitch is None:
                summary["angular"]["source_wrap_candidates"] = sum(
                    180. < abs(q[1]-p[1]) < 360.-1e-7
                    for path in job.paths for p,q in zip(path,path[1:]))
            preview = gzip.compress(html_from_data(data).encode(),compresslevel=1)
            job_id = uuid4().hex
            stem = re.sub(r"[^a-zA-Z0-9_-]+","-",name.removesuffix(".cylpath.json")).strip("-")[:60]
            filename = f"{stem or 'grid'}-{job_id[:12]}.dry.gcode"
            with self.jobs_lock:
                self.jobs[job_id] = (filename,gcode.encode(),preview,fingerprint(model),process.a_accel)
                while len(self.jobs)>1 and (len(self.jobs)>3 or
                        sum(len(item[1])+len(item[2]) for item in self.jobs.values())>MAX_JOB_CACHE):
                    self.jobs.popitem(last=False)
            filament_area = math.pi*(limits.filament/2)**2
            return {"job":job_id,"profile":profile_summary(profile,note),"summary":summary,
                    "start_z":limits.safe_z+process.z_offset,"start_a":limits.initial_a,
                    "axial_placement":{"start":start,"end":job.end,"shift":job.start-file_start},
                    "a_accel_deg_s2":process.a_accel,
                    "effective_a_speed_deg_s":limits.a_speed,
                    "effective_a_travel_speed_deg_s":process.a_travel_speed,
                    "effective_z_speed_mm_s":limits.z_speed,
                    "first_layer_radial_mm":(process.first_layer_height or job.height)+process.release_gap,
                    "vase_pitch_mm":process.vase_pitch,
                    "bead_width_mm":job.width,
                    "surface_junctions":rotary.get("surface_junctions") is True,
                    "peak_flow_mm3_s":summary["timing"]["peak_deposition_filament_mm_s"]*filament_area,
                    "planner_available":self.klipper_tree is not None}
        finally:
            self.compile_slot.release()

    def estimate(self, gcode, expected_profile, corner=10., a_accel=None):
        if self.klipper_tree is None:
            raise ValueError("This server has no Klipper checkout for planner estimates")
        if not self.compile_slot.acquire(blocking=False):
            raise ValueError("The preview server is busy. Try again when the current job finishes.")
        try:
            self.profiles.refresh()
            profile,_ = self.profiles.current()
            model = model_from_profile(profile)
            if fingerprint(model) != expected_profile:
                raise ValueError("The active profile changed. Compile the cylinder path again.")
            settings = self.profiles.moonraker.planner_settings()
            settings["rotary"]["instantaneous_corner_velocity"] = number(
                10. if corner is None else corner,"A junction speed",0,100)
            if a_accel is not None:
                requested = number(a_accel,"A acceleration",.1,100_000)
                if requested > settings["rotary"]["limit_accel"]+1e-9:
                    raise ValueError("A acceleration cannot exceed the currently registered Klipper limit")
                settings["rotary"]["limit_accel"] = requested
            # Klipper imports install signal handlers. Keep them in a dedicated
            # main-thread process and out of the threaded HTTP server.
            with tempfile.TemporaryDirectory(prefix="cyl-audit-") as directory:
                saved_profile = Path(directory)/"profile.json"
                saved_settings = Path(directory)/"settings.json"
                saved_profile.write_text(json.dumps(profile))
                saved_settings.write_text(json.dumps(settings))
                result = subprocess.run(
                    [sys.executable,"-m","cyl_probe","audit","-","--profile",str(saved_profile),
                     "--klipper-tree",str(self.klipper_tree),"--settings",str(saved_settings)],
                    input=gcode,capture_output=True,timeout=150,
                )
            if result.returncode not in (0,2) or not result.stdout:
                detail = result.stderr.decode(errors="replace").strip().splitlines()
                raise ValueError("Klipper estimate failed"+(": "+detail[-1] if detail else ""))
            return json.loads(result.stdout)
        except subprocess.TimeoutExpired as error:
            raise ValueError("Klipper estimate exceeded 150 seconds") from error
        finally:
            self.compile_slot.release()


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


def profile_summary(profile, note):
    if profile is None:
        return {"message":note}
    transition_x = profile["transition_center_a0_mm"][0]*profile.get("axial_direction",1)
    return {"message":note,"points":profile["sample_count"],"rms_mm":profile["rms_mm"],
            "transition_x_mm":transition_x}


def require_printable_surface_moves(rotary):
    if not isinstance(rotary,dict) or rotary.get("print_accel_override") is not True:
        raise ValueError(
            "Printable rotary G-code requires the updated Klipper scanner module; "
            "dry-run slicing and download remain available.")


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def send(self, status, body, content_type, filename=None, *, compressed=False):
        gzip_accepted = compressed and re.search(
            r"(?:^|,)\s*gzip\s*(?:,|$)",self.headers.get("Accept-Encoding",""),re.IGNORECASE)
        if compressed and not gzip_accepted:
            body = gzip.decompress(body)
        self.send_response(status)
        self.send_header("Content-Type",content_type)
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("X-Frame-Options","SAMEORIGIN")
        if compressed:
            self.send_header("Vary","Accept-Encoding")
            if gzip_accepted:
                self.send_header("Content-Encoding","gzip")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' 'unsafe-inline'; "
                         "style-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
        if filename:
            self.send_header("Content-Disposition",f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, status, data):
        self.send(status,json.dumps(data).encode(),"application/json")

    def local_request(self):
        try:
            host = urlsplit("//"+self.headers.get("Host","")).hostname
            port = urlsplit("//"+self.headers.get("Host","")).port
            if port != self.server.server_port:
                return False
            if host in self.server.local_hostnames or host == "localhost":
                return True
            address = ipaddress.ip_address(host)
            return address.is_loopback or address.is_private
        except (ValueError,TypeError):
            return False

    def get_job(self, job_id):
        with self.server.jobs_lock:
            job = self.server.jobs.get(job_id)
        if job is None:
            raise ValueError("Preview expired. Compile the cylinder path again.")
        return job

    def do_GET(self):
        if not self.local_request():
            return self.send_error(403)
        if self.path == "/":
            return self.send(200,PAGE.encode(),"text/html; charset=utf-8")
        if self.path == "/api/profile":
            result = profile_summary(*self.server.profiles.current())
            limits = self.server.limits
            rotary = self.server.profiles.moonraker.rotary_limits()
            result["defaults"] = {"xy_speed":limits.xyz_speed,"z_speed":limits.z_speed,
                                  "retract_mm":limits.retract,"retract_speed":limits.retract_speed,
                                  "a_speed":rotary["a_speed"],
                                  "a_accel_override_supported":
                                      rotary.get("print_accel_override") is True}
            if result["defaults"]["a_accel_override_supported"]:
                result["defaults"]["a_accel"] = rotary["a_accel"]
            return self.send_json(200,result)
        match = re.fullmatch(r"/jobs/([a-f0-9]{32})/(preview|download)",self.path)
        if match:
            try:
                filename,gcode,preview,_,_ = self.get_job(match[1])
            except ValueError as error:
                return self.send_json(404,{"error":str(error)})
            if match[2] == "preview":
                return self.send(200,preview,"text/html; charset=utf-8",compressed=True)
            return self.send(200,gcode,"text/plain; charset=utf-8",filename)
        self.send_error(404)

    def do_POST(self):
        if not self.local_request() or self.headers.get("Origin") != "http://"+self.headers["Host"]:
            return self.send_error(403)
        try:
            if self.path == "/api/compile":
                size = int(self.headers.get("Content-Length","0"))
                if not 0<size<=MAX_UPLOAD:
                    return self.send_json(413,{"error":"Choose a cylinder path file up to 8 MiB."})
                name = self.headers.get("X-Job-Name","grid")
                options = json.loads(self.headers.get("X-Print-Options","{}"))
                result = self.server.compile(name,self.rfile.read(size),options)
                return self.send_json(200,result)
            match = re.fullmatch(r"/jobs/([a-f0-9]{32})/estimate",self.path)
            if match:
                _,gcode,_,expected_profile,a_accel = self.get_job(match[1])
                length = int(self.headers.get("Content-Length","0"))
                if not 0<=length<=1024:
                    raise ValueError("Estimate settings too large")
                options = json.loads(self.rfile.read(length) or b"{}")
                return self.send_json(200,self.server.estimate(
                    gcode,expected_profile,options.get("a_junction_speed",10),a_accel))
            match = re.fullmatch(r"/jobs/([a-f0-9]{32})/upload-print",self.path)
            if match:
                length = int(self.headers.get("Content-Length","0"))
                if not 0<length<=1024:
                    raise ValueError("Printable upload needs temperature settings")
                options = json.loads(self.rfile.read(length))
                filename,gcode,_,expected_profile,a_accel = self.get_job(match[1])
                server = self.server
                moonraker = server.profiles.moonraker
                require_printable_surface_moves(moonraker.rotary_limits())
                settings = moonraker.planner_settings()
                hotend_min = settings["extruder"]["min_extrude_temp"]
                hotend_max = settings["extruder"]["max_temp"]
                bed_max = settings["bed"].get("max_temp",0)
                hotend = number(options.get("hotend"),"First-layer hotend temperature",
                                hotend_min,hotend_max)
                bed = number(options.get("bed",0),"First-layer bed temperature",0,bed_max)
                later_hotend = number(options.get("later_hotend",hotend),
                                      "Later-layer hotend temperature",hotend_min,hotend_max)
                later_bed = number(options.get("later_bed",bed),
                                   "Later-layer bed temperature",0,bed_max)
                junction = number(options.get("junction",10),"A junction speed",0,100)
                report = server.estimate(gcode,expected_profile,junction,a_accel)
                if report["stock_rejections"]:
                    raise ValueError("Klipper rejected moves in this job. Review the estimate.")
                profile,_ = server.profiles.current()
                model = model_from_profile(profile)
                if fingerprint(model) != expected_profile:
                    raise ValueError("The active profile changed. Compile the cylinder path again.")
                dry_gcode = gcode.decode()
                output = executable_gcode(dry_gcode,model,hotend,bed,junction,a_accel,
                                          later_hotend=later_hotend,later_bed=later_bed)
                output = preserve_header_metadata(dry_gcode,output)
                path = moonraker.upload(filename.replace(".dry.gcode",".gcode"),
                                       output.encode(),"cyl-probe-prints")
                return self.send_json(200,{"path":path})
            match = re.fullmatch(r"/jobs/([a-f0-9]{32})/upload",self.path)
            if match:
                filename,gcode,_,expected_profile,_ = self.get_job(match[1])
                self.server.profiles.refresh()
                profile,_ = self.server.profiles.current()
                if fingerprint(model_from_profile(profile)) != expected_profile:
                    raise ValueError("The active profile changed. Compile the cylinder path again.")
                gcode_path = self.server.profiles.moonraker.upload(filename,gcode)
                return self.send_json(200,{"path":gcode_path})
            self.send_error(404)
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError, ImportError) as error:
            self.send_json(400,{"error":str(error)})


def poll_profiles(profiles, stop):
    while not stop.is_set():
        profiles.refresh()
        stop.wait(3)


def main():
    parser = argparse.ArgumentParser(description="Local cylinder path preview and dry-run upload")
    parser.add_argument("--profile",type=Path,required=True,help="Active profile JSON, updated on completed scans")
    parser.add_argument("--limits",type=Path,required=True)
    parser.add_argument("--port",type=int,default=8086)
    parser.add_argument("--host",default="127.0.0.1",
                        help="Bind address; use 0.0.0.0 for LAN access")
    parser.add_argument("--klipper-tree",type=Path,help="Enable on-demand offline Klipper lookahead")
    args = parser.parse_args()
    profiles = Profiles(args.profile,Moonraker())
    limits = limits_from_dict(read_object(args.limits))
    stop = threading.Event()
    with PreviewServer(args.port,profiles,limits,args.klipper_tree,args.host) as server:
        threading.Thread(target=poll_profiles,args=(profiles,stop),daemon=True).start()
        try:
            server.serve_forever()
        finally:
            stop.set()


if __name__ == "__main__":
    main()
