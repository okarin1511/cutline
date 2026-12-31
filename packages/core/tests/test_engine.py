from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import opentimelineio as otio
import pytest

from cutline_core import timeline as tlm
from cutline_core.diff import diff, summary
from cutline_core.merge import merge
from cutline_core.repo import Repo, RepoError
from cutline_core.timeline import Item, Timeline, Track


def clip(cid: str, dur: int = 48, media: str | None = None, start: int = 0, **meta: Any) -> Item:
    return Item(cid, "clip", name=cid, media=media or f"m-{cid}", url=f"/media/{cid}.mov", start=start,
                dur=dur, meta=meta)


def gap(gid: str, dur: int = 24) -> Item:
    return Item(gid, "gap", dur=dur)


def tl(**tracks: list[Item]) -> Timeline:
    return Timeline("t", 24.0, [Track(n, n, "Audio" if n in ("dialog", "music", "sfx") else "Video",
                                      n if n in ("dialog", "music", "sfx") else "picture", items)
                                for n, items in tracks.items()])


def base() -> Timeline:
    return tl(V1=[clip("a"), clip("b"), clip("c"), clip("d")],
              dialog=[clip("d1", audio_gain_db=0), clip("d2", audio_gain_db=0)],
              music=[clip("bed", 192)])


def ids(t: Timeline, track: str) -> list[str]:
    return [it.id for tr in t.tracks if tr.id == track for it in tr.items]


def find(t: Timeline, cid: str) -> Item:
    return t.clips()[cid][2]


def kinds(ops: list[dict[str, Any]]) -> list[str]:
    return sorted(o["op"] for o in ops)


# ---------- normalize / identity ----------

def test_dumps_is_deterministic() -> None:
    assert tlm.dumps(base()) == tlm.dumps(base())


def test_roundtrip_preserves_view() -> None:
    b = base()
    b.tracks[0].items[0].markers = [{"name": "sponsor", "frame": 10}]
    b.markers = [{"name": "ch1", "frame": 0}]
    assert tlm.loads(tlm.dumps(b)) == b


def test_roundtrip_keeps_gaps_and_meta() -> None:
    b = tl(V1=[clip("a", color={"exposure": 0.3}), gap("g1"), clip("b", effects=["blur"])])
    assert tlm.loads(tlm.dumps(b)) == b


def test_noop_save_empty_diff() -> None:
    b = base()
    assert diff(b, tlm.loads(tlm.dumps(b))) == []


def _raw_otio(clips: list[tuple[str, str, int, int]], gap_after: str | None = None) -> otio.schema.Timeline:
    t = otio.schema.Timeline("raw")
    tr = otio.schema.Track("V1")
    for name, url, start, dur in clips:
        tr.append(otio.schema.Clip(name, otio.schema.ExternalReference(target_url=url),
                                   otio.opentime.TimeRange(otio.opentime.RationalTime(start, 24),
                                                           otio.opentime.RationalTime(dur, 24))))
        if name == gap_after:
            tr.append(otio.schema.Gap(source_range=otio.opentime.TimeRange(
                otio.opentime.RationalTime(0, 24), otio.opentime.RationalTime(12, 24))))
    t.tracks.append(tr)
    return t


def test_ids_assigned_on_first_ingest() -> None:
    v = tlm.from_otio(_raw_otio([("a", "/a.mov", 0, 48), ("b", "/b.mov", 0, 48)], gap_after="a"))
    all_ids = [it.id for it in v.tracks[0].items]
    assert all(all_ids) and len(set(all_ids)) == 3 and v.tracks[0].id


def test_noop_save_without_ids_matches_previous() -> None:
    raw = _raw_otio([("a", "/a.mov", 0, 48), ("b", "/b.mov", 0, 48)], gap_after="a")
    first = tlm.from_otio(raw)
    again = tlm.from_otio(raw, prev=first)
    assert again == first and diff(first, again) == []


def test_identity_exact_source_start() -> None:
    first = tlm.from_otio(_raw_otio([("x1", "/x.mov", 0, 48), ("x2", "/x.mov", 100, 48)]))
    swapped = tlm.from_otio(_raw_otio([("x2", "/x.mov", 100, 48), ("x1", "/x.mov", 0, 48)]), prev=first)
    assert [i.id for i in swapped.tracks[0].items] == [first.tracks[0].items[1].id, first.tracks[0].items[0].id]


def test_identity_fuzzy_trim_keeps_id() -> None:
    first = tlm.from_otio(_raw_otio([("a", "/a.mov", 0, 48)]))
    trimmed = tlm.from_otio(_raw_otio([("a", "/a.mov", 12, 30)]), prev=first)
    assert trimmed.tracks[0].items[0].id == first.tracks[0].items[0].id
    assert kinds(diff(first, trimmed)) == ["clip_trimmed"]


def test_identity_fuzzy_picks_largest_overlap() -> None:
    first = tlm.from_otio(_raw_otio([("p", "/x.mov", 0, 50), ("q", "/x.mov", 40, 60)]))
    nxt = tlm.from_otio(_raw_otio([("q", "/x.mov", 45, 50)]), prev=first)
    assert nxt.tracks[0].items[0].id == first.tracks[0].items[1].id


def test_identity_new_media_gets_new_id() -> None:
    first = tlm.from_otio(_raw_otio([("a", "/a.mov", 0, 48)]))
    nxt = tlm.from_otio(_raw_otio([("a", "/a.mov", 0, 48), ("n", "/n.mov", 0, 24)]), prev=first)
    assert kinds(diff(first, nxt)) == ["clip_added"]


def test_existing_cutline_ids_win() -> None:
    v = tlm.loads(tlm.dumps(base()))
    assert ids(v, "V1") == ["a", "b", "c", "d"]


def test_role_guessed_from_track_name() -> None:
    t = otio.schema.Timeline("r")
    t.tracks.append(otio.schema.Track("Dialog A", kind="Audio"))
    t.tracks.append(otio.schema.Track("V2"))
    v = tlm.from_otio(t)
    assert [tr.role for tr in v.tracks] == ["dialog", "picture"]


def test_export_edl_and_fcp_xml(tmp_path: Path) -> None:
    v = tl(V1=[clip("a"), clip("b")])
    for name, adapter in (("out.edl", "cmx_3600"), ("out.xml", "fcp_xml"), ("out.fcpxml", "fcpx_xml")):
        tlm.write_file(v, str(tmp_path / name), adapter)
        assert (tmp_path / name).stat().st_size > 0


# ---------- diff ----------

def test_diff_added_removed() -> None:
    a, b = base(), base()
    b.tracks[0].items.append(clip("e"))
    del b.tracks[0].items[0]
    assert kinds(diff(a, b)) == ["clip_added", "clip_removed"]


def test_diff_trim_in_and_out() -> None:
    a, b = base(), base()
    find(b, "a").start, find(b, "a").dur = 12, 36
    (o,) = diff(a, b)
    assert o["op"] == "clip_trimmed" and o["old"] == {"in": 0, "out": 48, "dur": 48} and o["new"]["in"] == 12


def test_summary_slip_keeps_duration() -> None:
    a, b = base(), base()
    find(b, "a").start = 12  # 0.5s at 24fps, same duration
    (o,) = diff(a, b)
    assert o["op"] == "clip_trimmed" and o["old"]["dur"] == o["new"]["dur"]
    assert summary(diff(a, b)) == "Slipped a by 0.5s"


def test_diff_trim_does_not_report_ripple_as_move() -> None:
    a, b = base(), base()
    find(b, "a").dur = 24
    assert kinds(diff(a, b)) == ["clip_trimmed"]


def test_diff_reorder_is_move() -> None:
    a, b = base(), base()
    v1 = b.tracks[0].items
    v1.insert(3, v1.pop(0))
    assert "clip_moved" in kinds(diff(a, b))


def test_diff_track_move() -> None:
    a, b = base(), base()
    b.tracks.append(Track("V2", "V2", "Video", "graphics", [b.tracks[0].items.pop(1)]))
    assert kinds(diff(a, b)) == ["clip_moved", "track_added"]


def test_diff_swap() -> None:
    a, b = base(), base()
    find(b, "b").media, find(b, "b").name = "m-new", "new shot"
    (o,) = diff(a, b)
    assert o["op"] == "clip_swapped" and o["new"]["name"] == "new shot"


def test_diff_retime() -> None:
    a, b = base(), base()
    find(b, "c").meta["speed"] = 0.5
    assert kinds(diff(a, b)) == ["clip_retimed"]


def test_diff_color_gain_effects() -> None:
    a, b = base(), base()
    find(b, "a").meta["color"] = {"exposure": 0.2}
    find(b, "d1").meta["audio_gain_db"] = -3
    find(b, "c").meta["effects"] = ["blur"]
    assert kinds(diff(a, b)) == ["color_changed", "effects_changed", "gain_changed"]


def test_diff_markers() -> None:
    a, b = base(), base()
    b.markers = [{"name": "ch2", "frame": 100}]
    find(b, "a").markers = [{"name": "note", "frame": 5}]
    assert kinds(diff(a, b)) == ["marker_added", "marker_added"]
    assert kinds(diff(b, a)) == ["marker_removed", "marker_removed"]


def test_diff_track_removed() -> None:
    a, b = base(), base()
    b.tracks.pop()
    assert kinds(diff(a, b)) == ["clip_removed", "track_removed"]


def test_diff_ignores_gaps() -> None:
    a = tl(V1=[clip("a"), gap("g"), clip("b")])
    b = tl(V1=[clip("a"), gap("g", 48), clip("b")])
    assert diff(a, b) == []


def test_diff_record_positions() -> None:
    a, b = base(), base()
    find(b, "a").dur = 24
    find(b, "c").meta["color"] = {"sat": 1.1}
    c = next(o for o in diff(a, b) if o["op"] == "color_changed")
    assert c["at"] == 72  # rippled left by 24


def test_summary_templates() -> None:
    a, b = base(), base()
    find(b, "a").dur = 48 - 29  # 1.2s at 24fps
    find(b, "bed").media, find(b, "bed").name = "m-bed2", "new bed"
    find(b, "d1").meta["audio_gain_db"] = -3
    s = summary(diff(a, b)).lower()
    assert "trimmed a by 1.2s" in s and "replaced bed with new bed" in s and "lowered d1 gain 3db" in s


def test_summary_groups_and_empty() -> None:
    a, b = base(), base()
    for c in "abcd":
        find(b, c).meta["color"] = {"exposure": 0.1}
    assert summary(diff(a, b)) == "Regraded 4 clips"
    assert summary([]) == "No changes"


# ---------- merge ----------

def test_merge_identical_sides() -> None:
    m, cs = merge(base(), base(), base())
    assert cs == [] and diff(base(), m) == []


def test_merge_one_side_only() -> None:
    o = base()
    find(o, "a").dur = 30
    m, cs = merge(base(), base(), o)
    assert cs == [] and find(m, "a").dur == 30


def test_merge_disjoint_clips() -> None:
    o, t = base(), base()
    find(o, "a").dur = 30
    find(t, "d").meta["color"] = {"exposure": 0.2}
    m, cs = merge(base(), o, t)
    assert cs == [] and find(m, "a").dur == 30 and find(m, "d").meta["color"] == {"exposure": 0.2}


def test_merge_disjoint_domains_same_clip() -> None:
    o, t = base(), base()
    find(o, "a").dur = 30
    find(t, "a").meta["color"] = {"exposure": 0.2}
    m, cs = merge(base(), o, t)
    assert cs == [] and find(m, "a").dur == 30 and find(m, "a").meta["color"] == {"exposure": 0.2}


def test_merge_disjoint_tracks() -> None:
    o, t = base(), base()
    find(o, "a").name = "intro"
    find(t, "d2").meta["audio_gain_db"] = -4
    m, cs = merge(base(), o, t)
    assert cs == [] and find(m, "d2").meta["audio_gain_db"] == -4


def test_merge_same_clip_conflict_defaults_ours() -> None:
    o, t = base(), base()
    find(o, "d1").dur = 30
    find(t, "d1").dur = 20
    m, cs = merge(base(), o, t)
    assert [c["id"] for c in cs] == ["d1:edit"] and cs[0]["resolved"] is None and find(m, "d1").dur == 30


def test_merge_conflict_resolve_theirs() -> None:
    o, t = base(), base()
    find(o, "d1").dur = 30
    find(t, "d1").dur = 20
    m, cs = merge(base(), o, t, {"d1:edit": "theirs"})
    assert cs[0]["resolved"] == "theirs" and find(m, "d1").dur == 20


def test_merge_same_change_both_sides_no_conflict() -> None:
    o, t = base(), base()
    find(o, "a").dur = find(t, "a").dur = 30
    m, cs = merge(base(), o, t)
    assert cs == [] and find(m, "a").dur == 30


def test_merge_gain_conflict() -> None:
    o, t = base(), base()
    find(o, "d1").meta["audio_gain_db"] = -3
    find(t, "d1").meta["audio_gain_db"] = -6
    _, cs = merge(base(), o, t)
    assert [c["domain"] for c in cs] == ["audio_gain_db"]


def test_merge_ripple_trim_and_insert() -> None:
    o, t = base(), base()
    find(o, "a").dur = 24  # ripple: b, c, d shift left
    t.tracks[0].items.insert(3, clip("segue", 12))  # insert before d
    m, cs = merge(base(), o, t)
    assert cs == [] and ids(m, "V1") == ["a", "b", "c", "segue", "d"]
    assert m.clips()["d"][3] == 24 + 48 + 48 + 12


def test_merge_ripple_delete_and_edit_later_clip() -> None:
    o, t = base(), base()
    del o.tracks[0].items[0]
    find(t, "c").meta["color"] = {"exposure": 0.4}
    m, cs = merge(base(), o, t)
    assert cs == [] and ids(m, "V1") == ["b", "c", "d"] and m.clips()["c"][3] == 48


def test_merge_ripple_move_and_trim() -> None:
    o, t = base(), base()
    v = o.tracks[0].items
    v.insert(3, v.pop(0))  # a moved to the end
    find(t, "b").dur = 12
    m, cs = merge(base(), o, t)
    assert cs == [] and ids(m, "V1") == ["b", "c", "d", "a"] and find(m, "b").dur == 12


def test_merge_moves_on_theirs_applied() -> None:
    o, t = base(), base()
    v = t.tracks[0].items
    v.insert(0, v.pop(2))  # c to front
    find(o, "d").name = "outro"
    m, cs = merge(base(), o, t)
    assert cs == [] and ids(m, "V1") == ["c", "a", "b", "d"]


def test_merge_move_conflict() -> None:
    o, t = base(), base()
    o.tracks[0].items.insert(0, o.tracks[0].items.pop(3))  # d first
    vt = t.tracks[0].items
    vt.insert(1, vt.pop(3))  # d second
    m, cs = merge(base(), o, t)
    assert [c["domain"] for c in cs] == ["position"] and ids(m, "V1")[0] == "d"
    m2, _ = merge(base(), o, t, {"d:position": "theirs"})
    assert ids(m2, "V1") == ["a", "d", "b", "c"]


def test_merge_both_insert_at_same_place() -> None:
    o, t = base(), base()
    o.tracks[0].items.insert(1, clip("x"))
    t.tracks[0].items.insert(1, clip("y"))
    m, cs = merge(base(), o, t)
    assert cs == [] and set(ids(m, "V1")[1:3]) == {"x", "y"} and len(ids(m, "V1")) == 6


def test_merge_remove_vs_untouched() -> None:
    o = base()
    del o.tracks[0].items[1]
    m, cs = merge(base(), o, base())
    assert cs == [] and "b" not in ids(m, "V1")


def test_merge_remove_vs_edit_conflict() -> None:
    o, t = base(), base()
    del o.tracks[0].items[1]
    find(t, "b").meta["color"] = {"exposure": 1}
    m, cs = merge(base(), o, t)
    assert [c["id"] for c in cs] == ["b:exists"] and "b" not in ids(m, "V1")
    m2, _ = merge(base(), o, t, {"b:exists": "theirs"})
    assert ids(m2, "V1") == ["a", "b", "c", "d"] and find(m2, "b").meta["color"] == {"exposure": 1}


def test_merge_both_remove() -> None:
    o, t = base(), base()
    del o.tracks[0].items[1]
    del t.tracks[0].items[1]
    m, cs = merge(base(), o, t)
    assert cs == [] and ids(m, "V1") == ["a", "c", "d"]


def test_merge_track_added_each_side() -> None:
    o, t = base(), base()
    o.tracks.append(Track("gfx", "gfx", "Video", "graphics", [clip("lt1")]))
    t.tracks.append(Track("sfx", "sfx", "Audio", "sfx", [clip("whoosh")]))
    m, cs = merge(base(), o, t)
    assert cs == [] and [tr.id for tr in m.tracks][-2:] == ["gfx", "sfx"]


def test_merge_track_removed_untouched() -> None:
    o = base()
    o.tracks.pop()
    m, cs = merge(base(), o, base())
    assert cs == [] and "music" not in [tr.id for tr in m.tracks]


def test_merge_track_removed_vs_edited_conflict() -> None:
    o, t = base(), base()
    o.tracks.pop()
    find(t, "bed").meta["audio_gain_db"] = -6
    m, cs = merge(base(), o, t)
    assert {c["domain"] for c in cs} >= {"track"} and "music" not in [tr.id for tr in m.tracks]


def test_merge_clip_moved_to_new_track() -> None:
    o, t = base(), base()
    o.tracks.append(Track("V2", "V2", "Video", "graphics", [o.tracks[0].items.pop(1)]))
    find(t, "b").meta["color"] = {"exposure": 0.5}
    m, cs = merge(base(), o, t)
    assert cs == [] and ids(m, "V2") == ["b"] and find(m, "b").meta["color"] == {"exposure": 0.5}
    assert ids(m, "V1") == ["a", "c", "d"]


def test_merge_markers() -> None:
    b = base()
    b.markers = [{"name": "keep", "frame": 0}, {"name": "drop", "frame": 10}]
    o, t = copy.deepcopy(b), copy.deepcopy(b)
    o.markers = [{"name": "keep", "frame": 0}]
    t.markers = b.markers + [{"name": "new", "frame": 20}]
    m, _cs = merge(b, o, t)
    assert [x["name"] for x in m.markers] == ["keep", "new"]


def test_merge_gaps_follow_edits() -> None:
    b = tl(V1=[clip("a"), gap("g"), clip("b")])
    o, t = copy.deepcopy(b), copy.deepcopy(b)
    o.tracks[0].items[1].dur = 48
    find(t, "b").dur = 10
    m, cs = merge(b, o, t)
    assert cs == [] and m.clips()["b"][3] == 96 and find(m, "b").dur == 10


def test_merge_result_roundtrips() -> None:
    o, t = base(), base()
    find(o, "a").dur = 30
    find(t, "bed").media = "m-x"
    m, _ = merge(base(), o, t)
    assert tlm.loads(tlm.dumps(m)) == m


# ---------- repo ----------

def _write(path: Path, t: Timeline) -> Path:
    tlm.write_file(t, str(path))
    return path


def test_repo_snapshot_and_noop(tmp_path: Path) -> None:
    r = Repo.init(tmp_path)
    f = _write(tmp_path / "cut.otio", base())
    c1 = r.snapshot(f, "v1")
    assert c1 and r.snapshot(f, "again") is None
    assert r.commit(c1)["parents"] == []


def test_repo_rejects_unknown_format(tmp_path: Path) -> None:
    r = Repo.init(tmp_path)
    (tmp_path / "x.prproj").write_bytes(b"x")
    with pytest.raises(RepoError):
        r.snapshot(tmp_path / "x.prproj", "nope")


def test_repo_content_hash_media(tmp_path: Path) -> None:
    (tmp_path / "a.mov").write_bytes(b"frames")
    r = Repo.init(tmp_path)
    f = _write(tmp_path / "cut.otio", tl(V1=[Item("a", "clip", "a", "", str(tmp_path / "a.mov"), 0, 24)]))
    c = r.commit(r.snapshot(f, "v1"))
    (ref,) = r.get_json(c["manifest"])["media"]
    assert ref["hash"] == find(r.timeline("HEAD"), "a").media and len(ref["hash"]) == 64


def test_repo_branch_merge_and_conflict_resolve(tmp_path: Path) -> None:
    r = Repo.init(tmp_path)
    f = tmp_path / "cut.otio"
    r.snapshot(_write(f, base()), "v1")
    r.create_branch("edit")
    r.create_branch("sound")
    r.switch("edit")
    e = base()
    find(e, "d1").dur = 30
    find(e, "a").dur = 30
    r.snapshot(_write(f, e), "edit")
    r.switch("sound")
    s = base()
    find(s, "d1").dur = 20
    find(s, "bed").meta["audio_gain_db"] = -6
    r.snapshot(_write(f, s), "sound")
    r.switch("main")
    oid, cs = r.merge("edit")
    assert cs == [] and oid == r.head("edit")  # fast forward
    oid, cs = r.merge("sound")
    assert oid is None and [c["id"] for c in cs] == ["d1:edit"] and r.merge_state()
    oid, _ = r.resolve_conflict("d1:edit", "theirs")
    m = r.timeline("HEAD")
    assert oid and len(r.commit(oid)["parents"]) == 2 and find(m, "d1").dur == 20 and find(m, "a").dur == 30
    assert r.merge_state() is None


def test_repo_resolve_rev_and_log(tmp_path: Path) -> None:
    r = Repo.init(tmp_path)
    f = tmp_path / "cut.otio"
    c1 = r.snapshot(_write(f, base()), "v1")
    b2 = base()
    find(b2, "a").dur = 10
    c2 = r.snapshot(_write(f, b2), "v2")
    assert r.resolve("HEAD~1") == c1 and r.resolve(c2[:8]) == c2 and r.resolve("main") == c2
    assert [c["message"] for c in r.log()] == ["v2", "v1"]


def test_repo_since_approval(tmp_path: Path) -> None:
    r = Repo.init(tmp_path)
    f = tmp_path / "cut.otio"
    r.snapshot(_write(f, base()), "v3")
    r.approve("HEAD", "sponsor ok", reviewer="sponsor")
    b2 = base()
    find(b2, "c").dur = 30
    r.snapshot(_write(f, b2), "tweak integration")
    a, ops = r.since_approval()
    assert a and a["reviewer"] == "sponsor" and kinds(ops) == ["clip_trimmed"]
