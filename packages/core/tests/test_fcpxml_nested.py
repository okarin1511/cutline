"""Merges inside compound clips, secondary storylines and multicam angles (real Final Cut exports)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from test_fcpxml_real import validate

from cutline_core import fcpxml
from cutline_core.diff import diff
from cutline_core.merge import merge
from cutline_core.timeline import Timeline

REAL = Path(__file__).parent / "fixtures" / "real"
PROJECT = (REAL / "otio" / "fcpx_project.fcpxml").read_text()
MULTICAM = (REAL / "openfcpxmlkit" / "MulticamSampleWithCuts.fcpxml").read_text()

# inside compound_clip_1
C_TRIM = ('<asset-clip name="IMG_0857" offset="40s" ref="r9" duration="10s"',
          '<asset-clip name="IMG_0857" offset="40s" ref="r9" duration="8s"')
C_TRIM_OTHER = (C_TRIM[0], '<asset-clip name="IMG_0857" offset="40s" ref="r9" duration="6s"')
C_GAIN = ('<asset-clip name="IMG_0858" offset="60s" ref="r12" duration="10s" audioRole="dialogue" tcFormat="NDF"/>',
          ('<asset-clip name="IMG_0858" offset="60s" ref="r12" duration="10s" audioRole="dialogue" tcFormat="NDF">'
          '<adjust-volume amount="-6dB"/></asset-clip>'))
# inside the secondary storyline
S_TRIM = ('<asset-clip name="IMG_0268" offset="0s" ref="r7" duration="28500/3000s"',
          '<asset-clip name="IMG_0268" offset="0s" ref="r7" duration="24000/3000s"')
S_MARK = ('<marker start="167/30s" duration="100/3000s" value="Marker 4"/>',
          ('<marker start="167/30s" duration="100/3000s" value="Marker 4"/>'
          '<marker start="3s" duration="100/3000s" value="sfx hit"/>'))


def edit(text: str, *pairs: tuple[str, str]) -> str:
    for old, new in pairs:
        assert old in text
        text = text.replace(old, new, 1)
    return text


def three(text: str, ours: list[tuple[str, str]], theirs: list[tuple[str, str]]) -> tuple[Timeline, ...]:
    base = fcpxml.loads(text)
    return base, fcpxml.loads(edit(text, *ours), prev=base), fcpxml.loads(edit(text, *theirs), prev=base)


def compound(tl: Timeline) -> ET.Element:
    res = tl.meta["fcpxml"]["resources"]
    return next(e for e in map(ET.fromstring, res.values()) if e.get("name") == "compound_clip_1")


def storyline(tl: Timeline) -> list[ET.Element]:
    it = next(i for t in tl.tracks for i in t.items if i.meta.get("fcp", {}).get("tag") == "spine")
    return [ET.fromstring(x) for x in it.meta["fcp"]["children"]]


def clip(els: list[ET.Element] | ET.Element, name: str) -> ET.Element:
    return next(e for e in (els.iter() if isinstance(els, ET.Element) else els) if e.get("name") == name)


def test_compound_edits_from_both_sides_merge(tmp_path: Path) -> None:
    base, ours, theirs = three(PROJECT, [C_TRIM], [C_GAIN])
    m, cs = merge(base, ours, theirs)
    assert cs == []
    media = compound(m)
    assert clip(media, "IMG_0857").get("duration") == "8s"
    after = clip(media, "IMG_0858")
    assert after.find("adjust-volume").get("amount") == "-6dB" and after.get("offset") == "58s"  # rippled
    assert fcpxml.dumps(fcpxml.normalize(m)) == fcpxml.dumps(m)
    validate(fcpxml.dumps(m), tmp_path)


def test_compound_same_clip_conflicts_and_choice_applies() -> None:
    base, ours, theirs = three(PROJECT, [C_TRIM], [C_TRIM_OTHER])
    _, cs = merge(base, ours, theirs)
    assert [(c["name"], c["domain"]) for c in cs] == [("compound_clip_1 / IMG_0857", "edit")]
    m, cs2 = merge(base, ours, theirs, {cs[0]["id"]: "theirs"})
    assert cs2[0]["id"] == cs[0]["id"] and clip(compound(m), "IMG_0857").get("duration") == "6s"


def test_storyline_edits_from_both_sides_merge(tmp_path: Path) -> None:
    base, ours, theirs = three(PROJECT, [S_TRIM], [S_MARK])
    m, cs = merge(base, ours, theirs)
    assert cs == []
    inner = storyline(m)
    assert clip(inner, "IMG_0268").get("duration") == "24000/3000s"
    assert "sfx hit" in [mk.get("value") for mk in clip(inner, "IMG_0740").iter("marker")]
    validate(fcpxml.dumps(m), tmp_path)


def test_storyline_keeps_identity_and_shows_in_diff() -> None:
    base, ours, _ = three(PROJECT, [S_TRIM], [S_MARK])
    ids = lambda tl: {i.id for t in tl.tracks for i in t.items if i.meta.get("fcp", {}).get("tag") == "spine"}
    assert ids(base) == ids(ours)
    ops = diff(base, ours)
    assert [o["op"] for o in ops] == ["contents_changed"]


def test_compound_edit_shows_on_every_use_in_diff() -> None:
    base, ours, _ = three(PROJECT, [C_GAIN], [C_GAIN])
    ops = diff(base, ours)
    assert {o["op"] for o in ops} == {"contents_changed"}
    assert {o["name"] for o in ops} == {"compound_clip_1"} and len(ops) >= 2


def test_multicam_angle_edits_from_both_sides_merge(tmp_path: Path) -> None:
    a = '<asset-clip ref="r3" offset="0s" name="4CH001I" start="41029s" duration="13273260/48000s" audioRole="dialogue">'
    b = '<gap name="Gap" offset="0s" start="86400314/24000s" duration="260260/24000s"/>'
    base, ours, theirs = three(MULTICAM, [(a, a + '<adjust-volume amount="-4dB"/>')],
                               [(b, b.replace("260260/24000s", "240240/24000s"))])
    m, cs = merge(base, ours, theirs)
    assert cs == []
    media = next(e for e in map(ET.fromstring, m.meta["fcpxml"]["resources"].values()) if e.tag == "media")
    angles = media.find("multicam").findall("mc-angle")
    assert angles[0].find("asset-clip/adjust-volume").get("amount") == "-4dB"
    assert angles[1].find("gap").get("duration") == "240240/24000s"
    validate(fcpxml.dumps(m), tmp_path)


def test_other_resource_edited_on_both_sides_is_a_conflict() -> None:
    src = 'src="file:///Volumes/Media/otio/IMG_0715.MOV"'
    base, ours, theirs = three(PROJECT, [(src, src.replace("Media", "NAS1"))], [(src, src.replace("Media", "NAS2"))])
    _, cs = merge(base, ours, theirs)
    assert [(c["name"], c["domain"]) for c in cs] == [("IMG_0715", "resource")]
