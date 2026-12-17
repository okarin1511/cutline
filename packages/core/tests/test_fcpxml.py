from __future__ import annotations

import copy
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from cutline_core import fcpxml
from cutline_core import timeline as tlm
from cutline_core.diff import diff
from cutline_core.merge import merge
from cutline_core.repo import Repo
from cutline_core.timeline import Timeline

FIX = Path(__file__).parent / "fixtures" / "review.fcpxml"


def read(text: str | None = None, prev: Timeline | None = None) -> Timeline:
    return fcpxml.loads(text if text is not None else FIX.read_text(), prev)


def by_name(tl: Timeline, name: str) -> tlm.Item:
    return next(it for t in tl.tracks for it in t.items if it.name == name)


def track_of(tl: Timeline, name: str) -> tlm.Track:
    return next(t for t in tl.tracks for it in t.items if it.name == name)


def at_s(tl: Timeline, name: str) -> float:
    return tl.clips()[by_name(tl, name).id][3] / tl.rate


def roundtrip(tl: Timeline) -> Timeline:
    return read(fcpxml.dumps(tl), prev=tl)


# ---------- read ----------

def test_rate_and_tracks() -> None:
    tl = read()
    assert tl.rate == 24
    assert [(t.id, t.kind, t.role) for t in tl.tracks] == [
        ("primary", "Video", "picture"), ("lane+1", "Video", "titles"), ("lane-1", "Audio", "music")]
    assert tl.name == "Review v1"


def test_primary_storyline_positions() -> None:
    tl = read()
    assert [it.name for it in tl.tracks[0].items] == ["intro A-roll", "phone B-roll", "Gap", "verdict A-roll"]
    assert [at_s(tl, n) for n in ("intro A-roll", "phone B-roll", "verdict A-roll")] == [0, 12, 24]
    assert by_name(tl, "intro A-roll").start == 240 and by_name(tl, "intro A-roll").dur == 288


def test_connected_clips_absolute_positions() -> None:
    tl = read()
    assert at_s(tl, "Host lower third") == 2  # parent at 0, local 12s, parent start 10s
    assert at_s(tl, "Spec card") == 21  # gap at 20, local 3601s, gap start 3600s
    assert at_s(tl, "Music bed") == 0


def test_roles_gain_color_effects_markers() -> None:
    tl = read()
    assert by_name(tl, "intro A-roll").meta["audio_gain_db"] == -2
    assert by_name(tl, "Music bed").meta["audio_gain_db"] == -12
    broll = by_name(tl, "phone B-roll")
    assert len(broll.meta["color"]) == 1 and "Color Wheels" in broll.meta["color"][0]
    assert len(broll.meta["effects"]) == 1 and "Gaussian Blur" in broll.meta["effects"][0]
    assert by_name(tl, "intro A-roll").markers == [{"name": "sponsor mention", "frame": 360}]


def test_media_urls_and_stable_resource_keys() -> None:
    tl = read()
    a1, a2 = by_name(tl, "intro A-roll"), by_name(tl, "verdict A-roll")
    assert a1.media == a2.media and a1.url == "file:///Volumes/NAS/Phone%20Review/A-roll.mov"
    renumbered = FIX.read_text().replace('"r2"', '"r99"').replace('id="r3"', 'id="r2"').replace('ref="r3"', 'ref="r2"') \
        .replace('"r99"', '"r3"')
    assert by_name(read(renumbered), "intro A-roll").media == a1.media  # same asset, different local id


def test_transition_attached_to_next_clip() -> None:
    tl = read()
    assert "Cross Dissolve" in by_name(tl, "phone B-roll").meta["fcp"]["transition"]["xml"]


def test_titles_with_different_text_are_different_media() -> None:
    tl = read()
    assert by_name(tl, "Host lower third").media != by_name(tl, "Spec card").media


# ---------- write ----------

def test_roundtrip_is_lossless_in_view() -> None:
    tl = read()
    again = roundtrip(tl)
    assert diff(tl, again) == [] and again == tl


def test_noop_save_is_byte_stable() -> None:
    tl = read()
    assert fcpxml.dumps(tl) == fcpxml.dumps(roundtrip(tl))


def test_passthrough_keeps_unmodeled_elements() -> None:
    out = fcpxml.dumps(read())
    for needle in ("Marques Brownlee", "adjust-transform", 'scale="1.1 1.1"', "<keyword", "9999/999166631",
                   "Phone%20Review/A-roll.mov", 'audioRole="dialogue"', "Cross Dissolve", 'tcFormat="NDF"'):
        assert needle in out, needle


def test_output_is_valid_xml_with_unique_ids() -> None:
    root = ET.fromstring(fcpxml.dumps(read()).split("\n", 2)[2])
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    assert len(ids) == len(set(ids))
    refs = {e.get("ref") for e in root.iter() if e.get("ref") and e.tag != "text-style"}
    assert refs <= set(ids)
    styles = {e.get("ref") for e in root.iter("text-style") if e.get("ref")}
    assert styles <= set(ids)


def test_unreferenced_resources_dropped() -> None:
    tl = read()
    tl.tracks[0].items = [it for it in tl.tracks[0].items if it.name != "phone B-roll"]
    out = fcpxml.dumps(tl)
    assert "B-roll phone" not in out and "Gaussian Blur" not in out


def test_child_order_follows_dtd() -> None:
    root = ET.fromstring(fcpxml.dumps(read()).split("\n", 2)[2])
    intro = next(e for e in root.iter("asset-clip") if e.get("name") == "intro A-roll")
    tags = [c.tag for c in intro]
    assert tags.index("adjust-volume") < tags.index("title") < tags.index("marker")
    broll = next(e for e in root.iter("asset-clip") if e.get("name") == "phone B-roll")
    assert [c.tag for c in broll] == ["adjust-transform", "filter-video", "filter-video"]


def test_ripple_trim_moves_connected_clips() -> None:
    tl = read()
    intro = by_name(tl, "intro A-roll")
    intro.dur -= 48  # trim 2s off the out point: everything after shifts left
    out = roundtrip(tl)
    assert at_s(out, "phone B-roll") == 10 and at_s(out, "Spec card") == 19
    assert at_s(out, "Host lower third") == 2  # anchored inside intro, before the trim


def test_trim_in_point_keeps_anchor_source_frame() -> None:
    tl = read()
    intro = by_name(tl, "intro A-roll")
    intro.start += 24  # trim 1s off the head
    intro.dur -= 24
    out = roundtrip(tl)
    assert at_s(out, "Host lower third") == 1


def test_gain_and_color_edits_written() -> None:
    tl = read()
    by_name(tl, "Music bed").meta["audio_gain_db"] = -6
    by_name(tl, "phone B-roll").meta.pop("color")
    out = fcpxml.dumps(tl)
    assert 'amount="-6dB"' in out and "Color Wheels" not in out
    assert diff(tl, read(out, prev=tl)) == []


def test_insert_clip_from_other_resource_needs_resource() -> None:
    tl = read()
    new = copy.deepcopy(by_name(tl, "phone B-roll"))
    new.id = ""
    tl.tracks[0].items.insert(1, new)
    tlm.assign_ids(tl, None)
    out = read(fcpxml.dumps(tl), prev=tl)
    assert [it.name for it in out.tracks[0].items].count("phone B-roll") == 2


def test_parent_removed_reanchors_by_position() -> None:
    tl = read()
    gap = by_name(tl, "Gap")
    tl.tracks[0].items = [it for it in tl.tracks[0].items if it is not gap]
    out = roundtrip(tl)
    assert "Spec card" in [it.name for t in out.tracks for it in t.items]


# ---------- merge with FCPXML timelines ----------

def test_merge_editor_trim_and_sound_gain() -> None:
    base = read()
    ed, snd = copy.deepcopy(base), copy.deepcopy(base)
    by_name(ed, "intro A-roll").dur -= 48
    by_name(snd, "Music bed").meta["audio_gain_db"] = -8
    m, cs = merge(base, ed, snd)
    assert cs == []
    out = roundtrip(m)
    assert at_s(out, "phone B-roll") == 10 and by_name(out, "Music bed").meta["audio_gain_db"] == -8


def test_merge_unions_resources_from_both_sides() -> None:
    base = read()
    ours, theirs = copy.deepcopy(base), copy.deepcopy(base)
    theirs.meta["fcpxml"]["resources"]["kNEWASSET"] = (
        '<asset id="kNEWASSET" name="new shot" uid="NEW" start="0s" duration="60s" hasVideo="1">'
        '<media-rep kind="original-media" src="file:///Volumes/NAS/new.mov" /></asset>')
    shot = copy.deepcopy(by_name(theirs, "phone B-roll"))
    shot.id, shot.name, shot.media, shot.url = "", "new shot", "kNEWASSET", "file:///Volumes/NAS/new.mov"
    shot.meta["fcp"]["attrs"]["ref"] = "kNEWASSET"
    shot.meta["fcp"].pop("transition")
    theirs.tracks[0].items.append(shot)
    tlm.assign_ids(theirs, None)
    by_name(ours, "Music bed").meta["audio_gain_db"] = -3
    m, cs = merge(base, ours, theirs)
    assert cs == [] and "new shot" in [it.name for it in m.tracks[0].items]
    assert 'src="file:///Volumes/NAS/new.mov"' in fcpxml.dumps(m)  # theirs' asset made it into the merged file


# ---------- repo integration ----------

def test_snapshot_fcpxml_and_fcpxmld_and_export(tmp_path: Path) -> None:
    r = Repo.init(tmp_path)
    bundle = tmp_path / "Review.fcpxmld"
    bundle.mkdir()
    (bundle / "Info.fcpxml").write_text(FIX.read_text())
    c1 = r.snapshot(bundle, "v1")
    assert c1 and r.snapshot(bundle, "again") is None
    f = tmp_path / "v2.fcpxml"
    f.write_text(FIX.read_text().replace('amount="-12dB"', 'amount="-9dB"'))
    r.snapshot(f, "v2")
    ops = diff(r.timeline("HEAD~1"), r.timeline("HEAD"))
    assert [o["op"] for o in ops] == ["gain_changed"]
    out = tmp_path / "out.fcpxml"
    fcpxml.write_file(r.timeline("HEAD"), out)
    assert 'amount="-9dB"' in out.read_text()


def test_rejects_non_fcpxml() -> None:
    with pytest.raises(ValueError):
        fcpxml.loads("<xmeml/>")
