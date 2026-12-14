"""Read-only capture of native Klipper PROBE result; no motor commands.

Operator supplies actual physical A angle and must ensure the probe is fresh.
Current upstream probe status exposes last_probe_position. Fail closed otherwise.
"""
import math


class CylProbeCapture:
    def __init__(self, config):
        self.printer = config.get_printer()
        self.gcode = self.printer.lookup_object("gcode")
        self.rows = []
        self.last = None
        self.gcode.register_command("CYL_CAPTURE", self.capture)
        self.gcode.register_command("CYL_CAPTURE_CLEAR", self.clear)
        self.gcode.register_command("CYL_CAPTURE_DUMP", self.dump)

    def capture(self, gcmd):
        angle = gcmd.get_float("A")
        probe = self.printer.lookup_object("probe")
        eventtime = self.printer.get_reactor().monotonic()
        pos = probe.get_status(eventtime).get("last_probe_position")
        if pos is None or len(pos) < 3:
            raise gcmd.error("No compatible native PROBE result")
        xyz = tuple(float(v) for v in pos[:3])
        if not all(math.isfinite(v) for v in (*xyz,angle)):
            raise gcmd.error("Nonfinite probe result or angle")
        if xyz == (0.,0.,0.):
            raise gcmd.error("Zero/default probe result; run native PROBE first")
        if xyz == self.last and not gcmd.get_int("REPEAT",0,minval=0,maxval=1):
            raise gcmd.error("Identical previous XYZ; verify fresh PROBE or use REPEAT=1")
        if len(self.rows) >= 10000:
            raise gcmd.error("Capture buffer full; dump and clear")
        self.rows.append((*xyz, angle))
        self.last = xyz
        gcmd.respond_info("CYL_CAPTURE: %d samples; %.6f,%.6f,%.6f,%.6f" %
                          (len(self.rows),*xyz,angle))

    def clear(self,gcmd):
        self.rows.clear()
        # Keep last XYZ to guard against immediate reuse of a stale result.
        gcmd.respond_info("CYL_CAPTURE: buffer cleared")

    def dump(self,gcmd):
        gcmd.respond_info("x,y,z,a\n"+"\n".join(
            ",".join("%.9f"%v for v in row) for row in self.rows))


def load_config(config):
    return CylProbeCapture(config)
