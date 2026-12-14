import argparse
import csv
import json
from pathlib import Path
import numpy as np
from .calibration import fit
from .fixtures import plan, synthetic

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
        q.add_argument("--seed-center",type=float,nargs=3,
                       required=cmd!="simulate",default=[115,150,75])
        q.add_argument("--output",required=True,type=Path)
        if cmd == "simulate":
            q.add_argument("--seed",type=int,default=7)
    args = p.parse_args()
    try:
        if args.output.exists():
            raise ValueError("output already exists; choose a new path")
        if args.cmd == "simulate":
            truth,rows = synthetic(args.seed_center,args.seed)
            write_csv(args.output,rows)
            print(json.dumps(truth.describe(),indent=2))
        elif args.cmd == "plan":
            if not np.isfinite(args.seed_center).all():
                raise ValueError("nonfinite seed")
            write_csv(args.output,plan(args.seed_center),["x","y","predicted_z","a"])
            print("Nominal dry plan only; NOT safe motion coordinates.")
        else:
            _,report = fit(read_csv(args.csv),args.seed_center,args.max_rms,args.max_error)
            payload = json.dumps(report,indent=2,allow_nan=False)
            print(payload)
            if report["status"] == "rejected":
                return 2
            with args.output.open("x") as f:
                f.write(payload+"\n")
    except (ValueError,OSError) as exc:
        p.exit(2,f"error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
