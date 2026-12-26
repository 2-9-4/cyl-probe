"""Fit-independent virtual SD files and the out-of-process Klipper preflight."""
import base64
import hashlib
import json
from pathlib import Path
import sys

from .calibration import fit_machine
from .klipper_audit import audit_gcode
from .print_export import executable_gcode
from .print_options import print_options, print_targets
from .toolpath import (compile_job, fit_design_placement, job_from_dict,
                       limits_from_dict, model_from_profile, read_object)
from .toolpath_preview import fingerprint


def encode_job(source, options, targets):
    """Interleave payload comments with dispatch points for SD pause/progress."""
    data = json.dumps(dict(version=1, source=source, options=options, targets=targets),
                      allow_nan=False, separators=(",", ":")).encode()
    encoded = base64.b64encode(data)
    body = b"".join(b"CYL_JOB_STEP I=%d ;" % i + encoded[pos:pos+32] + b"\n"
                    for i, pos in enumerate(range(0, len(encoded), 32)))
    return b"CYL_JOB_BEGIN DIGEST=" + hashlib.sha256(body).hexdigest().encode() + b"\n" + body


def decode_job(path, digest):
    parts = bytearray()
    check = hashlib.sha256()
    count = 0
    with open(path, "rb") as stream:
        if stream.readline(128) != b"CYL_JOB_BEGIN DIGEST=" + digest.encode() + b"\n":
            raise ValueError("Wrong rotary job header")
        for line in stream:
            prefix = b"CYL_JOB_STEP I=%d ;" % count
            if not line.startswith(prefix) or len(line) > len(prefix)+33 or not line.endswith(b"\n"):
                raise ValueError("Invalid rotary job record")
            check.update(line)
            parts.extend(line[len(prefix):-1])
            count += 1
    if check.hexdigest() != digest:
        raise ValueError("Incomplete or modified rotary job")
    recipe = json.loads(base64.b64decode(parts, validate=True))
    if recipe["version"] != 1:
        raise ValueError("Unsupported rotary job version")
    return recipe, count


def job_parameters(recipe, limits, settings):
    rotary = settings["rotary"]
    options = recipe["options"]
    targets = print_targets(recipe["targets"], settings)
    job, limits, process = print_options(
        job_from_dict(recipe["source"]), limits, options,
        default_a_speed=rotary["limit_velocity"], default_a_accel=rotary["limit_accel"],
        printer=settings["printer"])
    if type(options.get("preserve_axial_position", False)) is not bool:
        raise ValueError("preserve_axial_position must be true or false")
    return job, limits, process, targets


def prepare(recipe, scan, limits, settings, tree):
    """Recompute placement, travel, subdivision, L/E/F and native checks together."""
    profile = fit_machine(scan["rows"], scan["seed"], scan["axial_direction"])
    if profile["reasons"]:
        raise ValueError("Rejected rotary fit: " + ", ".join(profile["reasons"]))
    model = model_from_profile(profile)
    job, limits, process, targets = job_parameters(recipe, limits, settings)
    rotary = settings["rotary"]
    start = job.start
    if not recipe["options"].get("preserve_axial_position", False):
        job = fit_design_placement(job, model)
    dry = compile_job(job, model, limits, process=process,
                      rotary_radius=rotary["surface_radius_max"])
    audit_settings = dict(settings, rotary=dict(
        rotary, instantaneous_corner_velocity=targets["junction"], limit_accel=process.a_accel))
    report = audit_gcode(dry, model, tree, audit_settings)
    if report["stock_rejections"]:
        raise ValueError("Planner rejected rotary job: " + str(report["stock_rejections"]))
    output = executable_gcode(dry, model, a_accel=process.a_accel, **targets)
    # Only the compiler can supply commands. Never splice source text into scripts.
    commands = output.split("\n", 1)[1]
    info = dict(profile=fingerprint(model), samples=profile["sample_count"],
                rms=profile["rms_mm"], start_z=limits.safe_z+process.z_offset,
                start_a=limits.initial_a, shift=job.start-start, commands=commands.count("\n"))
    return info, commands


def main():
    request = json.load(sys.stdin)
    recipe, steps = decode_job(request["path"], request["digest"])
    limits = limits_from_dict(read_object(request["limits"]))
    if "scan_clearance" in request:
        _, limits, process, _ = job_parameters(recipe, limits, request["settings"])
        if (abs(limits.initial_a) > .001 or
                abs(limits.safe_z+process.z_offset-request["scan_clearance"]) > .001):
            raise ValueError("Scan-first requires A0 and scanner clearance Z")
        print(json.dumps({"checked": True}))
        return
    info, commands = prepare(recipe, request["scan"], limits, request["settings"],
                             Path(request["tree"]))
    print(json.dumps(dict(info, steps=steps), allow_nan=False))
    sys.stdout.write(commands)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        sys.exit("Rotary preflight failed: " + str(error))
