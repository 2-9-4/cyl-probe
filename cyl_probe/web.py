"""Loopback-only rotary preview and commented G-code upload service."""
import argparse
from collections import OrderedDict
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import threading
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from .calibration import fit_machine
from .toolpath import compile_job, job_from_dict, limits_from_dict, model_from_profile, read_object
from .toolpath_preview import fingerprint, render_html
from .web_page import PAGE

MAX_UPLOAD = 8 * 1024 * 1024
MAX_WEB_MOVES = 300_000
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

    def upload(self, filename, gcode):
        boundary = uuid4().hex
        fields = b"".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
            for key,value in (("root","gcodes"),("path","cyl-probe-dry-runs"),("print","false"))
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
    def __init__(self, port, profiles, limits):
        self.profiles = profiles
        self.limits = limits
        self.compile_slot = threading.Lock()
        self.jobs_lock = threading.Lock()
        self.jobs = OrderedDict()
        super().__init__(("127.0.0.1",port),Handler)

    def compile(self, name, body):
        if not self.compile_slot.acquire(blocking=False):
            raise ValueError("A preview is compiling. Try again when it finishes.")
        try:
            self.profiles.refresh()
            profile,note = self.profiles.current()
            if profile is None:
                raise ValueError(note)
            model = model_from_profile(profile)
            job = job_from_dict(json.loads(body))
            gcode = compile_job(job,model,self.limits,move_limit=MAX_WEB_MOVES)
            preview = gzip.compress(render_html(gcode,model).encode(),compresslevel=1)
            job_id = uuid4().hex
            stem = re.sub(r"[^a-zA-Z0-9_-]+","-",name.removesuffix(".cylpath.json")).strip("-")[:60]
            filename = f"{stem or 'grid'}-{job_id[:12]}.dry.gcode"
            with self.jobs_lock:
                self.jobs[job_id] = (filename,gcode.encode(),preview,fingerprint(model))
                while len(self.jobs)>1 and (len(self.jobs)>3 or
                        sum(len(item[1])+len(item[2]) for item in self.jobs.values())>MAX_JOB_CACHE):
                    self.jobs.popitem(last=False)
            return {"job":job_id,"profile":profile_summary(profile,note)}
        finally:
            self.compile_slot.release()


def profile_summary(profile, note):
    if profile is None:
        return {"message":note}
    transition_x = profile["transition_center_a0_mm"][0]*profile.get("axial_direction",1)
    return {"message":note,"points":profile["sample_count"],"rms_mm":profile["rms_mm"],
            "transition_x_mm":transition_x}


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
        return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}",
                                            f"localhost:{self.server.server_port}")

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
            return self.send_json(200,profile_summary(*self.server.profiles.current()))
        match = re.fullmatch(r"/jobs/([a-f0-9]{32})/(preview|download)",self.path)
        if match:
            try:
                filename,gcode,preview,_ = self.get_job(match[1])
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
                result = self.server.compile(name,self.rfile.read(size))
                return self.send_json(200,result)
            match = re.fullmatch(r"/jobs/([a-f0-9]{32})/upload",self.path)
            if match:
                filename,gcode,_,expected_profile = self.get_job(match[1])
                self.server.profiles.refresh()
                profile,_ = self.server.profiles.current()
                if fingerprint(model_from_profile(profile)) != expected_profile:
                    raise ValueError("The active profile changed. Compile the cylinder path again.")
                gcode_path = self.server.profiles.moonraker.upload(filename,gcode)
                return self.send_json(200,{"path":gcode_path})
            self.send_error(404)
        except (ValueError, KeyError, TypeError, OverflowError, AttributeError) as error:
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
    args = parser.parse_args()
    profiles = Profiles(args.profile,Moonraker())
    limits = limits_from_dict(read_object(args.limits))
    stop = threading.Event()
    with PreviewServer(args.port,profiles,limits) as server:
        threading.Thread(target=poll_profiles,args=(profiles,stop),daemon=True).start()
        try:
            server.serve_forever()
        finally:
            stop.set()


if __name__ == "__main__":
    main()
