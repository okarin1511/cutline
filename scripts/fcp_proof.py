"""Prove Final Cut Pro imports what Cutline writes.

    .venv/bin/python scripts/fcp_proof.py prepare ~/Desktop/cutline-proof
        Writes one cutline-proof-<version>.fcpxml per FCPXML version, each one event holding a project for
        every real export in the test fixtures of that version (as Cutline writes it back), an edited copy of
        each, and merges (trims and gain from two branches, edits inside a compound clip, a secondary
        storyline and multicam angles). Plus single/*.fcpxml, one project per file, to find the culprit if
        Final Cut rejects a file.

    In Final Cut: make a new library, then File > Import > XML for each cutline-proof-*.fcpxml (or run
    open -a "Final Cut Pro" ~/Desktop/cutline-proof/*.fcpxml). Select the library in the sidebar,
    File > Export XML, save it in the same folder.

    .venv/bin/python scripts/fcp_proof.py check ~/Desktop/cutline-proof <exported .fcpxml or .fcpxmld>
        Compares every project Final Cut exported with what Cutline sent: clips, order, in points, lengths,
        lanes, markers. Exit code 1 if anything moved or is missing.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from itertools import zip_longest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "packages" / "core" / "tests"
sys.path.insert(0, str(TESTS))

from test_fcpxml_nested import C_GAIN, C_TRIM, MULTICAM, PROJECT, S_MARK, S_TRIM, three
from test_fcpxml_real import CASES, REAL

from cutline_core import fcpxml
from cutline_core.merge import merge
from cutline_core.timeline import Timeline

EVENT = "Cutline proof"


def projects() -> list[tuple[str, str]]:
    out = []
    for p in CASES:
        name = str(p.relative_to(REAL)).replace("/", " ")
        tl = fcpxml.read_file(p)
        out.append((name, fcpxml.dumps(tl)))
        clips = [it for it in tl.tracks[0].items if it.kind == "clip"]
        if clips:  # the same edit the tests make: trim and regain the first clip, drop the last
            clips[0].dur = max(1, clips[0].dur - 1)
            clips[0].meta["audio_gain_db"] = -3
            if len(clips) > 1:
                tl.tracks[0].items.remove(clips[-1])
            out.append((name + " edited", fcpxml.dumps(tl)))
    merges = {
        "merge compound": (PROJECT, [C_TRIM], [C_GAIN]),
        "merge storyline": (PROJECT, [S_TRIM], [S_MARK]),
        "merge multicam": (MULTICAM, [('duration="13273260/48000s" audioRole="dialogue">',
                                      'duration="13273260/48000s" audioRole="dialogue"><adjust-volume amount="-4dB"/>')],
                           [('duration="260260/24000s"/>', 'duration="240240/24000s"/>')]),
    }
    for name, (text, ours, theirs) in merges.items():
        m, cs = merge(*three(text, ours, theirs))
        assert not cs, f"{name}: {cs}"
        out.append((name, fcpxml.dumps(m)))
    review = fcpxml.read_file(TESTS / "fixtures" / "review.fcpxml")
    ed, snd = copy.deepcopy(review), copy.deepcopy(review)
    next(i for i in ed.tracks[0].items if i.name == "intro A-roll").dur -= 48
    next(i for t in snd.tracks for i in t.items if i.name == "Music bed").meta["audio_gain_db"] = -8
    out.append(("merge trim and gain", fcpxml.dumps(merge(review, ed, snd)[0])))
    return [(f"{n:02d} {name}", text) for n, (name, text) in enumerate(out, 1)]


def version(text: str) -> str:
    return ET.fromstring(text).get("version", "")


def combine(docs: list[tuple[str, str]]) -> str:
    """One document, one event. Resources are shared by id; when two projects carry different content under
    the same id (a compound clip before and after a merge), the later copy gets its own id (and no uid if it is
    a compound or multicam clip, so Final Cut keeps them apart)."""
    root = ET.Element("fcpxml", version=version(docs[0][1]))
    res = ET.SubElement(root, "resources")
    event = ET.SubElement(root, "event", name=f"{EVENT} {root.get('version')}")
    seen: dict[str, str] = {}
    for name, text in docs:
        doc = ET.fromstring(text)
        rename = {}
        for r in doc.find("resources"):
            body = ET.tostring(r, encoding="unicode")
            if r.get("id") in seen and seen[r.get("id")] != body:
                rename[r.get("id")] = f"{r.get('id')}x{len(seen)}"
        for e in doc.iter():
            for a in ("id", "ref", "format"):
                if e.get(a) in rename and e.tag != "text-style":
                    e.set(a, rename[e.get(a)])
        for r in doc.find("resources"):
            if r.get("id") in rename.values() and r.tag == "media":  # effects need their uid; it names the effect
                r.attrib.pop("uid", None)
            if r.get("id") not in seen:
                seen[r.get("id")] = ET.tostring(r, encoding="unicode")
                res.append(r)
        project = doc.find("event/project")
        project.set("name", name)
        event.append(project)
    fcpxml._renumber_text_styles(root)
    ET.indent(root, "    ")
    return fcpxml.HEADER + ET.tostring(root, encoding="unicode") + "\n"


def view(tl: Timeline) -> dict[str, list]:
    """What must survive Final Cut: per lane, every item's kind, name, in point, length and markers."""
    return {t.id: [(it.kind, it.name, it.start, it.dur, sorted(m["frame"] for m in it.markers)) for it in t.items]
            for t in tl.tracks}


def split(text: str) -> dict[str, str]:
    """Final Cut's export, one document per project (ElementTree has no parent links, so sharing is fine)."""
    root = ET.fromstring(text)
    out = {}
    for project in list(root.iter("project")):
        doc = ET.Element("fcpxml", version=root.get("version", "1.11"))
        doc.append(root.find("resources"))
        ET.SubElement(doc, "event", name=EVENT).append(project)
        out[project.get("name", "")] = ET.tostring(doc, encoding="unicode")
    return out


def prepare(out: Path) -> None:
    docs = projects()
    (out / "single").mkdir(parents=True, exist_ok=True)
    for name, text in docs:
        (out / "single" / f"{name}.fcpxml").write_text(text, encoding="utf-8")
    (out / "sent.json").write_text(json.dumps(dict(docs)), encoding="utf-8")
    dtds = Path(os.environ.get("CUTLINE_FCPXML_DTD_DIR", str(TESTS / "fixtures" / "dtd")))
    for v in sorted({version(t) for _, t in docs}, key=lambda v: tuple(map(int, v.split(".")))):
        path = out / f"cutline-proof-{v}.fcpxml"
        group = [(n, t) for n, t in docs if version(t) == v]
        path.write_text(combine(group), encoding="utf-8")
        dtd = dtds / f"FCPXMLv{v.replace('.', '_')}.dtd"
        ok = "no DTD to check against"
        if dtd.exists() and shutil.which("xmllint"):
            r = subprocess.run(["xmllint", "--noout", "--dtdvalid", str(dtd), str(path)],
                               capture_output=True, text=True, check=False)
            ok = "valid" if r.returncode == 0 else "INVALID\n" + r.stderr[:2000]
        print(f"{path.name}: {len(group)} projects, {ok}")


def check(out: Path, exported: Path) -> int:
    sent = json.loads((out / "sent.json").read_text(encoding="utf-8"))
    src = exported / "Info.fcpxml" if exported.is_dir() else exported
    back = split(src.read_text(encoding="utf-8"))
    bad = 0
    for name, text in sent.items():
        if name not in back:
            print(f"MISSING  {name}")
            bad += 1
            continue
        want, got = view(fcpxml.loads(text)), view(fcpxml.loads(back[name]))
        diffs = [f"{t}: {w} -> {g}" for t in sorted(want.keys() | got.keys())
                 for w, g in zip_longest(want.get(t, []), got.get(t, [])) if w != g]
        print(f"{'OK' if not diffs else 'CHANGED':8} {name}" + "".join(f"\n         {d}" for d in diffs[:3]))
        bad += bool(diffs)
    print(f"\n{len(sent) - bad} of {len(sent)} projects came back from Final Cut unchanged")
    return 1 if bad else 0


if __name__ == "__main__":
    cmd, *args = sys.argv[1:] or ["help"]
    if cmd == "prepare" and len(args) == 1:
        prepare(Path(args[0]).expanduser())
    elif cmd == "check" and len(args) == 2:
        sys.exit(check(Path(args[0]).expanduser(), Path(args[1]).expanduser()))
    else:
        print(__doc__)
        sys.exit(2)
