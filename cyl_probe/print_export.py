"""Convert a verified compiler preview into an operator-started rotary job."""
import math
from .toolpath_preview import parse_gcode


def executable_gcode(text, model, hotend, bed, junction=10, a_accel=None, *,
                     later_hotend=None, later_bed=None):
    records = parse_gcode(text, model)
    _, _, z, a = records[0].axes
    body = []
    previous = records[0].axes
    record_index = 0
    layer = 1
    for line in text.splitlines():
        if not line.startswith(";DRY "):
            continue
        command = line.removeprefix(";DRY ")
        if command.startswith("G1 "):
            record = records[record_index]
            record_index += 1
            if record.kind == "start":
                # Finish the initial XY traverse at clearance before heating.
                body.extend([command, "M400", f"M190 S{bed:g}", f"M109 S{hotend:g}"])
                continue
            if layer == 1 and record.layer > 1:
                layer = record.layer
                if later_hotend is not None and later_hotend != hotend:
                    body.append(f"M104 S{later_hotend:g}")
                if later_bed is not None and later_bed != bed:
                    body.append(f"M140 S{later_bed:g}")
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
                words = command.split(" ; layer=", 1)[0].split()[1:]
                if sum(word.startswith("F") for word in words) != 1:
                    raise ValueError("Could not encode rotary surface move")
                parameters = [
                    f"F={surface_feed:.6f}" if word.startswith("F")
                    else f"{word[0]}={word[1:]}"
                    for word in words
                ]
                command = f"CYL_G1 L={record.surface_distance:.9f} " + " ".join(parameters)
            previous = record.axes
        body.append(command)
    if record_index != len(records):
        raise ValueError("Dry-run G-code records changed during printable export")
    a_accel_arg = "" if a_accel is None else f" A_ACCEL={a_accel:.6f}"
    return (
        "; Rotary print. Prepare and arm the fixture before starting.\n"
        f"CYL_PRINT_BEGIN Z={z:.6f} A={a:.6f} JUNCTION={junction:.6f}{a_accel_arg}\n"
        + "\n".join(body)
        + "\nCYL_PRINT_END\n"
    )
