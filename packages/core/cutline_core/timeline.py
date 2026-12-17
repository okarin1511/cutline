"""Timeline model: a flat, diffable view of an OTIO timeline, plus ingest/export and clip identity."""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

import opentimelineio as otio

# cutline.* metadata keys that are their own merge/diff domain
ROLE_KEYS = ("color", "audio_gain_db", "effects", "speed")
ROLES = ("dialog", "music", "sfx", "color", "graphics", "titles")


@dataclass
class Item:
    id: str
    kind: str  # "clip" | "gap"
    name: str = ""
    media: str = ""  # media hash
    url: str = ""  # original path hint
    start: int = 0  # source in, frames
    dur: int = 0  # frames
    meta: dict[str, Any] = field(default_factory=dict)  # cutline.* except id/media_hash
    markers: list[dict[str, Any]] = field(default_factory=list)  # {"name", "frame"}


@dataclass
class Track:
    id: str
    name: str
    kind: str  # "Video" | "Audio"
    role: str
    items: list[Item] = field(default_factory=list)


@dataclass
class Timeline:
    name: str
    rate: float
    tracks: list[Track] = field(default_factory=list)
    markers: list[dict[str, Any]] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)  # format specific (e.g. FCPXML resources)

    def clips(self) -> dict[str, tuple[Track, int, Item, int]]:
        """id -> (track, index, item, record_start)."""
        out = {}
        for t in self.tracks:
            pos = 0
            for i, it in enumerate(t.items):
                out[it.id] = (t, i, it, pos)
                pos += it.dur
        return out


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def _plain(x: Any) -> Any:
    """AnyDictionary/AnyVector -> dict/list."""
    if isinstance(x, (str, bytes, int, float, bool)) or x is None:
        return x
    if hasattr(x, "items"):
        return {k: _plain(v) for k, v in x.items()}
    return [_plain(v) for v in x]


def _frames(rt: otio.opentime.RationalTime, rate: float) -> int:
    return round(rt.rescaled_to(rate).value)


def _guess_role(name: str, kind: str) -> str:
    low = name.lower()
    for r in ROLES:
        if r in low:
            return r
    return "picture" if kind == "Video" else "audio"


def _media_hash(clip: otio.schema.Clip, meta: dict[str, Any]) -> tuple[str, str]:
    ref = clip.media_reference
    url = getattr(ref, "target_url", "") or ""
    if meta.get("media_hash"):
        return meta["media_hash"], url
    # shortcut: hashes the path, not the bytes; snapshot rewrites this to a content hash when the file is local
    return hashlib.sha256(url.encode()).hexdigest() if url else "", url


def _markers(obj: Any, rate: float) -> list[dict[str, Any]]:
    return sorted(
        ({"name": m.name, "frame": _frames(m.marked_range.start_time, rate)} for m in obj.markers),
        key=lambda m: (m["frame"], m["name"]),
    )


def _rate(tl: otio.schema.Timeline) -> float:
    if tl.global_start_time is not None:
        return tl.global_start_time.rate
    for c in tl.find_clips():
        return c.trimmed_range().duration.rate
    return 24.0


def from_otio(tl: otio.schema.Timeline, prev: Timeline | None = None, assign: bool = True) -> Timeline:
    """Flatten an OTIO timeline. Items without cutline ids are matched to `prev` or get new ids."""
    rate = _rate(tl)
    out = Timeline(name=tl.name or "", rate=rate, markers=_markers(tl.tracks, rate),
                   meta=_plain(tl.metadata.get("cutline", {})))
    for track in tl.tracks:
        tmeta = _plain(track.metadata.get("cutline", {}))
        kind = str(track.kind)
        t = Track(
            id=tmeta.get("id", ""),
            name=track.name or "",
            kind=kind,
            role=tmeta.get("role") or _guess_role(track.name or "", kind),
        )
        for it in track:
            if isinstance(it, otio.schema.Transition):
                continue  # shortcut: transitions are dropped, add them as their own item kind when needed
            meta = _plain(it.metadata.get("cutline", {}))
            rng = it.trimmed_range()
            item = Item(
                id=meta.pop("id", ""),
                kind="clip" if isinstance(it, otio.schema.Clip) else "gap",
                name=it.name or "",
                start=_frames(rng.start_time, rate),
                dur=_frames(rng.duration, rate),
                markers=_markers(it, rate),
            )
            if item.kind == "clip":
                item.media, item.url = _media_hash(it, meta)
            meta.pop("media_hash", None)
            item.meta = meta
            t.items.append(item)
        out.tracks.append(t)
    if assign:
        assign_ids(out, prev)
    return out


def assign_ids(tl: Timeline, prev: Timeline | None) -> None:
    """Give every track and item a stable id.

    Tracks match prev by (name, kind). Clips match prev clips with the same media hash: exact source
    start first, then the largest source-range overlap. Gaps match the prev gap at the same place in the run of gaps after
    the same clip on the same track. Anything unmatched gets a new id.
    """
    prev_tracks = {(t.name, t.kind): t for t in prev.tracks} if prev else {}
    used: set[str] = {t.id for t in tl.tracks if t.id}
    used |= {it.id for t in tl.tracks for it in t.items if it.id}
    prev_clips = [it for t2 in (prev.tracks if prev else []) for it in t2.items if it.kind == "clip"]
    for t in tl.tracks:
        pt = prev_tracks.get((t.name, t.kind))
        if not t.id:
            t.id = pt.id if pt and pt.id not in used else new_id()
            used.add(t.id)
        prev_gaps = {}
        if pt:
            before, n = None, 0
            for it in pt.items:
                if it.kind == "gap":
                    prev_gaps[(before, n)] = it.id
                    n += 1
                else:
                    before, n = it.id, 0
        before, n = None, 0
        for it in t.items:
            if not it.id:
                if it.kind == "clip":
                    it.id = _match_clip(it, prev_clips, used) or new_id()
                else:
                    cand = prev_gaps.get((before, n))
                    it.id = cand if cand and cand not in used else new_id()
                used.add(it.id)
            if it.kind == "clip":
                before, n = it.id, 0
            else:
                n += 1


    for t in tl.tracks:
        for it in t.items:
            a = it.meta.get("anchor")
            if a and isinstance(a.get("parent"), Item):
                a["parent"] = a["parent"].id


def _match_clip(it: Item, prev_clips: list[Item], used: set[str]) -> str | None:
    cands = [p for p in prev_clips if p.media == it.media and p.id not in used and it.media]
    for p in cands:
        if p.start == it.start:
            return p.id
    best, best_overlap = None, 0
    for p in cands:
        overlap = min(p.start + p.dur, it.start + it.dur) - max(p.start, it.start)
        if overlap > best_overlap:
            best, best_overlap = p.id, overlap
    return best


def to_otio(tl: Timeline) -> otio.schema.Timeline:
    rate = tl.rate

    def rng(start: int, dur: int) -> otio.opentime.TimeRange:
        return otio.opentime.TimeRange(otio.opentime.RationalTime(start, rate), otio.opentime.RationalTime(dur, rate))

    def add_markers(obj: Any, markers: list[dict[str, Any]]) -> None:
        for m in markers:
            obj.markers.append(otio.schema.Marker(name=m["name"], marked_range=rng(m["frame"], 0)))

    out = otio.schema.Timeline(name=tl.name, global_start_time=otio.opentime.RationalTime(0, rate))
    add_markers(out.tracks, tl.markers)
    if tl.meta:
        out.metadata["cutline"] = tl.meta
    for t in tl.tracks:
        track = otio.schema.Track(name=t.name, kind=t.kind)
        track.metadata["cutline"] = {"id": t.id, "role": t.role}
        for it in t.items:
            meta = {"id": it.id, **it.meta}
            if it.kind == "clip":
                meta["media_hash"] = it.media
                obj = otio.schema.Clip(
                    name=it.name,
                    # shortcut: real media length is unknown, so available range ends at the clip's out point
                    media_reference=otio.schema.ExternalReference(target_url=it.url,
                                                                  available_range=rng(0, it.start + it.dur)),
                    source_range=rng(it.start, it.dur),
                )
            else:
                obj = otio.schema.Gap(name=it.name, source_range=rng(it.start, it.dur))
            obj.metadata["cutline"] = meta
            add_markers(obj, it.markers)
            track.append(obj)
        out.tracks.append(track)
    return out


def dumps(tl: Timeline) -> bytes:
    """Normalized OTIO JSON: same view, same bytes."""
    raw = json.loads(otio.adapters.write_to_string(to_otio(tl), "otio_json"))
    return json.dumps(raw, sort_keys=True, separators=(",", ":")).encode()


def loads(data: bytes) -> Timeline:
    return from_otio(otio.adapters.read_from_string(data.decode(), "otio_json"))


def read_file(path: str, prev: Timeline | None = None, assign: bool = True) -> Timeline:
    """Ingest any format OTIO has an adapter for: .otio, .fcpxml, .xml (Premiere/FCP7), .edl."""
    return from_otio(otio.adapters.read_from_file(path), prev, assign)


def write_file(tl: Timeline, path: str, adapter: str | None = None) -> None:
    otio.adapters.write_to_file(to_otio(tl), path, adapter_name=adapter)
