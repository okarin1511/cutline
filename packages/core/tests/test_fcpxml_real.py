"""Real Final Cut Pro exports (see fixtures/real/SOURCES.md): read, round-trip, and DTD validation."""

from __future__ import annotations

import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

import pytest

from cutline_core import fcpxml
from cutline_core import timeline as tlm
from cutline_core.diff import diff
from cutline_core.timeline import Timeline

FIXTURES = Path(__file__).parent / "fixtures"
REAL = FIXTURES / "real"
CASES = sorted({p.parent if p.parent.suffix == ".fcpxmld" else p for p in REAL.rglob("*.fcpxml")})
IDS = [str(p.relative_to(REAL)) for p in CASES]
DTD_DIR = os.environ.get("CUTLINE_FCPXML_DTD_DIR")


def body(text: str) -> ET.Element:
    return ET.fromstring(text.split("\n", 2)[2])


def source_root(path: Path) -> ET.Element:
    return ET.parse(path / "Info.fcpxml" if path.is_dir() else path).getroot()


def snapshotted_sequence(root: ET.Element) -> ET.Element:
    project = next(root.iter("project"), None)
    seq = project.find("sequence") if project is not None else next(root.iter("sequence"), None)
    assert seq is not None
    return seq


def roundtrip(tl: Timeline) -> Timeline:
    return fcpxml.loads(fcpxml.dumps(tl), prev=tl)


def test_found_real_fixtures() -> None:
    assert len(CASES) >= 40
    versions = {source_root(p).get("version") for p in CASES}
    assert {"1.8", "1.9", "1.10", "1.11", "1.13", "1.14", "1.15"} <= versions


@pytest.mark.parametrize("path", CASES, ids=IDS)
def test_reads(path: Path) -> None:
    tl = fcpxml.read_file(path)
    assert tl.tracks and tl.tracks[0].id == "primary"
    seq = snapshotted_sequence(source_root(path))
    spine = seq.find("spine")
    assert len(tl.tracks[0].items) == sum(e.tag != "transition" for e in (spine if spine is not None else []))


@pytest.mark.parametrize("path", CASES, ids=IDS)
def test_roundtrip_lossless_in_view(path: Path) -> None:
    tl = fcpxml.read_file(path)
    assert diff(tl, roundtrip(tl)) == []


@pytest.mark.parametrize("path", CASES, ids=IDS)
def test_noop_save_byte_stable(path: Path) -> None:
    tl = fcpxml.read_file(path)
    out = fcpxml.dumps(tl)
    assert fcpxml.dumps(roundtrip(tl)) == out


@pytest.mark.parametrize("path", CASES, ids=IDS)
def test_refs_resolve_and_ids_unique(path: Path) -> None:
    root = body(fcpxml.dumps(fcpxml.read_file(path)))
    ids = [e.get("id") for e in root.iter() if e.get("id")]
    assert len(ids) == len(set(ids))
    refs = {e.get(a) for e in root.iter() for a in ("ref", "format") if e.get(a) and e.tag != "text-style"}
    assert refs <= set(ids)
    styles = {e.get("ref") for e in root.iter("text-style") if e.get("ref")}
    assert styles <= set(ids)


@pytest.mark.parametrize("path", CASES, ids=IDS)
def test_sequence_passes_through_every_element(path: Path) -> None:
    """Nothing inside the snapshotted sequence is dropped or invented, only rewritten."""
    src = Counter(e.tag for e in snapshotted_sequence(source_root(path)).iter())
    seq = body(fcpxml.dumps(fcpxml.read_file(path))).find("event/project/sequence")
    assert seq is not None
    out = Counter(e.tag for e in seq.iter())
    assert out == src


# ---------- mapping rules found in real exports ----------

KIT = REAL / "openfcpxmlkit"


def item(tl: Timeline, name: str) -> tlm.Item:
    return next(it for t in tl.tracks for it in t.items if it.name == name)


def test_spine_offsets_start_at_tc_start() -> None:
    tl = fcpxml.read_file(KIT / "TransitionMarkers1.fcpxml")  # tcStart="3600s"
    assert [tl.clips()[it.id][3] for it in tl.tracks[0].items] == [0, 240, 480]
    spine = body(fcpxml.dumps(tl)).find("event/project/sequence/spine")
    assert [e.get("offset") for e in spine if e.tag == "title"] == ["3600s", "3610s", "3620s"]


def test_transition_after_last_clip_kept() -> None:
    out = body(fcpxml.dumps(fcpxml.read_file(KIT / "TransitionMarkers1.fcpxml")))
    spine = out.find("event/project/sequence/spine")
    assert spine[-1].tag == "transition" and spine[-1].get("offset") == "3629s"


def test_audition_plays_its_first_pick() -> None:
    tl = fcpxml.read_file(KIT / "AuditionMarkers.fcpxml")
    aud = tl.tracks[0].items[0]
    assert (aud.name, aud.dur) == ("Basic Title 1", 300)
    aud.dur -= 30  # edits land on the active pick, the alternative is untouched
    aud.markers.append({"name": "check", "frame": aud.start + 10})
    text = fcpxml.dumps(tl)
    out = body(text).find("event/project/sequence/spine/audition")
    assert set(out.attrib) == {"offset"} and [c.tag for c in out] == ["title", "title"]
    assert [(t.get("name"), t.get("duration")) for t in out] == [("Basic Title 1", "9009/1000s"),
                                                                 ("Basic Title 2", "1201200/120000s")]
    again = fcpxml.loads(text, prev=tl)
    assert diff(tl, again) == [] and "check" in [m["name"] for m in again.tracks[0].items[0].markers]


def test_gain_not_written_where_fcp_has_no_audio() -> None:
    tl = fcpxml.read_file(KIT / "TitlesRoles.fcpxml")
    title = next(it for it in tl.tracks[0].items if it.meta["fcp"]["tag"] == "title")
    title.meta["audio_gain_db"] = -6
    assert all(c.tag != "adjust-volume" for t in body(fcpxml.dumps(tl)).iter("title") for c in t)


def test_captions_with_different_text_are_different_media() -> None:
    tl = fcpxml.read_file(KIT / "CaptionSample.fcpxml")
    caps = [it for t in tl.tracks[1:] for it in t.items if it.kind == "clip"]
    assert len(caps) == 45 and all(it.media.startswith("caption:") for it in caps)


def test_connected_split_audio_finds_media_in_lane() -> None:
    tl = fcpxml.read_file(REAL / "otio" / "fcpx_project.fcpxml")
    audio = next(t for t in tl.tracks if t.id == "lane-1").items
    assert all(it.media for it in audio if it.kind == "clip")


def test_child_order_audio_channel_source_after_markers() -> None:
    out = body(fcpxml.dumps(fcpxml.read_file(KIT / "AudioOnly.fcpxml")))
    for clip in out.iter("asset-clip"):
        tags = [c.tag for c in clip]
        if "audio-channel-source" in tags and "marker" in tags:
            assert tags.index("audio-channel-source") > max(i for i, t in enumerate(tags) if t == "marker")


@pytest.mark.parametrize("path", CASES, ids=IDS)
def test_edited_output_keeps_refs(path: Path, tmp_path: Path) -> None:
    """Trim and regain the first clip, drop the last: the result still resolves and validates."""
    tl = fcpxml.read_file(path)
    clips = [it for it in tl.tracks[0].items if it.kind == "clip"]
    if not clips:
        pytest.skip("empty timeline")
    clips[0].dur = max(1, clips[0].dur - 1)
    clips[0].meta["audio_gain_db"] = -3
    if len(clips) > 1:
        tl.tracks[0].items.remove(clips[-1])
    text = fcpxml.dumps(tl)
    root = body(text)
    ids = {e.get("id") for e in root.iter() if e.get("id")}
    assert {e.get("ref") for e in root.iter() if e.get("ref") and e.tag != "text-style"} <= ids
    assert fcpxml.dumps(fcpxml.loads(text, prev=tl)) == text
    if DTD_DIR:
        validate(text, tmp_path)


# ---------- DTD validation ----------


def validate(text: str, tmp_path: Path) -> None:
    if not DTD_DIR:
        pytest.skip("set CUTLINE_FCPXML_DTD_DIR (scripts/fetch-fcpxml-dtds.sh downloads the DTDs)")
    if not shutil.which("xmllint"):
        pytest.skip("xmllint not installed")
    version = body(text).get("version", "")
    dtd = Path(DTD_DIR) / f"FCPXMLv{version.replace('.', '_')}.dtd"
    if not dtd.exists():
        pytest.skip(f"no DTD for FCPXML {version} in {DTD_DIR}")
    out = tmp_path / "out.fcpxml"
    out.write_text(text, encoding="utf-8")
    r = subprocess.run(["xmllint", "--noout", "--dtdvalid", str(dtd), str(out)],
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr[:2000]


@pytest.mark.parametrize("path", CASES, ids=IDS)
def test_output_validates_against_dtd(path: Path, tmp_path: Path) -> None:
    validate(fcpxml.dumps(fcpxml.read_file(path)), tmp_path)


def test_hand_written_fixture_output_validates_against_dtd(tmp_path: Path) -> None:
    validate(fcpxml.dumps(fcpxml.read_file(FIXTURES / "review.fcpxml")), tmp_path)
