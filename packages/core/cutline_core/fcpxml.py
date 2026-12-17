"""Native FCPXML (Final Cut Pro) read and write, with pass-through.

Mapping to the flat Timeline model:
  primary storyline   -> track "primary"
  connected items     -> track "lane+N" / "lane-N", placed at their absolute time, with meta["anchor"] =
                         {parent clip id, offset in the parent's local time} so they follow ripples on export
  transition          -> meta["fcp"]["transition"] on the clip after it; one after the last clip is
                         timeline meta "tail_transition"
  audition            -> its first pick, modeled like any clip; alternatives raw in meta["fcp"]["audition"]
  adjust-volume       -> meta["audio_gain_db"];  color filters -> meta["color"];  other filters -> meta["effects"]
  marker              -> item.markers
Positions are 0 based; spine offsets are written back from the sequence's first offset (tcStart, often 3600s).
Everything else (titles' text, transforms, keywords, audio components, keyframes, sync clips) is kept as raw XML
and written back unchanged. Secondary storylines are one lane item whose contents stay raw; compound clips and
multicam angles live in their media resource. When both sides of a merge edit inside the same one, `Nested`
parses the contents as their own timeline and merges them clip by clip (see merge.py). Resource ids are
replaced by content derived keys so the same asset has the same id in every export, which lets merges union
resources from both branches.
"""

from __future__ import annotations

import copy
import hashlib
import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path

from .merge import Conflict, _pick3, merge
from .timeline import Item, Timeline, Track, assign_ids

COLOR_WORDS = ("color", "lut", "curves", "hue/sat")
ROLE_MAP = {"dialogue": "dialog", "music": "music", "effects": "sfx", "titles": "titles", "video": "picture"}
RES_ORDER = {"format": 0, "asset": 1, "effect": 2, "media": 3}
# child order inside clip elements, per the FCPXML DTD; unknown tags sit with the story elements
RANK = {"param": 0.0, "text": 0.1, "text-style-def": 0.2, "note": 1, "conform-rate": 2, "timeMap": 3,
        "adjust-volume": 4.5, "adjust-panner": 4.6, "mc-source": 5, "marker": 7, "chapter-marker": 7,
        "rating": 7, "keyword": 7, "analysis-marker": 7, "hidden-clip-marker": 7, "audio-channel-source": 8,
        "audio-role-source": 8, "sync-source": 8, "filter-video": 9, "filter-video-mask": 9,
        "filter-audio": 10, "metadata": 11, "reserved": 12}
GAIN_TAGS = ("asset-clip", "clip", "ref-clip", "sync-clip", "mc-clip", "audio")
HEADER = '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n'


def ftime(s: str | None) -> Fraction:
    """'1001/30000s' or '10s' -> seconds."""
    if not s:
        return Fraction(0)
    n, _, d = s.removesuffix("s").partition("/")
    return Fraction(n) / Fraction(d or 1)


def _frames(s: str | None, fd: Fraction) -> int:
    return round(ftime(s) / fd)


def _tstr(frames: int, fd: Fraction) -> str:
    v = frames * fd
    return f"{v.numerator}s" if v.denominator == 1 else f"{v.numerator}/{v.denominator}s"


def _xml(e: ET.Element) -> str:
    return ET.tostring(e, encoding="unicode")


def _sha(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def _strip_ws(root: ET.Element) -> None:
    for e in root.iter():
        if e.text is not None and not e.text.strip():
            e.text = None
        if e.tail is not None and not e.tail.strip():
            e.tail = None


def _subst(root: ET.Element, keys: dict[str, str]) -> None:
    for e in root.iter():
        for a in ("ref", "format"):
            if e.tag != "text-style" and e.get(a) in keys:
                e.set(a, keys[e.get(a)])


def _resource_keys(resources: ET.Element) -> dict[str, str]:
    """Local id -> stable key. uid when present, else the element's content with dependencies keyed first."""
    local = {r.get("id") for r in resources}
    keys: dict[str, str] = {}
    pending = list(resources)
    while pending:
        progressed = False
        for r in list(pending):
            deps = {e.get(a) for e in r.iter() for a in ("ref", "format")} & local - {r.get("id")}
            if deps - keys.keys():
                continue
            if r.get("uid"):
                basis = f"{r.tag}|{r.get('uid')}"
            else:
                c = copy.deepcopy(r)
                c.attrib.pop("id", None)
                _subst(c, keys)
                basis = _xml(c)
            keys[r.get("id", "")] = "k" + _sha(basis)
            pending.remove(r)
            progressed = True
        if not progressed:
            raise ValueError("FCPXML resources reference each other in a cycle")
    return keys


def _renumber_text_styles(root: ET.Element, per_title: bool = False) -> None:
    """text-style-def ids become ts1, ts2... Per title on read, so raw XML does not depend on document order;
    across the whole document on write, since they are XML IDs and must be unique."""
    n = 0
    for el in root.iter():
        defs = el.findall("text-style-def")
        if not defs:
            continue
        n = 0 if per_title else n
        mapping = {}
        for d in defs:
            n += 1
            mapping[d.get("id")] = f"ts{n}"
            d.set("id", f"ts{n}")
        # only this title's own text: a connected title inside it has its own defs
        for ts in (ts for t in el.findall("text") for ts in t.iter("text-style")):
            if ts.get("ref") in mapping:
                ts.set("ref", mapping[ts.get("ref")])


def _db(amount: str) -> float | int:
    v = float(amount.removesuffix("dB"))
    return int(v) if v.is_integer() else v


def _role(el: ET.Element) -> str:
    if el.tag == "title":
        return "titles"
    r = (el.get("audioRole") or el.get("videoRole") or "").split(".")[0].lower()
    return ROLE_MAP.get(r, r)


def _media_ref(el: ET.Element) -> str:
    """The element's own ref, else the first media descendant's (a connected one only if nothing else has one)."""
    found = [d for d in el.iter() if d is not el and d.get("ref")
             and d.tag in ("video", "audio", "asset-clip", "ref-clip", "mc-clip")]
    return el.get("ref") or next((d.get("ref", "") for d in found if "lane" not in d.attrib),
                                 found[0].get("ref", "") if found else "")


def _item(el: ET.Element, fd: Fraction, srcs: dict[str, str], top: bool) -> Item:
    if el.tag == "audition" and len(el):
        # an audition plays its first pick: model the pick (anything connected to it stays raw),
        # keep the alternatives raw
        it = _item(el[0], fd, srcs, top=False)
        attrs = {k: v for k, v in el.attrib.items() if k not in ("offset", "lane")}
        it.meta["fcp"]["audition"] = {"attrs": attrs, "alternates": [_xml(c) for c in el[1:]]}
        return it
    ref = _media_ref(el)
    media = ref
    if el.tag in ("title", "caption"):
        text = "".join(t for x in el.findall("text") for t in x.itertext()).strip()
        media = f"{ref or el.tag}:{_sha(text)}"
    elif el.tag == "spine":  # a storyline is known by its first clip, so edits inside keep its identity
        first = next((c for c in el if c.tag != "transition"), None)
        media = "storyline:" + _sha(_media_ref(first) if first is not None else "")
    kind = "gap" if el.tag == "gap" else "clip"
    it = Item("", kind, el.get("name", ""), media if kind == "clip" else "", srcs.get(ref, ""),
              _frames(el.get("start"), fd), _frames(el.get("duration"), fd))
    if el.tag == "spine" and len(el):  # storylines have no duration attribute: span their contents
        offs = [_frames(c.get("offset"), fd) for c in el]
        it.dur = max(o + _frames(c.get("duration"), fd) for o, c in zip(offs, el)) - min(offs)
    color, effects, children = [], [], []
    for c in el:
        if "lane" in c.attrib and top:
            continue  # connected item: becomes its own lane item
        if c.tag == "adjust-volume" and set(c.attrib) == {"amount"} and len(c) == 0:
            it.meta["audio_gain_db"] = _db(c.get("amount", "0dB"))
        elif c.tag == "marker" and len(c) == 0 and set(c.attrib) <= {"start", "duration", "value"}:
            it.markers.append({"name": c.get("value", ""), "frame": _frames(c.get("start"), fd)})
        elif c.tag == "filter-video" and any(w in c.get("name", "").lower() for w in COLOR_WORDS):
            color.append(_xml(c))
        elif c.tag in ("filter-video", "filter-audio"):
            effects.append(_xml(c))
        else:
            children.append(_xml(c))
    if color:
        it.meta["color"] = color
    if effects:
        it.meta["effects"] = effects
    it.markers.sort(key=lambda m: (m["frame"], m["name"]))
    it.meta["fcp"] = {
        "tag": el.tag,
        "attrs": {k: v for k, v in el.attrib.items() if k not in ("offset", "start", "duration", "name", "lane")},
        "start_raw": el.get("start"), "dur_raw": el.get("duration"), "children": children,
    }
    return it


def parse(text: str) -> Timeline:
    """FCPXML -> Timeline without ids (call assign_ids next)."""
    root = ET.fromstring(text)
    if root.tag != "fcpxml":
        raise ValueError("not an FCPXML document")
    _strip_ws(root)
    res_el = root.find("resources")
    if res_el is None:
        res_el = ET.Element("resources")
    keys = _resource_keys(res_el)
    _subst(root, keys)
    for r in res_el:
        r.set("id", keys[r.get("id", "")])
    _renumber_text_styles(root, per_title=True)
    resources = {r.get("id", ""): _xml(r) for r in res_el}
    srcs = {r.get("id", ""): rep.get("src", "") for r in res_el.findall("asset")
            for rep in r.findall("media-rep")[:1]}
    project = next(root.iter("project"), None)
    seq = project.find("sequence") if project is not None else next(root.iter("sequence"), None)
    if seq is None:
        raise ValueError("FCPXML has no project or sequence to snapshot")
    fmt = next((r for r in res_el if r.get("id") == seq.get("format")), None)
    fd = ftime(fmt.get("frameDuration") if fmt is not None and fmt.get("frameDuration") else "100/2400s")
    event = next(root.iter("event"), None)

    primary = Track("primary", "Primary storyline", "Video", "picture")
    lanes: dict[int, list[tuple[int, Item, str]]] = {}
    pos, pending_tr = 0, None
    spine = seq.find("spine")
    # spine offsets are in sequence time, which starts at tcStart (usually 0s or 3600s)
    spine_start = spine[0].get("offset") if spine is not None and len(spine) else None
    base = _frames(spine_start or seq.get("tcStart"), fd)
    for el in spine if spine is not None else []:
        if el.tag == "transition":
            pending_tr = {"xml": _xml(el), "rel": _frames(el.get("offset"), fd) - base - pos}
            continue
        it = _item(el, fd, srcs, top=True)
        if pending_tr:
            it.meta["fcp"]["transition"] = pending_tr
            pending_tr = None
        for c in el:
            if "lane" in c.attrib:
                child = _item(c, fd, srcs, top=False)
                off = _frames(c.get("offset"), fd)
                child.meta["anchor"] = {"parent": it, "offset": off, "offset_raw": c.get("offset")}
                lanes.setdefault(int(c.get("lane", "1")), []).append((pos + off - it.start, child, _role(c)))
        primary.items.append(it)
        pos += it.dur

    tracks = [primary]
    for lane in sorted(lanes, key=lambda n: (n < 0, abs(n))):
        entries = sorted(lanes[lane], key=lambda e: e[0])
        roles = [r for _, _, r in entries if r]
        t = Track(f"lane{lane:+d}", f"Lane {lane:+d}", "Audio" if lane < 0 else "Video",
                  Counter(roles).most_common(1)[0][0] if roles else ("audio" if lane < 0 else "picture"))
        cursor = 0
        for at, child, _ in entries:
            if at > cursor:
                t.items.append(Item("", "gap", dur=at - cursor))
            # shortcut: overlapping items in one lane are laid end to end; FCP bumps them to another lane
            t.items.append(child)
            cursor = max(cursor, at) + child.dur
        tracks.append(t)

    meta = {
        "version": root.get("version", "1.11"),
        "fd": _tstr(1, fd),
        "sequence": {k: v for k, v in seq.attrib.items() if k != "duration"},
        "spine_start": spine_start,
        "tail_transition": pending_tr,  # a fade out after the last clip
        "sequence_children": [_xml(c) for c in seq if c.tag != "spine"],
        "project": {k: v for k, v in (project.attrib if project is not None else {}).items()
                    if k not in ("name", "uid", "modDate", "id")},
        "event": event.get("name", "") if event is not None else "",
        "resources": resources,
    }
    return Timeline(project.get("name", "") if project is not None else "", float(1 / fd), tracks, [],
                    {"fcpxml": meta})


def loads(text: str, prev: Timeline | None = None) -> Timeline:
    tl = parse(text)
    assign_ids(tl, prev)
    return tl


def _source(path: str | Path) -> Path:
    p = Path(path)
    return p / "Info.fcpxml" if p.is_dir() else p


def read_file(path: str | Path, prev: Timeline | None = None, assign: bool = True) -> Timeline:
    """.fcpxml file or .fcpxmld bundle."""
    tl = parse(_source(path).read_text(encoding="utf-8"))
    if assign:
        assign_ids(tl, prev)
    return tl


def write_file(tl: Timeline, path: str | Path) -> None:
    Path(path).write_text(dumps(tl), encoding="utf-8")


def normalize(tl: Timeline) -> Timeline:
    """Re-lay connected items from their anchors (after a merge moved their parents)."""
    return loads(dumps(tl), prev=tl)


def _time_attr(raw: str | None, frames: int, fd: Fraction) -> str | None:
    if raw is not None and _frames(raw, fd) == frames:
        return raw
    return _tstr(frames, fd) if frames or raw is not None else None


def _element(it: Item, fd: Fraction, offset: str, lane: int | None = None) -> ET.Element:
    f = it.meta.get("fcp") or {"tag": "gap" if it.kind == "gap" else "asset-clip", "attrs": {}, "children": []}
    el = ET.Element(f["tag"])
    attrs = dict(f["attrs"])
    if "ref" in attrs:
        el.set("ref", attrs.pop("ref"))
    if lane is not None:
        el.set("lane", str(lane))
    el.set("offset", offset)
    if it.name:
        el.set("name", it.name)
    for k, v in (("start", _time_attr(f.get("start_raw"), it.start, fd)),
                 ("duration", _time_attr(f.get("dur_raw"), it.dur, fd))):
        if v is not None and f["tag"] != "spine":
            el.set(k, v)
    for k, v in attrs.items():
        el.set(k, v)
    kids = [ET.fromstring(x) for x in f.get("children", [])]
    # titles, video, gaps and captions carry no audio, so FCP has no volume to adjust on them
    if it.meta.get("audio_gain_db") is not None and f["tag"] in GAIN_TAGS:
        kids.append(ET.Element("adjust-volume", amount=f"{it.meta['audio_gain_db']}dB"))
    for m in it.markers:
        kids.append(ET.Element("marker", start=_tstr(m["frame"], fd), duration=_tstr(1, fd), value=m["name"]))
    kids += [ET.fromstring(x) for x in (it.meta.get("color") or []) + (it.meta.get("effects") or [])]
    el.extend(sorted(kids, key=_rank))
    aud = f.get("audition")
    if aud:  # the pick sits inside the audition, which takes its place in the storyline
        wrap = ET.Element("audition")
        for k in ("lane", "offset"):
            if el.get(k) is not None:
                wrap.set(k, el.attrib.pop(k))
        for k, v in aud["attrs"].items():
            wrap.set(k, v)
        wrap.append(el)
        wrap.extend(ET.fromstring(x) for x in aud["alternates"])
        return wrap
    return el


def _rank(c: ET.Element) -> float:
    if c.tag in RANK:
        return RANK[c.tag]
    return 4 if c.tag.startswith("adjust-") or c.tag == "object-tracker" else 6


def dumps(tl: Timeline) -> str:
    m = tl.meta.get("fcpxml")
    if not m:
        raise ValueError("timeline was not ingested from FCPXML; export it with the OTIO adapter instead")
    fd = ftime(m["fd"])
    root = ET.Element("fcpxml", version=m["version"])
    res = ET.SubElement(root, "resources")
    event = ET.SubElement(root, "event", name=m.get("event") or "Cutline")
    # no project uid: FCP imports the result as a new project instead of touching the original
    proj = ET.SubElement(event, "project", name=tl.name, **m["project"])
    primary = next((t for t in tl.tracks if t.id == "primary"), Track("primary", "", "Video", "picture"))
    seq = ET.SubElement(proj, "sequence", **m["sequence"])
    seq.set("duration", _tstr(sum(i.dur for i in primary.items), fd))
    extra = [ET.fromstring(x) for x in m.get("sequence_children", [])]
    seq.extend(c for c in extra if c.tag == "note")
    spine = ET.SubElement(seq, "spine")
    seq.extend(c for c in extra if c.tag != "note")
    start_raw = m.get("spine_start")
    base = _frames(start_raw or m["sequence"].get("tcStart"), fd)

    def at(frames: int) -> str:
        return start_raw if start_raw and frames == 0 else _tstr(base + frames, fd)

    def transition(tr: dict | None, pos: int) -> None:
        if tr:
            t_el = ET.fromstring(tr["xml"])
            t_el.set("offset", at(pos + tr["rel"]))
            spine.append(t_el)

    placed: dict[str, tuple[ET.Element, int, Item]] = {}
    pos = 0
    for it in primary.items:
        transition(it.meta.get("fcp", {}).get("transition"), pos)
        el = _element(it, fd, at(pos))
        spine.append(el)
        placed[it.id] = (el[0] if el.tag == "audition" else el, pos, it)  # connected items hang off the pick
        pos += it.dur
    transition(m.get("tail_transition"), pos)

    hosts = sorted(placed.values(), key=lambda h: h[1])
    for idx, t in enumerate(tl.tracks):
        if t is primary:
            continue
        lane = int(t.id.removeprefix("lane")) if t.id.startswith("lane") else (idx if t.kind == "Video" else -idx)
        at = 0
        for it in t.items:
            if it.kind == "clip" and hosts:
                a = it.meta.get("anchor") or {}
                if a.get("parent") in placed:
                    host_el, _, _ = placed[a["parent"]]
                    off, raw = a["offset"], a.get("offset_raw")
                else:  # parent was removed: anchor to whatever primary item now sits under it
                    host_el, hpos, host = next((h for h in reversed(hosts) if h[1] <= at), hosts[0])
                    off, raw = host.start + at - hpos, None
                host_el.append(_element(it, fd, raw if raw and _frames(raw, fd) == off else _tstr(off, fd), lane))
            at += it.dur

    for el, _, _ in placed.values():
        el[:] = sorted(el, key=_rank)
    resources = m["resources"]
    used: set[str] = set()
    frontier = [root]
    while frontier:
        found = {e.get(a) for node in frontier for e in node.iter() for a in ("ref", "format")
                 if e.tag != "text-style"} & resources.keys() - used
        used |= found
        frontier = [ET.fromstring(resources[k]) for k in found]
    for k in sorted(used, key=lambda k: (RES_ORDER.get(ET.fromstring(resources[k]).tag, 9), k)):
        res.append(ET.fromstring(resources[k]))
    _renumber_text_styles(root)

    ET.indent(root, "    ")
    return HEADER + _xml(root) + "\n"


def _wrap(fmt: str | None, story: list[ET.Element]) -> ET.Element:
    seq = ET.Element("sequence", format=fmt) if fmt else ET.Element("sequence")
    ET.SubElement(seq, "spine").extend(copy.deepcopy(story))
    return seq


class Nested:
    """Merges edits inside storylines, compound clips and multicam angles when both sides touched the same one.

    The contents are parsed as their own timeline and merged like the main one, so the same per clip rules
    and conflicts apply. Conflict ids are prefixed with the container, so `choices` replay deterministically.
    """

    def __init__(self, base: Timeline, ours: Timeline, theirs: Timeline, choices: dict[str, str]) -> None:
        self.metas = [x.meta["fcpxml"] for x in (base, ours, theirs)]
        self.res = {k: v for m in self.metas for k, v in m["resources"].items()}
        self.version, self.fmt = ours.meta["fcpxml"]["version"], ours.meta["fcpxml"]["sequence"].get("format")
        self.choices = choices
        self.conflicts: list[Conflict] = []

    def _merge_seq(self, prefix: str, label: str, seqs: list[ET.Element]) -> ET.Element:
        tls = []
        for seq in seqs:
            doc = ET.Element("fcpxml", version=self.version)
            ET.SubElement(doc, "resources").extend(ET.fromstring(x) for x in self.res.values())
            ET.SubElement(doc, "project", name="nested").append(copy.deepcopy(seq))
            tls.append(parse(_xml(doc)))
        b, o, t = tls
        # shortcut: track ids stay "primary" / "lane+N" (dumps needs them), so a track removal conflict inside
        # two different containers shares one choice id; prefix them if that ever matters
        for i, tr in enumerate(b.tracks):  # ids from position in base, so conflict ids are the same every run
            for j, it in enumerate(tr.items):
                it.id = f"{prefix}/{i}.{j}"
        assign_ids(b, None)
        assign_ids(o, b)
        assign_ids(t, b)
        m, cs = merge(b, o, t, self.choices)
        for c in cs:
            c["name"] = f"{label} / {c['name'] or 'clip'}"
        self.conflicts += cs
        return ET.fromstring(dumps(m)).find("event/project/sequence")

    def item(self, iid: str, name: str, *states: dict) -> tuple[dict, ...]:
        """Settle what the per domain merge should not see: raw time strings, which only echo the edit
        domain (and are used only while they still match it), and a storyline's contents."""
        if not all("fcp" in s["meta"] for s in states):
            return states
        raw = {k: states[1]["meta"]["fcp"].get(k) for k in ("start_raw", "dur_raw")}
        states = tuple({**s, "meta": {**s["meta"], "fcp": {**s["meta"]["fcp"], **raw}}} for s in states)
        if {s["meta"]["fcp"].get("tag") for s in states} != {"spine"}:
            return states
        kids = [s["meta"]["fcp"]["children"] for s in states]
        val, hit = _pick3(*kids)
        if hit:
            seqs = [_wrap(self.fmt, [ET.fromstring(x) for x in k]) for k in kids]
            val = [_xml(c) for c in self._merge_seq(iid, name or "Storyline", seqs).find("spine")]
        dur = next((s["edit"][6] for s, k in zip(states[1:], kids[1:]) if k == val), states[1]["edit"][6])
        return tuple({**s, "edit": [*s["edit"][:6], dur],
                      "meta": {**s["meta"], "fcp": {**s["meta"]["fcp"], "children": val}}} for s in states)

    def _media(self, key: str, *xs: str) -> str | None:
        eb, eo, et = els = [ET.fromstring(x) for x in xs]
        if {e.tag for e in els} != {"media"}:
            return None
        out = copy.deepcopy(eo)
        for a in {**eb.attrib, **eo.attrib, **et.attrib}:
            v = _pick3(eb.get(a), eo.get(a), et.get(a))[0]  # modDate and the like: ours on conflict
            if v is None:
                out.attrib.pop(a, None)
            else:
                out.set(a, v)
        label = out.get("name") or "Compound clip"
        seqs = [e.find("sequence") for e in els]
        if None not in seqs:
            merged = self._merge_seq(key, label, seqs)
            out[:] = [merged if c.tag == "sequence" else c for c in out]
            return _xml(out)
        mcs = [e.find("multicam") for e in els]
        if None in mcs:
            return None
        angles = [{a.get("angleID"): a for a in mc.findall("mc-angle")} for mc in mcs]
        ab, ao, at = angles
        merged_angles = []
        for aid in [*ao, *(a for a in at if a not in ao)]:
            b, o, t = ab.get(aid), ao.get(aid), at.get(aid)
            raw = [None if x is None else _xml(x) for x in (b, o, t)]
            v, hit = _pick3(*raw)
            if hit and None not in raw:
                ang = copy.deepcopy(o)
                spine = self._merge_seq(f"{key}/{aid}", f"{label} / {o.get('name') or 'angle'}",
                                        [_wrap(mcs[1].get("format"), list(x)) for x in (b, o, t)]).find("spine")
                ang[:] = list(spine)
                merged_angles.append(ang)
            elif v is not None:  # shortcut: an angle deleted on one side and edited on the other keeps ours
                merged_angles.append(ET.fromstring(v))
        mc = out.find("multicam")
        mc[:] = [c for c in mc if c.tag != "mc-angle"] + merged_angles
        return _xml(out)

    def resources(self, conflict: Callable[..., bool]) -> dict[str, str]:
        rb, ro, rt = (m["resources"] for m in self.metas)
        out = {}
        for k in [*ro, *(k for k in rt if k not in ro)]:
            b, o, t = rb.get(k), ro.get(k), rt.get(k)
            v, hit = _pick3(b, o, t)
            if hit:
                merged = self._media(k, b, o, t) if None not in (b, o, t) else None
                if merged is not None:
                    v = merged
                else:
                    name = ET.fromstring(o or t or "<x/>").get("name") or k
                    if conflict(f"{k}:resource", k, name, "resource", "original",
                                "edited" if o else "removed", "edited" if t else "removed"):
                        v = t
            if v is not None:
                out[k] = v
        return out
