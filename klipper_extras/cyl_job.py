"""Companion to cyl_probe_scan. Only dispatches opt-in virtual SD jobs.

No numerical imports in Klippy. The worker fits and audits the entire file
before the first print command. SD boundaries keep pause/cancel responsive.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from cyl_probe.planner_settings import planner_settings


class CylJob:
    def __init__(self, scanner, limits):
        self.scanner = scanner
        self.limits = os.path.expanduser(limits)
        self.printer = scanner.printer
        self.gcode = scanner.gcode
        self.path = self.worker = self.output = self.errors = None
        self.snapshot = None
        self.scan_first = self.checked = False
        self.gcode.register_command("CYL_JOB_BEGIN", self.begin)
        self.gcode.register_command("CYL_JOB_STEP", self.step)
        self.printer.register_event_handler("virtual_sdcard:reset_file", self.reset_file)

    def reset_file(self):
        # Also sent *before* loading a new file. Preserve a pending one-shot arm.
        if self.path is not None:
            self.abort()

    def abort(self):
        if self.worker is not None and self.worker.poll() is None:
            self.worker.kill()
        if self.output is not None:
            self.output.close()
        if self.errors is not None:
            self.errors.close()
        if self.scan_first:
            self.scanner.armed = False
        self.snapshot = None
        self.scanner.print_armed = self.scan_first = self.checked = False
        self.path = self.worker = self.output = self.errors = None

    def _sd(self):
        sd = self.printer.lookup_object("virtual_sdcard", None)
        if sd is None or not sd.is_cmd_from_sd() or not sd.file_path():
            raise ValueError("Start the rotary file from virtual SD")
        if self.path is not None and sd.file_path() != self.path:
            raise ValueError("Rotary file changed")
        return sd

    def _snapshot(self):
        s = self.scanner
        now = self.printer.get_reactor().monotonic()
        status = s.get_status(now)
        scan = status["completed_scan"]
        before_scan = self.scan_first and not self.checked
        if not before_scan and (not scan or s.armed):
            raise ValueError("Complete a scan or select one with CYL_SCAN_LOAD")
        if scan and scan["axial_direction"] != s.axial_direction:
            raise ValueError("Selected scan has the wrong axial direction")
        th, _, _, idx, _ = s._objects()
        if s.legacy_rotary or s.point_only or not s.fixture_installed:
            raise ValueError("Rotary job requires installed fixture and native A")
        pos, head = s._state(th, idx)
        if before_scan and (abs(pos[idx]) > .001 or abs(pos[2] - s.clearance) > .001):
            raise ValueError("Stage at physical A0 and scanner clearance_z=%.3f before "
                             "scan-first (current A%.3f Z%.3f)" %
                             (s.clearance,pos[idx],pos[2]))
        s._watch_motors(th)
        settings = planner_settings(dict(
            toolhead=head, cyl_probe_scan=status,
            configfile=self.printer.lookup_object("configfile").get_status(now)))
        rotary = settings["rotary"]
        rotary["limit_velocity"] = min(s.a_speed, s.rotary.gaxis_limit_velocity)
        rotary["limit_accel"] = min(s.a_accel, s.rotary.gaxis_limit_accel)
        return scan, settings, pos

    def _launch(self, digest):
        self.snapshot = self._snapshot()
        scan, settings, _ = self.snapshot
        tree = Path(sys.modules["toolhead"].__file__).resolve().parents[1]
        request = dict(path=self.path, digest=digest, scan=scan, settings=settings,
                       tree=str(tree), limits=self.limits)
        if self.scan_first:
            request["scan_first_clearance"] = self.scanner.clearance
            request["check_only"] = not self.checked
        self.output = tempfile.TemporaryFile()
        self.errors = tempfile.TemporaryFile()
        with tempfile.TemporaryFile() as data:
            data.write(json.dumps(request, allow_nan=False).encode())
            data.seek(0)
            self.worker = subprocess.Popen(
                [sys.executable, "-m", "cyl_probe.portable"],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"),
                stdin=data, stdout=self.output, stderr=self.errors)
        self.deadline = self.printer.get_reactor().monotonic() + 600.

    def begin(self, gcmd):
        s = self.scanner
        try:
            sd = self._sd()
            if (not s.print_armed or s.print_corner is not None
                    or sd.get_status(None)["file_position"] != 0):
                raise ValueError("Start at the beginning with CYL_PRINT_ARM CONFIRM=1")
            self.path = sd.file_path()
            if self.scan_first and self.checked and s.armed:
                # One bounded point per SD dispatch, including the normal cold,
                # test-point, registration and clearance checks.
                s.run(self.gcode.create_gcode_command("CYL_SCAN_RUN", "", {"COUNT":"1"}))
                if s.armed:
                    sd.set_file_position(0)
                    return
            if self.worker is None:
                gcmd.respond_info("Checking file before cold scan" if self.scan_first and not self.checked
                                  else "Fitting rotary scan and checking the complete job")
                self._launch(gcmd.get("DIGEST"))
            if self.worker.poll() is None:
                reactor = self.printer.get_reactor()
                now = reactor.monotonic()
                if now >= self.deadline:
                    raise ValueError("Rotary preflight timed out")
                reactor.pause(now + .1)
                sd.set_file_position(0)
                return
            if self.worker.returncode:
                self.errors.seek(0)
                detail = self.errors.read(512).decode(errors="replace").strip()
                raise ValueError(detail or "Rotary preflight worker failed")
            self.output.seek(0)
            info = json.loads(self.output.readline())
            if self.scan_first and not self.checked:
                if (not info.get("checked") or not s.armed or s.index or s.rows
                        or self._snapshot() != self.snapshot):
                    raise ValueError("Scanner state changed before starting")
                self.checked = True
                self.output.close()
                self.errors.close()
                self.output = self.errors = self.worker = None
                sd.set_file_position(0)
                return
            self.steps, self.total = info["steps"], info["commands"]-1
            self.index = self.sent = 0
            first = self.output.readline().decode().strip()
            if not first.startswith("CYL_PRINT_BEGIN ") or self._snapshot() != self.snapshot:
                raise ValueError("Rotary preflight or machine state changed")
            if self.scan_first:
                if s.loaded_scan or s.index != len(s.points):
                    raise ValueError("Scan-first requires a complete live scan")
                if abs(info["start_a"]) > .001 or abs(info["start_z"]-s.clearance) > .001:
                    raise ValueError("Compiled scan-first start A%.3f Z%.3f must match A0 "
                                     "and scanner clearance_z=%.3f" %
                                     (info["start_a"],info["start_z"],s.clearance))
                th, _, _, idx, _ = s._objects()
                s._cold_check()
                s._rotate(th, idx, 0.)
                self.scan_first = False
            gcmd.respond_info("Rotary job: %d samples, %.4f mm RMS, axial shift %.3f mm, profile %s" %
                              (info["samples"], info["rms"], info["shift"], info["profile"][:12]))
            self.gcode.run_script_from_command(first)
        except Exception as error:
            self.abort()
            raise gcmd.error("Cannot start rotary job: " + str(error))

    def step(self, gcmd):
        try:
            sd = self._sd()
            if (not self.path or self.scanner.print_corner is None
                    or gcmd.get_int("I") != self.index):
                raise ValueError("Inactive or out-of-order rotary job")
            # The number of output moves varies with the fit. Spread them
            # over the SD records, repeating a record for extra subdivisions.
            target = (self.index + 1) * self.total // self.steps
            if self.sent < target:
                cmd = self.output.readline().decode().strip()
                if not cmd or (cmd == "CYL_PRINT_END") != (self.sent+1 == self.total):
                    raise ValueError("Incomplete rotary command stream")
                self.gcode.run_script_from_command(cmd)
                self.sent += 1
            if self.sent < target:
                sd.set_file_position(sd.get_status(None)["file_position"])
            else:
                self.index += 1
                if self.index == self.steps:
                    self.abort()
        except Exception as error:
            self.abort()
            raise gcmd.error("Rotary job stopped: " + str(error))
