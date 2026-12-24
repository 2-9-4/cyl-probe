"""Convert a verified compiler preview into an operator-started rotary job."""
import math
import re
from .toolpath_preview import parse_gcode


def executable_gcode(text, model, hotend, bed, junction=10, a_accel=None):
    records = parse_gcode(text, model)
    _, _, z, a = records[0].axes
    body = []
    previous = records[0].axes
    record_index = 0
    for line in text.splitlines():
        if not line.startswith(";DRY "):
            continue
        command = line.removeprefix(";DRY ")
        if command.startswith("G1 "):
            record = records[record_index]
            record_index += 1
            if record.kind == "print":
                if record.surface_distance is None:
                    raise ValueError("Rotary print move is missing its material distance")
                xyz = math.dist(previous[:3],record.axes[:3])
                da = abs(record.axes[3]-previous[3])
                scalar_distance = xyz if xyz >= 1e-9 else max(abs(record.extrusion),da)
                old_speed = record.feed/60.
                if scalar_distance <= 0. or old_speed <= 0.:
                    raise ValueError("Cannot convert zero-length rotary deposition move")
                target_seconds = scalar_distance/old_speed
                surface_feed = 60.*record.surface_distance/target_seconds
                command = command.split(" ; layer=",1)[0]
                command = command.replace("G1 ","CYL_G1 L=%.9f "%record.surface_distance,1)
                command,feed_replacements = re.subn(
                    r"(?<= )F[-+]?(?:\d+(?:\.\d*)?|\.\d+)",
                    "F%.6f"%surface_feed,command,count=1)
                if "CYL_G1 " not in command or feed_replacements != 1:
                    raise ValueError("Could not encode rotary surface move")
            previous = record.axes
        body.append(command)
    if record_index != len(records):
        raise ValueError("Dry-run G-code records changed during printable export")
    a_accel_arg = "" if a_accel is None else f" A_ACCEL={a_accel:.6f}"
    return (
        "; Rotary print. Prepare and arm the fixture before starting.\n"
        f"CYL_PRINT_BEGIN Z={z:.6f} A={a:.6f} JUNCTION={junction:.6f}{a_accel_arg}\n"
        f"M190 S{bed:g}\nM109 S{hotend:g}\n"
        + "\n".join(body)
        + "\nCYL_PRINT_END\n"
    )
