"""Timeline files in and out: native FCPXML when we have it, OTIO adapters for everything else."""

from __future__ import annotations

import dataclasses
import tempfile
from pathlib import Path

from . import fcpxml
from . import timeline as tlm
from .timeline import Timeline

FORMATS = {"fcpxml": ("fcpx_xml", ".fcpxml"), "premiere": ("fcp_xml", ".xml"), "edl": ("cmx_3600", ".edl"),
           "otio": ("otio_json", ".otio")}
SUFFIXES = (".otio", ".xml", ".fcpxml", ".fcpxmld", ".edl")


def load_bytes(filename: str, data: bytes) -> Timeline:
    """Parse an uploaded timeline export. Clip ids are not assigned yet (callers match them to the previous version)."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SUFFIXES:
        raise ValueError(f"not a timeline export: {filename}. Export FCPXML from Final Cut, XML from Premiere, "
                         "or EDL/OTIO.")
    if suffix in (".fcpxml", ".fcpxmld"):
        return fcpxml.parse(data.decode("utf-8"))
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / f"upload{suffix}"
        path.write_bytes(data)
        return tlm.read_file(str(path), assign=False)


def dump_bytes(tl: Timeline, fmt: str) -> tuple[bytes, str, list[str]]:
    """(file contents, suffix, notes for the user) for importing into an NLE as a new project or sequence."""
    if fmt not in FORMATS:
        raise ValueError(f"format must be one of {', '.join(FORMATS)}")
    adapter, suffix = FORMATS[fmt]
    notes: list[str] = []
    if fmt == "fcpxml" and "fcpxml" in tl.meta:
        return fcpxml.dumps(tl).encode("utf-8"), suffix, notes  # native writer keeps titles, effects and roles
    if fmt == "edl":  # CMX 3600 holds one video and two audio tracks
        keep = [t for t in tl.tracks if t.kind == "Video"][:1] + [t for t in tl.tracks if t.kind == "Audio"][:2]
        dropped = [t.name for t in tl.tracks if t not in keep]
        tl = dataclasses.replace(tl, tracks=keep)
        if dropped:
            notes.append(f"EDL holds one video and two audio tracks; dropped {', '.join(dropped)}")
    with tempfile.TemporaryDirectory() as d:
        path = Path(d) / f"export{suffix}"
        tlm.write_file(tl, str(path), adapter)
        return path.read_bytes(), suffix, notes
