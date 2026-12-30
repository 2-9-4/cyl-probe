import base64
import json
import math
from itertools import groupby
from pathlib import Path
import numpy as np
import pytest
from cyl_probe.geometry import Model, COLLAR
from cyl_probe.fixtures import synthetic
from cyl_probe.toolpath import (
    Crown, Process, job_from_dict, model_from_profile, limits_from_dict,
    compile_job, check_design, fit_design_placement, layer_selection,
)
from cyl_probe.toolpath_preview import (header_metadata, parse_gcode,
                                        preserve_header_metadata, preview_data,
                                        render_html)
from cyl_probe.travel import MandrelSweep

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


def example_limits():
    return json.loads((EXAMPLES/"rotary-limits.synthetic.json").read_text())


def concentric():
    return Model(115,np.array([150.,75,0,0,0,0,0,0,0,60,math.tan(math.radians(5))]))


def document(paths=None, layers=2):
    return {"schema":"cylpath-v1",
            "surface":{"s_start_mm":15,"s_end_mm":215,"radius_start_mm":60,
                       "radius_end_mm":60-200*math.tan(math.radians(5))},
            "print":{"layers":layers,"layer_height_mm":.2,"bead_width_mm":.44,"print_speed_mm_s":20},
            "paths":paths or [[[30,0],[30,360]]]}


def compiled(doc=None, model=None, limits=None):
    model = model or concentric()
    return compile_job(job_from_dict(doc or document()),model,
                       limits_from_dict(limits or example_limits())),model


@pytest.mark.parametrize("first,other,expected", [
    ("both", "both", ["both", "both", "both", "both"]),
    ("theta_rings", "both", ["theta_rings", "both", "both", "both"]),
    ("axial_lines", "both", ["axial_lines", "both", "both", "both"]),
    ("both", "alternate", ["both", "theta_rings", "axial_lines", "theta_rings"]),
    ("theta_rings", "alternate", ["theta_rings", "axial_lines", "theta_rings", "axial_lines"]),
    ("axial_lines", "alternate", ["axial_lines", "theta_rings", "axial_lines", "theta_rings"]),
])
def test_layer_selections(first, other, expected):
    doc = document()
    doc["print"].update(first_layer=first, other_layers=other)
    job = job_from_dict(doc)
    assert [layer_selection(i, job.first_layer, job.other_layers)
            for i in range(1, 5)] == expected


def test_layer_settings_reject_invalid_or_mixed_patterns():
    doc = document()
    doc["print"].update(first_layer="theta_rings", other_layers="invalid")
    with pytest.raises(ValueError, match="other layers"):
        job_from_dict(doc)
    doc["print"].update(other_layers="both", layer_pattern="all")
    with pytest.raises(ValueError, match="legacy"):
        job_from_dict(doc)


@pytest.mark.parametrize("direction",[1,-1])
def test_local_mandrel_bound_covers_rotated_tilted_surface(direction):
    truth,_ = synthetic()
    model = Model(truth.x,truth.p,direction)
    sweep = MandrelSweep(Crown(model),.4)
    for t in (-15.,0.,38.,182.,215.):
        for a in (12.,90.,180.,270.):
            for phi in (0.,105.,220.,345.):
                x,_,z = truth.point(t,phi,a)
                assert sweep.upper_z(direction*x,direction*x) >= z


def test_order_and_local_lift_keep_deposition_with_less_travel():
    model = concentric()
    job = job_from_dict(document([[[20,0],[200,0]],[[20,5],[200,5]],[[20,10],[200,10]]],1))
    limits = limits_from_dict(example_limits())
    original = preview_data(compile_job(job,model,limits),model)["summary"]
    text = compile_job(job,model,limits,process=Process(optimize_order=True,travel_margin=.5))
    result = preview_data(text,model)["summary"]
    assert result["filament_mm"] == original["filament_mm"]
    assert result["chord_length_mm"] == original["chord_length_mm"]
    assert result["timing"]["z_travel_mm"] < original["timing"]["z_travel_mm"]
    assert result["timing"]["xy_travel_seconds"] < original["timing"]["xy_travel_seconds"]
    records = parse_gcode(text,model)
    assert records[0].axes[2] == records[-1].axes[2] == limits.safe_z


def test_local_mode_leaves_no_hop_between_exactly_joined_strokes():
    model = concentric()
    job = job_from_dict(document([[[20,0],[100,0]],[[100,0],[200,0]]],1))
    limits = limits_from_dict(example_limits())
    text = compile_job(job,model,limits,process=Process(travel_margin=.5))
    records = parse_gcode(text,model)
    first = next(i for i,record in enumerate(records) if record.kind=="print")
    last = max(i for i,record in enumerate(records) if record.kind=="print")
    assert all(record.kind=="print" for record in records[first:last+1])


def test_first_layer_theta_overtravel_is_layer_scoped_and_retracts_between_lines():
    doc = document([[[30,0],[31,120],[31,240],[30,360]],
                    [[32,0],[33,120],[33,240],[32,360]]],2)
    job = job_from_dict(doc)
    model = concentric()
    limits = limits_from_dict(example_limits())
    text = compile_job(job,model,limits,
                       process=Process(optimize_order=True,first_layer_anchor_overtravel=15))
    records = parse_gcode(text,model)
    sequences = []
    start = None
    for index,record in enumerate(records):
        if record.kind=="print":
            if start is None:
                start = index
        elif start is not None:
            sequences.append((start,index-1))
            start = None
    if start is not None:
        sequences.append((start,len(records)-1))
    turns = [(records[a].layer,abs(records[b].axes[3]-records[a-1].axes[3]))
             for a,b in sequences]
    first_layer_turns = [turn for layer,turn in turns if layer==1]
    later_layer_turns = [turn for layer,turn in turns if layer==2]
    assert any(turn==pytest.approx(375) for turn in first_layer_turns)
    assert any(turn==pytest.approx(360) for turn in later_layer_turns)
    for sequence_start,_ in sequences[1:]:
        previous_print = max(i for i in range(sequence_start)
                             if records[i].kind=="print")
        assert any(record.kind=="retract"
                   for record in records[previous_print+1:sequence_start])
    unextended = parse_gcode(compile_job(
        job,model,limits,
        process=Process(optimize_order=True,first_layer_anchor_overtravel=0)),model)
    unextended_sequences=[]; start=None
    for index,record in enumerate(unextended):
        if record.kind=="print":
            if start is None: start=index
        elif start is not None:
            unextended_sequences.append((start,index-1)); start=None
    if start is not None: unextended_sequences.append((start,len(unextended)-1))
    first_layer_turn = sum(abs(unextended[end].axes[3]-unextended[begin-1].axes[3])
                           for begin,end in unextended_sequences
                           if unextended[begin].layer==1)
    assert first_layer_turn == pytest.approx(720)
    assert any(record.kind=="retract" and record.layer==1 for record in unextended)


def test_cuffs_print_before_axial_strokes_and_axial_strokes_stop_at_anchor_depth():
    doc = document([[[15,0],[215,0]],[[15,90],[215,90]],
                    [[16,0],[16,360]],[[214,0],[214,360]],
                    [[16,180],[18,360]]],2)
    doc["print"]["anchor_ring_width_mm"] = 2
    job = job_from_dict(doc)
    model = concentric()
    limits = limits_from_dict(example_limits())
    text = compile_job(job,model,limits,process=Process(cuff_anchor_distance=1))
    records = parse_gcode(text,model)
    material = Crown(model).material([record.axes for record in records])[:,0]
    groups=[]
    for index,record in enumerate(records):
        if record.kind != "print":
            continue
        if not groups or groups[-1][-1][0] != index-1:
            groups.append([])
            groups[-1].append((index-1,material[index-1]))
        groups[-1].append((index,material[index]))

    for layer in (1,2):
        layer_groups = [group for group in groups
                        if records[group[0][0]+1].layer == layer]
        # A 2 mm cuff band produces six circumference passes at each end.
        assert len(layer_groups) == 15
        assert all(max(value for _,value in group)-min(value for _,value in group) < .01
                   for group in layer_groups[:12])
        body = layer_groups[12:]
        assert all(max(value for _,value in group)-min(value for _,value in group) > 100
                   for group in body[:2])
        assert min(value for group in body[:2] for _,value in group) == pytest.approx(16)
        assert max(value for group in body[:2] for _,value in group) == pytest.approx(214)
        assert min(value for _,value in body[2]) == pytest.approx(17.22)
        assert max(value for _,value in body[2]) == pytest.approx(18)


def test_cuff_anchor_depth_defaults_to_one_bead_and_stays_inside_band():
    doc = document([[[15,0],[215,0]]],1)
    doc["print"]["anchor_ring_width_mm"] = 2
    job = job_from_dict(doc)
    model = concentric()
    limits = limits_from_dict(example_limits())
    records = parse_gcode(compile_job(job,model,limits),model)
    material = Crown(model).material([record.axes for record in records])[:,0]
    body = [value for index,record in enumerate(records)
            if record.kind=="print" and index and
            abs(material[index]-material[index-1])>100
            for value in (material[index-1],material[index])]
    assert min(body) == pytest.approx(15+2-job.width)
    assert max(body) == pytest.approx(215-2+job.width)
    with pytest.raises(ValueError,match="cannot exceed anchor-ring width"):
        compile_job(job,model,limits,process=Process(cuff_anchor_distance=2.01))
    with pytest.raises(ValueError,match="requires anchor-ring bands"):
        compile_job(job_from_dict(document(layers=1)),model,limits,
                    process=Process(cuff_anchor_distance=.5))


def test_z_offset_shifts_every_machine_z_and_clearance():
    job = job_from_dict(document(layers=1))
    model = concentric()
    limits = limits_from_dict(example_limits())
    original = parse_gcode(compile_job(job,model,limits),model)
    shifted = parse_gcode(compile_job(job,model,limits,
                                      process=Process(z_offset=1.25)),model)
    assert len(shifted)==len(original)
    for before,after in zip(original,shifted):
        assert after.axes[:2] == pytest.approx(before.axes[:2])
        assert after.axes[2] == pytest.approx(before.axes[2]+1.25)
        assert after.axes[3] == pytest.approx(before.axes[3])
        assert after.extrusion == pytest.approx(before.extrusion)
    assert shifted[0].axes[2] == pytest.approx(limits.safe_z+1.25)


def test_a_travel_speed_override_only_changes_a_travel_feed():
    job = job_from_dict(document([[[30,0],[30,180]],[[40,270],[40,360]]],1))
    model = concentric()
    limits = limits_from_dict(example_limits())
    records = parse_gcode(compile_job(job,model,limits,
                                      process=Process(a_travel_speed=500)),model)
    angular_travels = [record for index,record in enumerate(records)
                       if index and record.kind=="travel"
                       and record.axes[3] != records[index-1].axes[3]]
    assert angular_travels
    assert all(record.feed==pytest.approx(500*60) for record in angular_travels)


def test_optimized_axial_stroke_reversal_accounts_for_xyz_travel():
    job = job_from_dict(document([[[20,0],[200,0]],[[20,0],[200,10]]],1))
    model = concentric()
    limits = limits_from_dict(example_limits())
    records = parse_gcode(compile_job(job,model,limits,
                                      process=Process(optimize_order=True)),model)
    strokes=[]; current=None
    for index,record in enumerate(records):
        if record.kind=="print":
            if current is None:
                current=[records[index-1].axes,record.axes]
            else:
                current[1]=record.axes
        elif current is not None:
            strokes.append(current); current=None
    if current is not None:
        strokes.append(current)
    assert len(strokes)==2
    assert strokes[0][1][0]-strokes[0][0][0] == pytest.approx(180)
    assert strokes[1][1][0]-strokes[1][0][0] == pytest.approx(-180)
    assert strokes[1][0][0] == pytest.approx(strokes[0][1][0])


def test_crown_and_inverse_concentric():
    m = concentric()
    c = Crown(m)
    for phi in [-10,0,90,359,361,720]:
        v = c.point(115,phi,.2)
        assert v[3] == pytest.approx(phi)
        assert v[0] == pytest.approx(215)
        assert v[1] == pytest.approx(150)
        assert v[2] == pytest.approx(75+m.radius(100)+.2)


def test_crown_maximizes_ring_height_and_preserves_material_station():
    m,_ = synthetic()
    c = Crown(m)
    for s in (2,15,80,195):
        for phi in (-20,0,90,180,359,361,720):
            v = c.point(s,phi,.4)
            t = s-COLLAR
            # Direct brute comparison at same motor angle, changing material
            # angle on either side, independent of analytic crown solution.
            for dphi in [-2,-.1,.1,2]:
                z = m.point(t,phi+dphi,v[3])[2]
                # m.point omits h; compare using direct material ring radius.
                z0 = m.point(t,phi,v[3])[2]
                assert z <= z0+1e-9
            inverse = c.material([v])[0]
            assert inverse[0] == pytest.approx(s)
            assert math.hypot(*inverse[1:]) == pytest.approx(m.radius(t)+.4)
            assert math.sin(math.atan2(inverse[1],inverse[2])-math.radians(phi)) == pytest.approx(0,abs=1e-10)


def test_multi_layer_ring_volume_and_winding():
    text, model = compiled()
    records = parse_gcode(text,model)
    assert not any(line.startswith(("G","M")) for line in text.splitlines())
    bead_area = .2*(.44-.2)+math.pi*.1**2
    previous = records[0]
    for layer in (1,2):
        records_print = [r for r in records if r.layer==layer and r.kind=="print"]
        expected_r = model.radius(15)+layer*.2
        assert max(abs(r.axes[2]-75-expected_r) for r in records_print) < 1e-5
        rotation = sum(b.axes[3]-a.axes[3] for a,b in zip(records,records[1:]) if b.kind=="print" and b.layer==layer)
        assert rotation == pytest.approx(360)
        expected = 2*math.pi*(model.radius(15)+(layer-.5)*.2)*bead_area/(math.pi*.875**2)
        assert sum(r.extrusion for r in records_print) == pytest.approx(expected,abs=1e-4)
    for r in records:
        if r.kind=="travel" and r.axes[3]!=previous.axes[3]:
            assert r.axes[2]==previous.axes[2]==170
        previous=r
    data = preview_data(text,model)
    assert data["summary"]["layers"]==2
    assert data["summary"]["filament_mm"]>0
    assert "Reconstructed from emitted physical XYZA/E" in render_html(text,model)


def test_straight_crown_ring_is_not_split_into_short_stop_start_moves():
    text,model = compiled(document(layers=1))
    records = parse_gcode(text,model)
    printed = [record for record in records if record.kind=="print"]
    # The concentric crown has a linear A/E machine path, so geometry-based
    # refinement can preserve the full contour as one G1 move.
    assert len(printed) == 1
    assert printed[0].surface_distance == pytest.approx(
        2*math.pi*(model.radius(30-COLLAR)+.1),rel=1e-8)


def test_rotary_only_feed_uses_rounded_axes():
    model = concentric()
    model.p[6] = 2e-7
    text,model = compiled(document([[[30,0],[30,90]]],layers=1),model)
    records = parse_gcode(text,model)
    start, finish = next((p,q) for p,q in zip(records,records[1:]) if q.kind=="print")
    assert finish.axes[:3] == start.axes[:3]
    duration = abs(finish.axes[3]-start.axes[3]) / (finish.feed/60)
    assert finish.surface_distance/duration == pytest.approx(20.)


def test_rotary_envelope_splits_ring_and_preserves_deposition():
    job = job_from_dict(document(layers=1))
    model = concentric()
    limits = limits_from_dict(example_limits())
    original = parse_gcode(compile_job(job,model,limits),model)
    bounded = parse_gcode(compile_job(job,model,limits,rotary_radius=58.),model)
    printed = [(previous,record) for previous,record in zip(bounded,bounded[1:])
               if record.kind == "print"]
    assert len(printed) > 1
    for previous,record in printed:
        bound = (math.dist(previous.axes[:3],record.axes[:3])
                 + 58.*math.radians(abs(record.axes[3]-previous.axes[3])))
        assert record.surface_distance <= bound + max(.05,bound*.001)
    reference = next(record for record in original if record.kind == "print")
    assert printed[-1][1].axes == reference.axes
    assert sum(record.surface_distance for _,record in printed) == pytest.approx(
        reference.surface_distance)
    assert sum(record.extrusion for _,record in printed) == pytest.approx(
        reference.extrusion, abs=2e-5)


def test_preview_samples_full_rotary_move_instead_of_drawing_its_endpoint_chord():
    doc = document([[[30,0],[30,360]]],1)
    doc["print"]["anchor_ring_width_mm"] = 2
    job = job_from_dict(doc)
    model = concentric()
    limits = limits_from_dict(example_limits())
    text = compile_job(job,model,limits)
    records = parse_gcode(text,model)
    first_print = next(i for i,record in enumerate(records) if record.kind=="print")
    data = preview_data(text,model)
    draw_ends = np.frombuffer(base64.b64decode(data["draw_ends"]),dtype="<u4")
    draw_material = np.frombuffer(
        base64.b64decode(data["draw_material"]),dtype="<f4").reshape((-1,3))
    contour = draw_material[draw_ends[first_print-1]:draw_ends[first_print]+1]
    assert len(contour) >= 70
    assert np.ptp(contour[:,1]) > 100
    assert np.ptp(contour[:,2]) > 100
    assert np.ptp(np.hypot(contour[:,1],contour[:,2])) < .01
    first_two = [k for k,r in enumerate(records) if r.kind=="print"][:2]
    starts = [records[k-1].axes[3] % 360 for k in first_two]
    assert starts[0] != pytest.approx(starts[1])
    for k in first_two:
        assert abs(records[k].axes[3]-records[k-1].axes[3]) == pytest.approx(360)


def test_large_preview_uses_compact_float_arrays():
    text,model = compiled()
    data = preview_data(text,model)
    count = data["summary"]["moves"]
    assert len(base64.b64decode(data["material"])) == count*3*4
    assert len(base64.b64decode(data["machine"])) == count*4*4
    assert len(base64.b64decode(data["layers"])) == count
    html = render_html(text,model)
    assert "Float32Array" in html
    assert "Uint8Array" in html


def test_seam_never_reverses_full_turn():
    text,m = compiled(document([[[30,359],[30,361]],[[45,1],[45,-1]]],1))
    records = parse_gcode(text,m)
    for a,b in zip(records,records[1:]):
        if b.kind=="print":
            assert abs(b.axes[3]-a.axes[3]) <= 3


def test_repeated_strokes_rebase_equivalent_a_coordinates_inside_small_window():
    model = concentric()
    paths = [[[30,0],[30,360]] for _ in range(24)]
    job = job_from_dict(document(paths,1))
    limits = limits_from_dict(example_limits())
    text = compile_job(job,model,limits)
    angles = [r.axes[3] for r in parse_gcode(text,model)]
    assert min(angles) >= limits.initial_a-720
    assert max(angles) <= limits.initial_a+720
    assert max(angles)-min(angles) <= 1440


def test_reverse_x_profile_compiles_and_previews_physical_coordinates():
    forward = concentric()
    profile = dict(forward.describe(),schema_version=1,status="diagnostic_only",
                   axial_direction=-1)
    model = model_from_profile(profile)
    limits = example_limits()
    limits["x"] = [-400,0]
    limits["initial_a_deg"] = 350
    text,model = compiled(document(layers=1),model,limits)
    records = parse_gcode(text,model)
    printed = [r.axes for r in records if r.kind=="print"]
    assert all(v[0] == pytest.approx(-130) for v in printed)
    first_print = next(i for i,r in enumerate(records) if r.kind=="print")
    assert records[first_print-1].axes[3] == pytest.approx(360)
    assert sum(records[i].axes[3]-records[i-1].axes[3]
               for i,r in enumerate(records) if r.kind=="print") == pytest.approx(-360)
    np.testing.assert_allclose(Crown(model).material(printed)[:,0],30)
    with pytest.raises(ValueError,match="calibration mismatch"):
        parse_gcode(text,forward)


def test_slice_parameters_are_embedded_and_carried_into_printable_header():
    model = concentric()
    limits = limits_from_dict(example_limits())
    text = compile_job(
        job_from_dict(document()), model, limits,
        process=Process(flow=.98, max_flow=5., first_layer_speed=12.,
                        first_layer_fan=35., fan=0., optimize_order=True,
                        a_travel_speed=30., z_offset=.5),
        source_name="a_tool.cylpath.json")
    metadata_lines = [line for line in text.splitlines()
                      if line.startswith("; cyl-probe-slice-parameters-v1=")]
    assert len(metadata_lines) == 1
    metadata = json.loads(metadata_lines[0].split("=", 1)[1])
    assert metadata["source_name"] == "a_tool.cylpath.json"
    assert metadata["design"]["layers"] == 2
    assert metadata["design"]["bead_width_mm"] == .44
    assert metadata["process"]["flow_ratio"] == .98
    assert metadata["process"]["first_layer_speed_mm_s"] == 12.
    assert metadata["process"]["a_travel_speed_deg_s"] == 30.
    assert metadata["machine_limits"]["safe_z_mm"] == limits.safe_z + .5
    assert metadata["calibration"]["profile_sha256"] in text

    printable = preserve_header_metadata(
        text, "; Rotary print. Prepare and arm the fixture before starting.\n"
        "CYL_PRINT_BEGIN Z=150 A=0\n")
    assert header_metadata(printable) == header_metadata(text)
    assert printable.splitlines()[1:3] == list(header_metadata(text))


def test_parser_drops_legacy_zero_position_print_record():
    text, model = compiled()
    records = parse_gcode(text, model)
    first_print = next(index for index, record in enumerate(records)
                       if record.kind == "print")
    previous = records[first_print-1]
    line = (";DRY G1 " + " ".join(
        f"{axis}{value:.6f}" for axis, value in zip("XYZA", previous.axes))
        + f" E0.0000001 F60.000000 ; layer={previous.layer} kind=print"
        " surface_mm=0.000001000")
    lines = text.splitlines()
    insertion = next(index for index, value in enumerate(lines)
                     if "kind=print" in value)
    lines.insert(insertion, line)
    cleaned = parse_gcode("\n".join(lines)+"\n", model)
    assert len(cleaned) == len(records)


def test_compiler_omits_moves_lost_at_gcode_coordinate_precision():
    model = concentric()
    # The gap between strokes is representable in the model but collapses to
    # the preceding endpoint when machine coordinates are written to 6 places.
    doc = document([[[30, 0], [31, 0]],
                    [[31.0000001, 0], [32, 0]]], 1)
    text = compile_job(job_from_dict(doc), model,
                       limits_from_dict(example_limits()))
    travel_lines = [line for line in text.splitlines() if "kind=travel" in line]
    assert len(travel_lines) == 2  # Initial clearance and final clearance only.
    assert len(parse_gcode(text, model)) > 1


def test_executable_upload_requires_the_live_surface_move_module():
    from cyl_probe.web import require_printable_surface_moves

    require_printable_surface_moves({"print_accel_override": True})
    with pytest.raises(ValueError, match="dry-run slicing and download remain available"):
        require_printable_surface_moves({"print_accel_override": False})
    with pytest.raises(ValueError, match="dry-run slicing and download remain available"):
        require_printable_surface_moves({})


def test_profile_mismatch_limits_and_unsafe_records():
    text,m=compiled()
    with pytest.raises(ValueError,match="calibration mismatch"):
        parse_gcode(text,synthetic()[0])
    with pytest.raises(ValueError,match="unrecognized"):
        parse_gcode(text.replace(";DRY G1","G1",1),m)
    bad=example_limits();bad["safe_z_mm"]=130
    with pytest.raises(ValueError,match="clearance"):
        compiled(limits=bad)
    bad=example_limits();bad["a"]=[-10,10]
    with pytest.raises(ValueError,match="A endpoint"):
        compiled(limits=bad)
    bad_doc=document();bad_doc["surface"]["radius_end_mm"]=53
    with pytest.raises(ValueError,match="measured radius"):
        compiled(bad_doc)
    bad_doc=document();bad_doc["paths"][0][0][0]=500
    with pytest.raises(ValueError,match="range"):
        job_from_dict(bad_doc)
    bad_doc=document();bad_doc["print"]["layers"]=2.5
    with pytest.raises(ValueError,match="integral"):
        job_from_dict(bad_doc)
    with pytest.raises(ValueError,match="diagnostic calibration"):
        model_from_profile({"status":"rejected","schema_version":1})


@pytest.mark.parametrize("sign",[1,-1])
def test_optimized_ring_moves_seam_without_breaking_turn(sign):
    model = concentric()
    limits = limits_from_dict({**example_limits(),"initial_a_deg":90.})
    job = job_from_dict(document([[[30,0],[30,120*sign],[30,360*sign]]],1))
    text = compile_job(job,model,limits,process=Process(optimize_order=True))
    records = parse_gcode(text,model)
    first = next(i for i,r in enumerate(records) if r.kind=="print")
    last = max(i for i,r in enumerate(records) if r.kind=="print")
    assert records[first-1].axes[3] == pytest.approx(90.)
    assert records[last].axes[3] == pytest.approx(90.+360.*sign)
    assert all(r.kind=="print" for r in records[first:last+1])


def test_fit_translates_190_mm_frustum_into_measured_taper():
    model = concentric()
    model.p[9:11] = [60.50471578, math.tan(math.radians(5.11617622))]
    doc = document([[[15,0],[205,360]]],1)
    doc["surface"].update(s_end_mm=205.,radius_start_mm=59.,radius_end_mm=42.377)
    job = job_from_dict(doc)
    with pytest.raises(ValueError,match="1.50 mm"):
        check_design(job,model,1.)
    placed = fit_design_placement(job,model)
    assert placed.start == pytest.approx(29.56,abs=.10)
    assert placed.end-placed.start == pytest.approx(190.)
    assert placed.paths[0] == ((placed.start,0.),(placed.end,360.))
    check_design(placed,model,1.)
    assert fit_design_placement(placed,model) is placed


def test_connected_theta_spiral_keeps_winding_and_obeys_a_limits():
    doc = document([[[30, 0], [200, 1800]], [[30, 90], [200, 90]]], 2)
    doc["print"].update(first_layer="theta_rings", other_layers="alternate")
    model = concentric()
    limits = example_limits()
    job = job_from_dict(doc)
    records = parse_gcode(compile_job(job, model, limits_from_dict(limits),
                                     process=Process(first_layer_anchor_overtravel=0)), model)
    indices = [i for i, record in enumerate(records)
               if record.kind == "print" and record.layer == 1]
    assert indices
    assert indices == list(range(indices[0], indices[-1] + 1))
    assert abs(records[indices[-1]].axes[3] - records[indices[0] - 1].axes[3]) == pytest.approx(1800)
    limits["a"] = [-720, 720]
    with pytest.raises(ValueError, match="A endpoint path span"):
        compile_job(job, model, limits_from_dict(limits),
                    process=Process(first_layer_anchor_overtravel=0))


@pytest.mark.parametrize("axis_direction", [1, -1])
@pytest.mark.parametrize("optimize", [False, True])
def test_long_spiral_approach_and_exit_use_nearby_equivalent_angles(axis_direction, optimize):
    from cyl_probe.print_export import executable_gcode

    doc = document([[[30, 0], [195, 93*360+45]], [[30, 18], [195, 18]]], 2)
    doc["print"].update(first_layer="theta_rings", other_layers="alternate",
                        anchor_ring_width_mm=2)
    forward = concentric()
    model = Model(forward.x,forward.p,axis_direction)
    limits = example_limits()
    if axis_direction < 0:
        limits["x"] = [-400,0]
    dry = compile_job(job_from_dict(doc),model,limits_from_dict(limits),
                      process=Process(optimize_order=optimize,cuff_anchor_distance=.2))
    records = parse_gcode(dry,model)
    rotation_travels = [abs(second.axes[3]-first.axes[3])
                        for first,second in zip(records,records[1:]) if second.kind=="travel"]
    assert max(rotation_travels) <= 180.000001
    # Cuff clipping shortens the source a little. The spiral must still
    # deposit continuously for more than 90 turns.
    from itertools import groupby
    runs = [abs(sum(delta for _,delta in group)) for printing,group in groupby(
        ((second.kind=="print", second.axes[3]-first.axes[3])
         for first,second in zip(records,records[1:])),key=lambda item:item[0])
        if printing]
    assert sum(run > 90*360 for run in runs) == 1
    assert "G92" not in executable_gcode(dry,model,195,0)


def test_spiral_declines_multi_turn_travel_for_restrictive_a_limits():
    doc = document([[[30, 0], [195, 99*360]]], 1)
    limits = example_limits()
    limits["a"] = [-18000, 18000]
    with pytest.raises(ValueError, match="A travel to the next path would exceed one revolution"):
        compiled(doc,limits=limits)


@pytest.mark.parametrize("direction", [1, -1])
def test_tapered_spiral_holds_one_surface_feed_through_rotary_speed_limit(direction):
    from cyl_probe.print_export import executable_gcode

    doc = document([[[25, 0], [25, 360*direction], [195, 720*direction],
                     [195, 1080*direction]]], 1)
    doc["print"]["print_speed_mm_s"] = 100
    model = concentric()
    limits = example_limits()
    limits["a_speed_deg_s"] = 90
    dry, _ = compiled(doc, model, limits)
    records = parse_gcode(dry, model)
    expected = (model.radius(195-COLLAR)+.1)*math.radians(90)
    output = executable_gcode(dry, model, 195, 0)
    feeds = [float(line.rsplit("F=",1)[1])/60 for line in output.splitlines()
             if line.startswith("CYL_G1 ")]
    assert len(feeds) == sum(record.kind == "print" for record in records)
    assert feeds == pytest.approx([expected]*len(feeds), rel=2e-5)
    for first, second in zip(records, records[1:]):
        if second.kind == "print":
            speed = max(feeds)*abs(second.axes[3]-first.axes[3])/second.surface_distance
            assert speed <= 90.001
    assert sum(record.extrusion for record in records if record.kind=="print") == pytest.approx(
        sum(record.extrusion for record in parse_gcode(
            compiled(doc, model, example_limits())[0], model) if record.kind=="print"))


def test_first_layer_gap_height_flow_and_later_spacing():
    model = concentric()
    limits = limits_from_dict(example_limits())
    process = Process(flow=.97,first_layer_flow=.89,first_layer_height=.24,
                      release_gap=.035,max_flow=1.25)
    text = compile_job(job_from_dict(document()),model,limits,process=process)
    records = parse_gcode(text,model)
    assert records[0].axes[2] == records[-1].axes[2] == limits.safe_z
    metadata = json.loads(header_metadata(text)[1].split("=",1)[1])
    assert metadata["process"]["first_layer_flow_ratio"] == .89
    assert metadata["process"]["release_gap_mm"] == .035
    radius = model.radius(15)
    for layer,h,top,ratio in [(1,.24,.275,.89),(2,.2,.475,.97)]:
        run = [r for r in records if r.layer==layer and r.kind=="print"]
        assert all(r.axes[2]==pytest.approx(75+radius+top) for r in run)
        length = 2*math.pi*(radius+top-h/2)
        assert sum(r.surface_distance for r in run) == pytest.approx(length)
        volume = sum(r.extrusion for r in run)*math.pi*(limits.filament/2)**2
        assert volume == pytest.approx(length*(h*(.44-h)+math.pi*(h/2)**2)*ratio)
    summary = preview_data(text,model)["summary"]
    assert summary["timing"]["peak_deposition_filament_mm_s"]*math.pi*.875**2 == pytest.approx(1.25)
    assert summary["surface_length_mm"] == pytest.approx(
        sum(r.surface_distance or 0 for r in records),abs=.001)
    assert summary["deposition_runs"] == 2
    # Height and radial gap both count toward the clearance envelope.
    low = limits_from_dict(dict(example_limits(),safe_z_mm=136.45))
    with pytest.raises(ValueError,match="swept envelope"):
        compile_job(job_from_dict(document()),model,low,process=process)


@pytest.mark.parametrize("process",[
    Process(first_layer_height=.45),Process(first_layer_flow=0),
    Process(release_gap=-.01),Process(crown_tolerance=float('nan')),
    Process(spiral_cuffs=True),Process(vase_length=4),Process(vase_pitch=.2),
    Process(vase_pitch=1,first_layer_anchor_overtravel=5),
    Process(vase_pitch=1,spiral_cuffs=True),Process(uniform_speed="yes"),
])
def test_invalid_new_controls_fail_closed(process):
    with pytest.raises(ValueError):
        compile_job(job_from_dict(document()),concentric(),limits_from_dict(example_limits()),
                    process=process)


@pytest.mark.parametrize("direction",[-1,1])
def test_single_helical_wall_replaces_multilayer_artwork(direction):
    from cyl_probe.print_export import executable_gcode
    model = Model(115,concentric().p,direction)
    doc = document([[[15,45],[215,45]],[[100,0],[100,360]]],layers=4)
    doc["print"].update(first_layer="axial_lines",other_layers="alternate",anchor_ring_width_mm=5)
    limits = example_limits()
    if direction < 0:
        limits["x"] = [-400,0]
    text = compile_job(job_from_dict(doc),model,limits_from_dict(limits),
                       process=Process(vase_pitch=.4,vase_length=20.44,optimize_order=True))
    records = parse_gcode(text,model)
    print_ids = [i for i,r in enumerate(records) if r.kind=="print"]
    assert print_ids == list(range(print_ids[0],print_ids[-1]+1))
    assert all(r.layer==1 for r in records)
    first,last = records[print_ids[0]-1],records[print_ids[-1]]
    assert abs(first.axes[3]-last.axes[3]) == pytest.approx(50*360.)
    s = Crown(model).material([first.axes,last.axes])[:,0]
    assert sorted(s) == pytest.approx([194.78,214.78])
    assert preview_data(text,model)["summary"]["deposition_runs"] == 1
    output = executable_gcode(text,model,210,0,later_hotend=200)
    assert "G92" not in output and "M104 S200" not in output
    assert output.count("CYL_G1 ") == len(print_ids)


@pytest.mark.parametrize("direction",[1,-1])
def test_spiral_cuffs_are_two_outside_in_runs_with_start_jogs(direction):
    forward = concentric()
    model = Model(forward.x,forward.p,direction)
    doc = document([[[15,30],[215,30]]],layers=1)
    doc["print"]["anchor_ring_width_mm"] = 5.
    bounds = example_limits()
    bounds["x"] = [-400,400]
    bounds["a"] = [-4320,0]
    limits = limits_from_dict(bounds)
    job = job_from_dict(doc)
    text = compile_job(job,model,limits,process=Process(spiral_cuffs=True,purge_cuff=False))
    records = parse_gcode(text,model)
    runs = []
    for prev,r in zip(records,records[1:]):
        if r.kind=="print":
            if prev.kind!="print":
                runs.append([prev.axes])
            runs[-1].append(r.axes)
    assert len(runs)==3
    for run,ends in zip(runs,[(15.22,19.78),(214.78,210.22)]):
        material = Crown(model).material(run)
        assert material[[0,-1],0] == pytest.approx(ends)
        delta = np.diff(np.array(run)[:,3])
        assert abs(sum(delta)) == pytest.approx(12*360)
        assert np.all(delta*delta[0]>0)
        rotary = np.array(run)[:,3]
        phase = abs(rotary-rotary[0])
        jog = math.degrees(job.width/(model.radius(ends[0]-COLLAR)+job.height/2))
        assert np.min(abs(phase-jog)) < 1e-5
        tip = np.interp(jog,phase,material[:,0])
        assert tip == pytest.approx(np.interp(360+jog,phase,material[:,0]),abs=1e-5)
        assert abs(tip-ends[0]) > abs(np.interp(2*jog,phase,material[:,0])-ends[0])
    assert sorted(Crown(model).material(runs[-1])[[0,-1],0]) == pytest.approx([19.56,210.44])
    with pytest.raises(ValueError,match="zero overtravel"):
        compile_job(job,model,limits,process=Process(spiral_cuffs=True,first_layer_anchor_overtravel=1))


@pytest.mark.parametrize("mode,depth,expected",[
    ("drop",None,[(20.22,209.78)]),
    ("anchor",None,[(19.34,19.34),(19.34,210.66),(210.66,210.66)]),
    ("anchor",0.,[(20.22,20.22),(20.22,209.78),(209.78,209.78)]),
    ("anchor",5.,[(15.22,15.22),(15.22,214.78),(214.78,214.78)]),
])
def test_theta_spiral_cuff_clipping_and_endpoint_anchors(mode,depth,expected):
    spiral = [[17,0],[20.8,3],[18,6],[28,10],[201,730],[213,735],[209.3,738],[213,742]]
    doc = document([spiral,[[50,0],[50,360]]],layers=1)
    doc["print"]["anchor_ring_width_mm"] = 5.
    model = concentric()
    job = job_from_dict(doc)
    limits = limits_from_dict(example_limits())
    text = compile_job(job,model,limits,process=Process(
        spiral_cuffs=True,theta_spiral_orphans=mode,cuff_anchor_distance=depth))
    metadata = json.loads(header_metadata(text)[1].split("=",1)[1])
    assert metadata["process"]["theta_spiral_orphans"] == mode
    runs = []
    records = parse_gcode(text,model)
    for prev,record in zip(records,records[1:]):
        if record.role == "grid":
            if prev.role != "grid":
                runs.append([prev.axes])
            runs[-1].append(record.axes)
    assert len(runs) == len(expected)+1
    for run,ends in zip(runs,expected+[(50,50)]):
        path = Crown(model).material(run)
        assert sorted(path[[0,-1],0]) == pytest.approx(ends)
        if mode == "anchor" and depth != 0. and ends[0] != 50:
            assert abs(run[1][3]-run[0][3]) > 0.


def test_even_turns_preserve_eccentric_crown_and_bound_taper_rate():
    from cyl_probe.toolpath import subdivide
    model = concentric()
    model.p[6] = .25
    crown = Crown(model)
    start,end = (25.,0.),(200.,720.)
    prev = crown.point(*start,.2)
    pieces = list(subdivide(crown,start,end,.2,.1,tolerance=.005))
    assert len(pieces)>8
    for axes,length in pieces:
        phi = (prev[3]+axes[3])/2
        s = start[0]+(end[0]-start[0])*phi/720
        assert np.max(np.abs(crown.point(s,phi,.2)-(prev+axes)/2)) <= .005001
        ds = axes[0]-prev[0]
        for v in (axes,prev):
            radius = model.radius(v[0]-model.x)+.1
            local = math.hypot(ds,ds*model.p[10],radius*math.radians(axes[3]-prev[3]))
            assert abs(local/length-1) <= .005001
        prev = axes


def test_uniform_speed_handles_short_mixed_stroke_and_axis_caps():
    from cyl_probe.print_export import executable_gcode
    doc = document([[[25,0],[26,45],[180,50]]],layers=1)
    job = job_from_dict(doc)
    model = concentric()
    limits = limits_from_dict(dict(example_limits(),a_speed_deg_s=10))
    def speeds(uniform):
        text = compile_job(job,model,limits,process=Process(uniform_speed=uniform))
        return [float(line.rsplit("F=",1)[1])/60
                for line in executable_gcode(text,model,210,0).splitlines()
                if line.startswith("CYL_G1 ")]
    local = speeds(False)
    assert max(local) > 1.5*min(local)
    assert speeds(True) == pytest.approx([min(local)]*len(local),abs=1e-5)


@pytest.mark.parametrize("spiral",[False,True])
def test_separate_cuff_and_body_flow_per_layer_with_volume_cap(spiral):
    doc = document([[[20,0],[210,0]]])
    doc["print"]["anchor_ring_width_mm"] = 2
    model = concentric()
    limits = limits_from_dict(example_limits())
    job = job_from_dict(doc)
    settings = Process(purge_cuff=True,flow=.93,first_layer_flow=.91,cuff_flow=.85,
                       first_layer_cuff_flow=1.1,max_flow=1.,spiral_cuffs=spiral)
    text = compile_job(job,model,limits,process=settings)
    records = parse_gcode(text,model)
    meta = json.loads(header_metadata(text)[1].split("=",1)[1])["process"]
    assert meta["cuff_flow_ratio"]==.85 and meta["first_layer_cuff_flow_ratio"]==1.1
    ratios = {(1,"purge"):1.1,(1,"grid"):.91,(2,"grid"):.93,(1,"cuff"):1.1,(2,"cuff"):.85}
    seen = set()
    for prev,r in zip(records,records[1:]):
        if r.kind!="print":
            if r.kind in ("retract","prime"):
                assert abs(r.extrusion)==limits.retract
            continue
        key = (r.layer,r.role)
        seen.add(key)
        volume = r.extrusion*math.pi*.875**2
        assert volume == pytest.approx(r.surface_distance*(.2*.24+math.pi*.1**2)*ratios[key],abs=2e-7)
        scalar = math.dist(prev.axes[:3],r.axes[:3]) or abs(prev.axes[3]-r.axes[3])
        assert volume*r.feed/60/scalar <= 1.00001
    assert seen==ratios.keys()


@pytest.mark.parametrize("direction",[-1,1])
@pytest.mark.parametrize("optimized",[True,False])
def test_axial_links_follow_short_unwrapped_arcs_without_retraction(direction,optimized):
    from cyl_probe.print_export import executable_gcode
    m = Model(115.,concentric().p,direction)
    lim = example_limits()
    if direction<0:
        lim["x"] = [-400,0]
    doc = document([[[25,a],[195,a]] for a in [359.,1.,3.,90.]],1)
    text = compile_job(job_from_dict(doc),m,limits_from_dict(lim),
                       process=Process(axial_link_mm=3.,optimize_order=optimized,
                                       flow=.86,cuff_flow=.65,no_hop_under_mm=0.))
    records = parse_gcode(text,m)
    links = [i for i,r in enumerate(records) if r.role=="link"]
    assert len(links)==2
    for i in links:
        p,r,q = records[i-1:i+2]
        assert p.role == q.role == "grid"
        assert abs(p.axes[3]-r.axes[3]) == pytest.approx(2.)
        assert p.axes[:3] == r.axes[:3]
        assert r.surface_distance <= 3
        assert r.extrusion*math.pi*.875**2 == pytest.approx(
            r.surface_distance*(.2*.24+math.pi*.1**2)*.86,abs=2e-7)
    summary = preview_data(text,m)["summary"]
    assert summary["deposition_runs"]==2
    assert summary["angular"]["axial_links"]==2
    assert summary["angular"]["longest_link_mm"] <= 3
    output = executable_gcode(text,m,210,0)
    assert output.count("CYL_G1 ")==6 and "G92" not in output


@pytest.mark.parametrize("order,optimize,expected",[
    ("auto",False,["cuff","axial","theta","axial"]),
    ("axial_first",False,["cuff","axial","theta"]),
    ("axial_first",True,["cuff","axial","theta"]),
    ("theta_first",False,["cuff","theta","axial"]),
    ("theta_first",True,["cuff","theta","axial"]),
])
def test_full_grid_path_order_on_each_layer(order,optimize,expected):
    doc = document([[[15,0],[215,0]],[[35,0],[195,720]],[[15,1],[215,1]]],2)
    doc["print"].update(first_layer="both",other_layers="both",anchor_ring_width_mm=2.)
    model = concentric()
    process = Process(grid_path_order=order,optimize_order=optimize,axial_link_mm=3.,
                      uniform_speed=True)
    text = compile_job(job_from_dict(doc),model,limits_from_dict(example_limits()),process=process)
    records = parse_gcode(text,model)
    for layer in (1,2):
        kinds = []
        for prev,move in zip(records,records[1:]):
            if move.layer != layer or move.kind != "print":
                continue
            if move.role == "cuff":
                kinds.append("cuff")
            elif move.role == "link" or move.axes[3] == prev.axes[3]:
                kinds.append("axial")
            else:
                assert move.axes[0] != prev.axes[0]  # The theta path is a spiral.
                kinds.append("theta")
        assert [kind for kind,_ in groupby(kinds)] == expected
        assert sum(r.layer == layer and r.role == "link" for r in records) == (order != "auto")


def test_links_exclude_different_stations_cuffs_theta_and_layer_transitions():
    doc = document([[[15,0],[215,0]],[[15,1],[215,1]],[[20,2],[210,2]],
                    [[100,1],[100,4]]],2)
    doc["print"]["anchor_ring_width_mm"]=2.
    model = concentric()
    text = compile_job(job_from_dict(doc),model,limits_from_dict(example_limits()),
                       process=Process(axial_link_mm=2,lock_cuff_seams=True))
    records = parse_gcode(text,model)
    links = [i for i,r in enumerate(records) if r.role=="link"]
    assert len(links)==2
    for i in links:
        assert records[i-1].role==records[i+1].role=="grid"
        assert records[i-1].layer==records[i+1].layer
    for layer in (1,2):
        i=next(i for i,r in enumerate(records) if r.layer==layer and r.role in ("purge","cuff"))
        assert records[i-1].axes[3]%360==pytest.approx(0.)


def test_linked_axial_run_uses_one_feed_until_a_gap_or_layer_change():
    from cyl_probe.print_export import executable_gcode
    doc = document([[[25,a],[195,a]] for a in [359.,1.,3.,90.]],2)
    model = concentric()
    limits = limits_from_dict(dict(example_limits(),a_speed_deg_s=10))
    dry = compile_job(job_from_dict(doc),model,limits,
                      process=Process(uniform_speed=True,axial_link_mm=3.))
    records = parse_gcode(dry,model)
    assert [r.layer for r in records if r.role=="link"] == [1,1,2,2]
    speeds = [float(line.rsplit("F=",1)[1])/60
              for line in executable_gcode(dry,model,210,0).splitlines()
              if line.startswith("CYL_G1 ")]
    assert len(speeds)==12
    for i in (0,6):
        assert speeds[i:i+5] == pytest.approx([speeds[i]]*5,abs=1e-5)
        assert speeds[i] < speeds[i+5]
    assert speeds[0] < speeds[6]


@pytest.mark.parametrize("angle,reversed_path", [(-10,False),(10,True)])
def test_registration_diagnostic_distinguishes_displaced_angle_and_refuses_resets(angle,reversed_path):
    from cyl_probe.print_export import executable_gcode
    from cyl_probe.registration import registration_report
    model = Model(115.,concentric().p,-1)
    limits = dict(example_limits(),x=[-400,0])
    doc = document([[[30,359],[90,361]],[[30,angle],[90,angle]]],2)
    text,_ = compiled(doc,model,limits)
    output = preserve_header_metadata(text,executable_gcode(text,model,210,0))
    audit = registration_report(output,[1,2])
    assert all(x["max_phase_deg"] < .00001 for x in audit["comparisons"])
    # One choice reverses the first path on layer two. The vertex sets
    # still agree even though the ordered comparison sees swapped ends.
    assert audit["ordered_vertices"]["max_a_residual_deg"] == pytest.approx(2 if reversed_path else 0)
    lines = output.splitlines()
    for i in range(len(lines)-1,-1,-1):
        if lines[i].startswith("CYL_G1 "):
            a=next(w for w in lines[i].split() if w.startswith("A="))
            winding = lines.copy()
            winding[i]=lines[i].replace(a,"A="+str(float(a[2:])+360.))
            jumped = registration_report("\n".join(winding),[1,2])
            assert jumped["ordered_vertices"]["max_a_residual_deg"] == pytest.approx(360.)
            assert jumped["ordered_vertices"]["worst_a_lines"][1]==i+1
            lines[i]=lines[i].replace(a,"A="+str(float(a[2:])+2.))
            break
    shifted = registration_report("\n".join(lines),[1,2])
    assert max(x["max_phase_deg"] for x in shifted["comparisons"]) == pytest.approx(2.)
    with pytest.raises(ValueError,match="Unsupported command"):
        registration_report(output.replace("G90","G90\nG92 A0"),[1,2])


@pytest.mark.parametrize("cuff,expected", [(None,.91),(.85,.85)])
def test_cuff_inheritance_and_disabled_links(cuff,expected):
    model = concentric()
    doc = document([[[25,359],[190,359]],[[25,1],[190,1]]],1)
    doc["print"]["anchor_ring_width_mm"]=2.
    dry = compile_job(job_from_dict(doc),model,limits_from_dict(example_limits()),
                      process=Process(first_layer_flow=.91,cuff_flow=cuff))
    summary = preview_data(dry,model)["summary"]
    assert summary["angular"]["axial_links"]==0
    assert not any(r.role=="link" for r in parse_gcode(dry,model))
    meta = json.loads(header_metadata(dry)[1].split("=",1)[1])["process"]
    assert meta["first_layer_cuff_flow_ratio"]==expected


def test_optimized_endpoint_score_uses_actual_unwrapped_turn(monkeypatch):
    # After winding, the closer endpoint needs a 2 degree turn. The farther
    # end shares the angular phase but would require a full clearance lift.
    from cyl_probe import travel
    monkeypatch.setattr(travel,"order_paths",lambda paths,*args:paths)
    doc = document([[[30,0],[190,719]],[[190,1],[200,359]]],1)
    model = concentric()
    limits = limits_from_dict(dict(example_limits(),xyz_speed_mm_s=200,a_speed_deg_s=10))
    dry = compile_job(job_from_dict(doc),model,limits,process=Process(optimize_order=True))
    records = parse_gcode(dry,model)
    runs = [p for p,r in zip(records,records[1:]) if p.kind!="print" and r.kind=="print"]
    assert len(runs)==2
    assert runs[-1].axes[3]==pytest.approx(721.)
    assert runs[-1].axes[0]==pytest.approx(model.x+190-COLLAR)


def test_grid_reversals_are_distinct_from_wraps_and_repositions():
    model = concentric()
    doc = document([[[25,359],[55,361],[75,361],[95,360],[115,358]],
                    [[140,35],[160,40]]],1)
    dry,_ = compiled(doc,model)
    angles = preview_data(dry,model)["summary"]["angular"]
    assert angles["grid_reversals"]==1
    assert angles["grid_turn_crossings"]==2
    assert angles["max_grid_move_deg"] <= 5.
    assert angles["max_travel_deg"] > 30.


@pytest.mark.parametrize("spiral",[False,True])
@pytest.mark.parametrize("direction",[1,-1])
def test_large_cuff_purge_and_cold_staging(spiral,direction):
    from cyl_probe.print_export import executable_gcode
    doc = document([[[205,0],[25,0]]])
    doc["print"].update(anchor_ring_width_mm=5.,print_speed_mm_s=80.)
    model, _ = synthetic()
    model = Model(model.x if direction==1 else model.x-400,model.p,direction)
    limits = limits_from_dict(example_limits())
    text = compile_job(job_from_dict(doc),model,limits,
                       process=Process(purge_cuff=True,spiral_cuffs=spiral,uniform_speed=True,travel_margin=.5))
    records = parse_gcode(text,model)
    ids = [i for i,r in enumerate(records) if r.role=="purge"]
    assert ids and ids == list(range(ids[0],ids[-1]+1))
    assert all(r.kind!="print" for r in records[:ids[0]])
    assert all(records[i].layer==1 for i in ids)
    assert abs(records[ids[-1]].axes[3]-records[ids[0]-1].axes[3]) == pytest.approx(360)
    positions = Crown(model).material([r.axes for r in records])[:,0]
    assert np.allclose(positions[ids],13.,atol=.00001)
    assert min(min(positions[i-1:i+1]) for i,r in enumerate(records) if r.role=="cuff" and r.layer==1)==pytest.approx(15.22)
    first_cuff = next(i for i,r in enumerate(records) if r.role=="cuff")
    assert any(r.axes[2]==limits.safe_z for r in records[ids[-1]+1:first_cuff])
    for i in ids:
        p,q = records[i-1], records[i]
        seconds = math.dist(p.axes[:3],q.axes[:3])*60/q.feed
        assert q.surface_distance/seconds == pytest.approx(20.,abs=.001)
    out = executable_gcode(text,model,210,55).splitlines()
    start = next(i for i,line in enumerate(out) if line.startswith("G1 "))
    assert "kind=start" in out[start] and "Z170.000000" in out[start]
    assert out[start+1:start+4]==["M400","M190 S55","M109 S210"]
    assert not any(line.startswith(("M104","M109","CYL_G1")) for line in out[:start])


def test_mandrel_purge_rejects_design_in_reserved_strip():
    doc = document()
    doc["surface"]["s_start_mm"] = 13.
    with pytest.raises(ValueError,match="purge would overlap"):
        compile_job(job_from_dict(doc),concentric(),limits_from_dict(example_limits()),
                    process=Process(purge_cuff=True))
