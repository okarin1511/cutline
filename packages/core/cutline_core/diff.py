"""Typed diff between two timelines, plus a template-based human summary."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .timeline import Item, Timeline

Op = dict[str, Any]  # {"op", "track", "clip", "name", "old", "new"}


def pred(seq: list[str], x: str, allowed: set[str]) -> str | None:
    """Nearest element before x in seq that is in allowed."""
    found = None
    for s in seq:
        if s == x:
            return found
        if s in allowed:
            found = s
    return found


def _order(tl: Timeline, track_id: str) -> list[str]:
    for t in tl.tracks:
        if t.id == track_id:
            return [it.id for it in t.items if it.kind == "clip"]
    return []


def diff(a: Timeline, b: Timeline) -> list[Op]:
    ops: list[Op] = []
    ta, tb = {t.id: t for t in a.tracks}, {t.id: t for t in b.tracks}
    for tid in tb.keys() - ta.keys():
        ops.append({"op": "track_added", "track": tid, "clip": None, "name": tb[tid].name})
    for tid in ta.keys() - tb.keys():
        ops.append({"op": "track_removed", "track": tid, "clip": None, "name": ta[tid].name})

    ca = {k: v for k, v in a.clips().items() if v[2].kind == "clip"}
    cb = {k: v for k, v in b.clips().items() if v[2].kind == "clip"}

    def op(kind: str, cid: str, old: Any = None, new: Any = None) -> None:
        track, _, item, pos = (cb.get(cid) or ca[cid])
        ops.append({"op": kind, "track": track.id, "clip": cid, "name": item.name, "role": track.role,
                    "old": old, "new": new, "at": pos})

    for cid in cb.keys() - ca.keys():
        _, _, it, pos = cb[cid]
        op("clip_added", cid, new={"at": pos, "dur": it.dur})
    for cid in ca.keys() - cb.keys():
        _t, _, it, pos = ca[cid]
        op("clip_removed", cid, old={"at": pos, "dur": it.dur})

    for cid in ca.keys() & cb.keys():
        (t1, _, x, p1), (t2, _, y, p2) = ca[cid], cb[cid]
        if t1.id != t2.id:
            op("clip_moved", cid, {"track": t1.id, "at": p1}, {"track": t2.id, "at": p2})
        else:
            oa, ob = _order(a, t1.id), _order(b, t1.id)
            common = set(oa) & set(ob)
            if pred(oa, cid, common) != pred(ob, cid, common):
                op("clip_moved", cid, {"track": t1.id, "at": p1}, {"track": t2.id, "at": p2})
        if x.media != y.media:
            op("clip_swapped", cid, {"media": x.media, "url": x.url, "name": x.name},
               {"media": y.media, "url": y.url, "name": y.name})
        elif (x.start, x.dur) != (y.start, y.dur) and _tag(x) != "spine":  # a storyline's length is its contents
            op("clip_trimmed", cid, {"in": x.start, "out": x.start + x.dur, "dur": x.dur},
               {"in": y.start, "out": y.start + y.dur, "dur": y.dur})
        if _inside_changed(a, b, x, y):
            op("contents_changed", cid)
        for key, kind in (("speed", "clip_retimed"), ("color", "color_changed"),
                          ("audio_gain_db", "gain_changed"), ("effects", "effects_changed")):
            if x.meta.get(key) != y.meta.get(key):
                op(kind, cid, x.meta.get(key), y.meta.get(key))
        _marker_ops(x.markers, y.markers, lambda k, m, c=cid: op(k, c, None, m) if k.endswith("added")
                    else op(k, c, m, None))

    def tl_marker(kind: str, m: dict[str, Any]) -> None:
        ops.append({"op": kind, "track": None, "clip": None, "name": m["name"],
                    "old": None if kind.endswith("added") else m, "new": m if kind.endswith("added") else None})

    _marker_ops(a.markers, b.markers, tl_marker)
    ops.sort(key=lambda o: (o.get("at") or 0, o["op"], o["clip"] or ""))
    return ops


def _tag(it: Item) -> str | None:
    return (it.meta.get("fcp") or {}).get("tag")


def _inside_changed(a: Timeline, b: Timeline, x: Item, y: Item) -> bool:
    """A secondary storyline's clips, or a compound or multicam clip's media, changed."""
    if _tag(x) == "spine" == _tag(y):
        return x.meta["fcp"].get("children") != y.meta["fcp"].get("children")
    ra, rb = (t.meta.get("fcpxml", {}).get("resources", {}) for t in (a, b))
    old = ra.get(x.media, "")
    return x.media == y.media and old.startswith("<media") and old != rb.get(y.media, old)


def _marker_ops(old: list[dict[str, Any]], new: list[dict[str, Any]], emit: Any) -> None:
    key = lambda m: (m["name"], m["frame"])
    ko, kn = {key(m) for m in old}, {key(m) for m in new}
    for m in new:
        if key(m) not in ko:
            emit("marker_added", m)
    for m in old:
        if key(m) not in kn:
            emit("marker_removed", m)


VERBS = {
    "clip_added": "added", "clip_removed": "removed", "clip_moved": "moved", "clip_trimmed": "trimmed",
    "clip_swapped": "replaced", "clip_retimed": "retimed", "color_changed": "regraded",
    "gain_changed": "changed gain on", "effects_changed": "changed effects on",
    "marker_added": "added marker", "marker_removed": "removed marker",
    "track_added": "added track", "track_removed": "removed track", "contents_changed": "edited inside",
}


def _sentence(o: Op, rate: float) -> str:
    kind, name = o["op"], o["name"] or "clip"
    if kind == "clip_trimmed":
        delta = (o["old"]["dur"] - o["new"]["dur"]) / rate
        if delta == 0:  # same length, different source in: a slip
            return f"slipped {name} by {abs(o['new']['in'] - o['old']['in']) / rate:.1f}s"
        return f"trimmed {name} by {abs(delta):.1f}s" if delta > 0 else f"extended {name} by {abs(delta):.1f}s"
    if kind == "gain_changed":
        d = (o["new"] or 0) - (o["old"] or 0)
        return f"{'lowered' if d < 0 else 'raised'} {name} gain {abs(d):g}dB"
    if kind == "clip_swapped":
        return f"replaced {o['old']['name'] or 'clip'} with {o['new']['name'] or 'clip'}"
    return f"{VERBS[kind]} {name}"


def summary(ops: list[Op], rate: float = 24.0, max_each: int = 3) -> str:
    """'Trimmed intro B-roll by 1.2s, replaced music bed, lowered dialog gain 3dB'. Groups long runs."""
    if not ops:
        return "No changes"
    by: dict[str, list[Op]] = defaultdict(list)
    for o in ops:
        by[o["op"]].append(o)
    parts = []
    for kind, group in by.items():
        if len(group) > max_each:
            noun = "markers" if kind.startswith("marker") else "tracks" if kind.startswith("track") else "clips"
            verb = VERBS[kind].removesuffix(" marker").removesuffix(" track")
            parts.append(f"{verb} {len(group)} {noun}")
        else:
            parts.extend(_sentence(o, rate) for o in group)
    text = ", ".join(parts)
    return text[0].upper() + text[1:]
