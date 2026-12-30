import argparse
import csv
import json
from pathlib import Path
import sys
import numpy as np
from .calibration import fit_machine
from .fixtures import plan, synthetic
from .geometry import NOMINAL_RADIUS, NOMINAL_TAPER_DEG

HEADER = ["x","y","z","a"]


def write_csv(path, rows, header=HEADER):
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def read_csv(path):
    with open(path, newline="") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != HEADER:
            raise ValueError("expected CSV header x,y,z,a")
        return np.array([[float(row[k]) for k in HEADER] for row in reader])


def main():
    p = argparse.ArgumentParser(description="Offline rotary mandrel diagnostics; never commands hardware")
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd in ("simulate","fit","plan"):
        q = sub.add_parser(cmd)
        if cmd == "fit":
            q.add_argument("csv")
            q.add_argument("--max-rms",type=float,default=.10)
            q.add_argument("--max-error",type=float,default=.30)
            q.add_argument("--radius-mm",type=float,default=NOMINAL_RADIUS,
                           help="fixed collar radius in mm (default: %(default)s)")
            q.add_argument("--taper-deg",type=float,default=NOMINAL_TAPER_DEG,
                           help="fixed taper half-angle in degrees (default: %(default)s)")
            q.add_argument("--axial-direction",type=int,choices=(-1,1),default=1,
                           help="machine X direction from the collar to the narrow end")
        q.add_argument("--seed-center",type=float,nargs=3,
                       required=cmd!="simulate",default=[115,150,75])
        q.add_argument("--output",required=True,type=Path)
        if cmd == "simulate":
            q.add_argument("--seed",type=int,default=7)
        if cmd == "plan":
            q.add_argument("--fast-scan", action="store_true",
                           help="use the 96-point cardinal-angle subset")
    q = sub.add_parser("portable", help="package a reusable rotary job without a scan or printer")
    q.add_argument("job", type=Path)
    q.add_argument("--hotend", type=float, required=True)
    q.add_argument("--bed", type=float, default=0.)
    q.add_argument("--later-hotend", type=float)
    q.add_argument("--later-bed", type=float)
    q.add_argument("--junction", type=float, default=10.)
    q.add_argument("--options", type=Path, help="JSON object of process overrides")
    q.add_argument("--output", required=True, type=Path)
    q = sub.add_parser("compile", help="compile non-executable rotary G-code for inspection")
    q.add_argument("job", type=Path)
    q.add_argument("--profile", required=True, type=Path)
    q.add_argument("--limits", required=True, type=Path)
    q.add_argument("--output", required=True, type=Path)
    q.add_argument("--preview", required=True, type=Path)
    q.add_argument("--radius-tolerance", type=float, default=1.0)
    q = sub.add_parser("preview", help="independently parse and visualize emitted dry-run G-code")
    q.add_argument("gcode", type=Path)
    q.add_argument("--profile", required=True, type=Path)
    q.add_argument("--output", required=True, type=Path)
    q = sub.add_parser("audit", help="exercise installed Klipper planning offline on commented G-code")
    q.add_argument("gcode", type=Path)
    q.add_argument("--profile", required=True, type=Path)
    q.add_argument("--klipper-tree", required=True, type=Path)
    q.add_argument("--settings", required=True, type=Path)
    q = sub.add_parser("registration", help="compare two layers in an exported printable rotary job")
    q.add_argument("gcode", type=Path)
    q.add_argument("--layers", type=int, nargs=2, required=True)
    q = sub.add_parser("validate", help="score independent scan rows against a frozen profile")
    q.add_argument("csv", type=Path)
    q.add_argument("--profile", required=True, type=Path)
    q.add_argument("--max-rms", type=float, default=.05)
    q.add_argument("--max-error", type=float, default=.15)
    args = p.parse_args()
    try:
        if args.cmd=="registration":
            from .registration import registration_report
            print(json.dumps(registration_report(args.gcode.read_text(),args.layers),
                             indent=2,allow_nan=False))
            return 0
        if args.cmd not in ("audit","validate") and args.output.exists():
            raise ValueError("output already exists; choose a new path")
        if args.cmd == "portable":
            from .portable import encode_job
            from .toolpath import read_object, job_from_dict, number
            source = read_object(args.job)
            job_from_dict(source)
            options = read_object(args.options) if args.options else {}
            if "schema" in options or "settings" in options:
                raise ValueError("Use process overrides, not a browser settings file")
            targets = dict(junction=number(args.junction, "junction", 0, 100))
            for key in ("hotend", "bed", "later_hotend", "later_bed"):
                value = getattr(args,key)
                if value is not None:
                    targets[key] = number(value,key,1 if "hotend" in key else 0)
            data = encode_job(source, options, targets)
            with args.output.open("xb") as f:
                f.write(data)
            print("Reusable rotary job. Klipper checks process settings, scan and motion at start.")
        elif args.cmd == "compile":
            from .toolpath import Process, read_object, job_from_dict, model_from_profile, limits_from_dict, compile_job
            from .toolpath_preview import render_html
            if args.preview.exists() or args.preview.resolve() == args.output.resolve():
                raise ValueError("preview output must be a new, distinct path")
            model = model_from_profile(read_object(args.profile))
            gcode = compile_job(job_from_dict(read_object(args.job)), model,
                                limits_from_dict(read_object(args.limits)), args.radius_tolerance,
                                source_name=args.job.name, process=Process(purge_cuff=True))
            html = render_html(gcode, model)
            # No output until both compilation and independent parsing succeed.
            with args.output.open("x") as f:
                f.write(gcode)
            with args.preview.open("x") as f:
                f.write(html)
            print("DRY RUN ONLY: every G-code command is commented out. Open the HTML preview.")
        elif args.cmd == "preview":
            from .toolpath import read_object, model_from_profile
            from .toolpath_preview import render_html
            html = render_html(args.gcode.read_text(), model_from_profile(read_object(args.profile)))
            with args.output.open("x") as f:
                f.write(html)
        elif args.cmd == "audit":
            from .klipper_audit import audit_gcode
            from .toolpath import read_object, model_from_profile
            text = sys.stdin.read() if args.gcode == Path("-") else args.gcode.read_text()
            report = audit_gcode(text, model_from_profile(read_object(args.profile)),
                                 args.klipper_tree, read_object(args.settings))
            print(json.dumps(report,indent=2,allow_nan=False))
            return 2 if report["stock_rejections"] else 0
        elif args.cmd == "validate":
            from .calibration import validate_machine_profile
            from .toolpath import read_object, model_from_profile
            model = model_from_profile(read_object(args.profile))
            report = validate_machine_profile(model,read_csv(args.csv),args.max_rms,args.max_error)
            print(json.dumps(report,indent=2,allow_nan=False))
            return 0 if report["status"]=="within_thresholds" else 2
        elif args.cmd == "simulate":
            truth,rows = synthetic(args.seed_center,args.seed)
            write_csv(args.output,rows)
            print(json.dumps(truth.describe(),indent=2))
        elif args.cmd == "plan":
            if not np.isfinite(args.seed_center).all():
                raise ValueError("nonfinite seed")
            write_csv(args.output,plan(args.seed_center,args.fast_scan),["x","y","predicted_z","a"])
            print("Nominal dry plan only; NOT safe motion coordinates.")
        else:
            report = fit_machine(read_csv(args.csv),args.seed_center,args.axial_direction,
                                 args.max_rms,args.max_error,
                                 radius_mm=args.radius_mm,taper_deg=args.taper_deg)
            payload = json.dumps(report,indent=2,allow_nan=False)
            print(payload)
            if report["status"] == "rejected":
                return 2
            with args.output.open("x") as f:
                f.write(payload+"\n")
    except (ValueError,OSError,TypeError,KeyError,OverflowError,ImportError) as exc:
        p.exit(2,f"error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
