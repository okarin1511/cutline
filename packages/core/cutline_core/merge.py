"""Three way timeline merge. Clips merge per domain; order merges by clip id, so ripples just work.

Conflicts default to ours and are never silently dropped: every one is returned, and
`choices` ({conflict_id: "ours" | "theirs"}) re-runs the merge with that side taken.
"""

from __future__ import annotations

from typing import Any

from .diff import pred
from .timeline import ROLE_KEYS, Item, Timeline, Track

Conflict = dict[str, Any]  # {"id", "clip", "name", "domain", "base", "ours", "theirs", "resolved"}
State = dict[str, Any] | None  # domain -> value, None = item absent


def _split(track_id: str, it: Item) -> dict[str, Any]:
    meta = dict(it.meta)
    d = {"edit": [track_id, it.kind, it.name, it.media, it.url, it.start, it.dur]}
    for k in ROLE_KEYS:
        d[k] = meta.pop(k, None)
    d["markers"] = it.markers
    d["meta"] = meta
    return d


def _join(iid: str, d: dict[str, Any]) -> tuple[str, Item]:
    track_id, kind, name, media, url, start, dur = d["edit"]
    meta = dict(d["meta"])
    meta.update({k: d[k] for k in ROLE_KEYS if d[k] is not None})
    return track_id, Item(iid, kind, name, media, url, start, dur, meta, list(d["markers"]))


def _states(tl: Timeline) -> dict[str, dict[str, Any]]:
    return {iid: _split(t.id, it) for iid, (t, _, it, _) in tl.clips().items()}


def _pick3(b: Any, o: Any, t: Any) -> tuple[Any, bool]:
    """Standard three way pick. Returns (value, conflicted); conflicted value is ours."""
    if o == t or t == b:
        return o, False
    if o == b:
        return t, False
    return o, True


def merge(base: Timeline, ours: Timeline, theirs: Timeline,
          choices: dict[str, str] | None = None) -> tuple[Timeline, list[Conflict]]:
    choices = choices or {}
    conflicts: list[Conflict] = []

    def conflict(cid: str, iid: str, name: str, domain: str, b: Any, o: Any, t: Any) -> bool:
        """Record a conflict; True means take theirs."""
        side = choices.get(cid)
        if domain == "edit":
            b, o, t = (_edit_view(x) for x in (b, o, t))
        conflicts.append({"id": cid, "clip": iid, "name": name, "domain": domain,
                          "base": b, "ours": o, "theirs": t, "resolved": side})
        return side == "theirs"

    # tracks
    tb, to, tt = ({t.id: t for t in x.tracks} for x in (base, ours, theirs))
    track_ids = [t.id for t in ours.tracks] + [t.id for t in theirs.tracks if t.id not in to]
    keep_tracks: dict[str, Track] = {}
    for tid in track_ids:
        b, o, t = tb.get(tid), to.get(tid), tt.get(tid)
        if o and t:
            attrs = [_pick3(*(None if x is None else getattr(x, a) for x in (b, o, t)))[0]
                     for a in ("name", "kind", "role")]
            keep_tracks[tid] = Track(tid, *attrs)
        elif b is None:
            keep_tracks[tid] = Track(tid, (o or t).name, (o or t).kind, (o or t).role)
        else:  # removed on one side: conflict if the other side touched it
            survivor = o or t
            if _track_sig(b) != _track_sig(survivor):
                take_theirs = conflict(f"{tid}:track", tid, b.name, "track",
                                       "present", "present" if o else "removed", "present" if t else "removed")
                if take_theirs == bool(t):
                    keep_tracks[tid] = Track(tid, survivor.name, survivor.kind, survivor.role)

    nested = None
    if all("fcpxml" in x.meta for x in (base, ours, theirs)):
        from .fcpxml import Nested

        nested = Nested(base, ours, theirs, choices)

    # items, per domain
    sb, so, st = _states(base), _states(ours), _states(theirs)
    merged: dict[str, dict[str, Any]] = {}
    names = {iid: s["edit"][2] for s_ in (sb, st, so) for iid, s in s_.items()}
    for iid in list(so) + [i for i in st if i not in so] + [i for i in sb if i not in so and i not in st]:
        b, o, t = sb.get(iid), so.get(iid), st.get(iid)
        if o is None or t is None:
            if b is None:  # added on one side
                merged[iid] = o or t
                continue
            if o is None and t is None:
                continue
            survivor = o or t
            if survivor == b:  # removed on one side, untouched on the other
                continue
            take_theirs = conflict(f"{iid}:exists", iid, names[iid], "exists", "present",
                                   "removed" if o is None else "edited", "removed" if t is None else "edited")
            if (take_theirs and t) or (not take_theirs and o):
                merged[iid] = survivor
            continue
        if b is None:  # same id added on both sides: treat base as ours
            b = o
        if nested:
            b, o, t = nested.item(iid, names[iid], b, o, t)
        out = {}
        for dom in o:
            val, hit = _pick3(b[dom], o[dom], t[dom])
            if hit and conflict(f"{iid}:{dom}", iid, names[iid], dom, b[dom], o[dom], t[dom]):
                val = t[dom]
            out[dom] = val
        merged[iid] = out

    # order, per final track
    items = {iid: _join(iid, d) for iid, d in merged.items()}
    for tid, track in keep_tracks.items():
        keep = {iid for iid, (t, _) in items.items() if t == tid}
        order = _merge_order(_ids(tb.get(tid)), _ids(to.get(tid)), _ids(tt.get(tid)), keep,
                             lambda x, b_, o_, t_: conflict(f"{x}:position", x, names[x], "position", b_, o_, t_))
        track.items = [items[iid][1] for iid in order]

    meta = _merge_dict(base.meta, ours.meta, theirs.meta)
    if nested:  # resources are merged one by one: compound clips and multicam angles merge inside
        meta["fcpxml"]["resources"] = nested.resources(conflict)
        conflicts += nested.conflicts
    out = Timeline(ours.name, ours.rate, list(keep_tracks.values()), _merge_markers(base, ours, theirs), meta)
    if "fcpxml" in out.meta:  # connected clips follow their (possibly rippled) parents
        from .fcpxml import normalize

        out = normalize(out)
    return out, conflicts


def _merge_dict(b: dict[str, Any], o: dict[str, Any], t: dict[str, Any]) -> dict[str, Any]:
    """Key-wise three way merge; nested dicts recurse, so resource tables union. Conflicts keep ours."""
    out = {}
    for k in list(o) + [k for k in t if k not in o]:
        bv, ov, tv = b.get(k), o.get(k), t.get(k)
        if all(isinstance(v, dict) or v is None for v in (bv, ov, tv)) and (ov is not None and tv is not None):
            out[k] = _merge_dict(bv or {}, ov, tv)
        else:
            val = _pick3(bv, ov, tv)[0]
            if val is not None:
                out[k] = val
    return out


def _edit_view(e: list[Any]) -> dict[str, Any]:
    return {"track": e[0], "name": e[2], "media": e[3], "in": e[5], "dur": e[6]}


def _ids(t: Track | None) -> list[str]:
    return [it.id for it in t.items] if t else []


def _track_sig(t: Track) -> list[Any]:
    return [_split(t.id, it) | {"id": it.id} for it in t.items]


def _merge_order(base: list[str], ours: list[str], theirs: list[str], keep: set[str],
                 on_conflict: Any) -> list[str]:
    def moved(side: list[str], x: str) -> bool:
        common = set(base) & set(side)
        return x in common and pred(side, x, common) != pred(base, x, common)

    result = [x for x in ours if x in keep]
    placed = set(result)
    for x in theirs:
        if x not in keep:
            continue
        reposition = x not in placed
        if not reposition and moved(theirs, x):
            if not moved(ours, x):
                reposition = True
            else:
                common = set(base) & set(ours) & set(theirs)
                if pred(ours, x, common) != pred(theirs, x, common):
                    reposition = on_conflict(x, pred(base, x, common), pred(ours, x, common),
                                             pred(theirs, x, common))
        if reposition:
            if x in placed:
                result.remove(x)
            anchor = pred(theirs, x, set(result))
            result.insert(result.index(anchor) + 1 if anchor else 0, x)
            placed.add(x)
    return result


def _merge_markers(base: Timeline, ours: Timeline, theirs: Timeline) -> list[dict[str, Any]]:
    key = lambda m: (m["name"], m["frame"])
    kb = {key(m) for m in base.markers}
    ko, kt = {key(m) for m in ours.markers}, {key(m) for m in theirs.markers}
    keep = (ko & kt) | (ko - kb) | (kt - kb)
    seen = {key(m): m for m in ours.markers + theirs.markers}
    return [seen[k] for k in sorted(keep, key=lambda k: (k[1], k[0]))]
