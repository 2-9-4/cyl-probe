"""Compare commanded material coordinates in an exported rotary print, offline."""
import json
import re

import numpy as np
from scipy.spatial import cKDTree

from .geometry import COLLAR
from .toolpath import Crown, model_from_profile
from .toolpath_preview import PARAMETERS_PREFIX, fingerprint


def _positions(lines):
    """Read only the absolute XYZA dialect produced by print_export."""
    layer = 0
    absolute = False
    for number,line in enumerate(lines,1):
        command,_,comment = line.partition(";")
        words = command.split()
        if not words:
            continue
        code = words[0]
        if code == "G90":
            absolute = True
            continue
        if code in ("CYL_PRINT_BEGIN","M83","M190","M109","M104","M140",
                    "M106","M107","M400","CYL_PRINT_END"):
            continue
        if code not in ("G1","CYL_G1") or not absolute:
            raise ValueError(f"Unsupported command or coordinate mode at line {number}")
        if code == "G1":
            tag = re.search(r"\blayer=(\d+)\b",comment)
            if not tag:
                raise ValueError(f"Missing layer at line {number}")
            layer = int(tag[1])
        if not layer:
            raise ValueError("Expected a tagged staging move before deposition")
        args = {w[0]:float(w[1:].removeprefix("=")) for w in words[1:]}
        if len(args)!=len(words)-1 or set(args)!=set("XYZAEF"+("L" if code=="CYL_G1" else "")):
            raise ValueError(f"Unexpected move fields at line {number}")
        yield number,layer,code=="CYL_G1",*(args[k] for k in "XYZA")


def registration_report(text, layers):
    """Compare sampled vertices on the periodic surface in both directions."""
    lines = text.splitlines()
    header = next((line for line in lines[:6] if line.startswith(PARAMETERS_PREFIX)),None)
    if header is None:
        raise ValueError("Expected a printable rotary file with slice metadata")
    meta = json.loads(header[len(PARAMETERS_PREFIX):])
    cal = meta["calibration"]
    model = model_from_profile(dict(schema_version=1,status="diagnostic_only",
        shaft_reference_x_mm=cal["shaft_reference_x_mm"],parameters=cal["fit_parameters"],
        axial_direction=cal["axial_direction"]))
    if fingerprint(model) != cal["profile_sha256"]:
        raise ValueError("Calibration fingerprint mismatch")
    rows = np.asarray(list(_positions(lines)),dtype=float)
    if len(rows)<2 or not np.isfinite(rows).all() or layers[0]==layers[1]:
        raise ValueError("Need finite rotary moves and two distinct layers")
    line,layer,printing = rows[:,:3].T
    axes = rows[:,3:]
    axes[:,2] -= meta["process"]["z_offset_mm"]
    material = Crown(model).material(axes)
    station = material[:,0]
    phase = np.arctan2(material[:,1],material[:,2])
    # Project the radial build back to the fitted surface for comparison.
    radius = model.radius(station-COLLAR)
    vertices = np.column_stack((station,radius*np.cos(phase),radius*np.sin(phase)))
    design = meta["design"]
    cuff = design["anchor_ring_width_mm"]
    inside = printing.astype(bool)
    if cuff:
        midpoint = (station+np.roll(station,1))*.5
        inside &= ((midpoint > design["axial_start_mm"]+cuff+.00001)
                   & (midpoint < design["axial_end_mm"]-cuff-.00001))
    delta = np.diff(axes[:,3],prepend=axes[0,3])
    result = []
    for l in layers:
        idx = np.flatnonzero(inside & (layer==l))
        if not len(idx):
            raise ValueError(f"No grid vertices for layer {l}")
        result.append(np.union1d(idx-1,idx))
    comparisons = []
    for src,dst in (result,result[::-1]):
        dist,nearest = cKDTree(vertices[dst]).query(vertices[src])
        other = dst[nearest]
        diff = (phase[src]-phase[other]+np.pi)%(2*np.pi)-np.pi
        comparisons.append(dict(layer=int(layer[src[0]]),vertices=len(src),
            max_nearest_mm=float(dist.max()),
            max_phase_deg=float(np.degrees(np.abs(diff)).max()),
            max_station_mm=float(np.abs(station[src]-station[other]).max())))
    # Nearest neighbours alone cannot catch an extra whole turn or a
    # pitch-sized shift in a repeating pattern. Keep winding and order here.
    ordered = None
    src,dst = result
    if len(src)==len(dst):
        difference = axes[dst,3]-axes[src,3]
        turns = round(float(difference[0])/360.)
        residual = np.abs(difference-360.*turns)
        worst = int(residual.argmax())
        ordered = dict(initial_turn_offset=turns,
                       max_a_residual_deg=float(residual[worst]),
                       max_station_mm=float(np.abs(station[src]-station[dst]).max()),
                       worst_a_lines=[int(line[indices[worst]]) for indices in result])
    travel = np.where(printing,0.,np.abs(delta))
    largest = int(travel.argmax())
    return dict(moves=len(rows),layers=list(layers),comparisons=comparisons,
                ordered_vertices=ordered,
                largest_travel_deg=float(travel[largest]),
                travel_line=int(line[largest]) if travel[largest] else None,
                largest_grid_move_deg=float(np.abs(delta[inside]).max()),
                final_a_deg=float(axes[-1,3]))
