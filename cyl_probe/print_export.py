"""Convert a verified compiler preview into an operator-started rotary job."""
from .toolpath_preview import parse_gcode


def executable_gcode(text, model, hotend, bed, junction=10, a_accel=None):
    records = parse_gcode(text, model)
    _, _, z, a = records[0].axes
    body = [line.removeprefix(";DRY ") for line in text.splitlines()
            if line.startswith(";DRY ")]
    a_accel_arg = "" if a_accel is None else f" A_ACCEL={a_accel:.6f}"
    return (
        "; Rotary print. Prepare and arm the fixture before starting.\n"
        f"CYL_PRINT_BEGIN Z={z:.6f} A={a:.6f} JUNCTION={junction:.6f}{a_accel_arg}\n"
        f"M190 S{bed:g}\nM109 S{hotend:g}\n"
        + "\n".join(body)
        + "\nCYL_PRINT_END\n"
    )
