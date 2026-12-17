"""Local repository: content addressed objects, branches, commits, snapshot, merge state, approvals.

Layout under <root>/.cutline:
  objects/ab/cdef...   sha256 addressed bytes
  refs/<branch>        head commit oid
  HEAD                 current branch name
  config.json          {"remote": url}
  MERGE.json           in-progress merge {base, ours, theirs, branch, choices}
  approvals.json       [{commit, reviewer, status, note, at}]
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import time
from collections import deque
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from . import fcpxml
from . import timeline as tlmod
from .convert import SUFFIXES as TIMELINE_SUFFIXES
from .diff import diff
from .merge import Conflict, merge
from .timeline import Timeline


def canon(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class RepoError(Exception):
    pass


class Repo:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.dir = self.root / ".cutline"

    # objects
    def put(self, data: bytes) -> str:
        oid = hashlib.sha256(data).hexdigest()
        p = self.dir / "objects" / oid[:2] / oid[2:]
        if not p.exists():
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(p)
        return oid

    def get(self, oid: str) -> bytes:
        p = self.dir / "objects" / oid[:2] / oid[2:]
        if not p.exists():
            raise RepoError(f"missing object {oid}")
        return p.read_bytes()

    def has(self, oid: str) -> bool:
        return (self.dir / "objects" / oid[:2] / oid[2:]).exists()

    def all_objects(self) -> list[str]:
        return [p.parent.name + p.name for p in (self.dir / "objects").glob("*/*") if p.suffix != ".tmp"]

    def put_json(self, obj: Any) -> str:
        return self.put(canon(obj))

    def get_json(self, oid: str) -> Any:
        return json.loads(self.get(oid))

    # state files
    def _read(self, name: str, default: Any) -> Any:
        p = self.dir / name
        return json.loads(p.read_text()) if p.exists() else default

    def _write(self, name: str, obj: Any) -> None:
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(obj, indent=2))

    @classmethod
    def init(cls, root: str | Path, name: str = "", remote: str | None = None) -> Repo:
        r = cls(root)
        if r.dir.exists():
            raise RepoError(f"already a cutline repo: {r.root}")
        (r.dir / "objects").mkdir(parents=True)
        (r.dir / "refs").mkdir()
        (r.dir / "HEAD").write_text("main")
        r._write("config.json", {"name": name or r.root.resolve().name, "remote": remote})
        return r

    @classmethod
    def find(cls, start: str | Path = ".") -> Repo:
        p = Path(start).resolve()
        for d in [p, *p.parents]:
            if (d / ".cutline").is_dir():
                return cls(d)
        raise RepoError("not a cutline repo (run cutline init)")

    @property
    def config(self) -> dict[str, Any]:
        return self._read("config.json", {})

    def set_config(self, **kw: Any) -> None:
        self._write("config.json", {**self.config, **kw})

    # refs
    @property
    def branch(self) -> str:
        return (self.dir / "HEAD").read_text().strip()

    def branches(self) -> dict[str, str]:
        return {p.name: p.read_text().strip() for p in sorted((self.dir / "refs").iterdir())}

    def set_branch(self, name: str, oid: str) -> None:
        (self.dir / "refs" / name).write_text(oid)

    def head(self, branch: str | None = None) -> str | None:
        p = self.dir / "refs" / (branch or self.branch)
        return p.read_text().strip() if p.exists() else None

    def create_branch(self, name: str, rev: str | None = None) -> str:
        if (self.dir / "refs" / name).exists():
            raise RepoError(f"branch exists: {name}")
        oid = self.resolve(rev or "HEAD")
        self.set_branch(name, oid)
        return oid

    def switch(self, name: str) -> None:
        if not (self.dir / "refs" / name).exists():
            raise RepoError(f"no such branch: {name}")
        (self.dir / "HEAD").write_text(name)

    def resolve(self, rev: str) -> str:
        """HEAD, branch, full or short oid, with optional ~N (first parent)."""
        base, _, back = rev.partition("~")
        if base == "HEAD":
            oid = self.head()
        elif (self.dir / "refs" / base).exists():
            oid = self.head(base)
        else:
            hits = [o for o in self.all_objects() if o.startswith(base)] if len(base) >= 4 else []
            if len(hits) > 1:
                raise RepoError(f"ambiguous rev: {rev}")
            oid = hits[0] if hits else None
        if not oid:
            raise RepoError(f"unknown rev: {rev}")
        for _ in range(int(back or 0)):
            parents = self.commit(oid)["parents"]
            if not parents:
                raise RepoError(f"{rev} goes past the first commit")
            oid = parents[0]
        return oid

    # commits
    def commit(self, oid: str) -> dict[str, Any]:
        c = self.get_json(oid)
        if c.get("type") != "commit":
            raise RepoError(f"{oid} is not a commit")
        return {**c, "id": oid}

    def timeline(self, rev: str) -> Timeline:
        return tlmod.loads(self.get(self.commit(self.resolve(rev))["timeline"]))

    def make_commit(self, tl: Timeline, message: str, parents: list[str], manifest: str,
                    project: str | None = None, author: str | None = None) -> str:
        c = {
            "type": "commit",
            "parents": parents,
            "author": author or os.environ.get("CUTLINE_USER") or getpass.getuser(),
            "message": message,
            "created_at": time.time(),
            "branch": self.branch,
            "timeline": self.put(tlmod.dumps(tl)),
            "project": project,
            "manifest": manifest,
        }
        oid = self.put_json(c)
        self.set_branch(self.branch, oid)
        return oid

    def manifest_for(self, tl: Timeline, base_dir: Path | None = None, proxy: str | None = None) -> str:
        """Media refs by hash. Hashes local files by content and rewrites clip media to that hash."""
        refs: dict[str, dict[str, Any]] = {}
        for t in tl.tracks:
            for it in t.items:
                if it.kind != "clip" or not it.url:
                    continue
                local = Path(unquote(it.url.removeprefix("file://")))
                if not local.is_absolute() and base_dir:
                    local = base_dir / local
                if local.is_file():
                    it.media = file_hash(local)
                refs.setdefault(it.media, {"hash": it.media, "original_path_hint": it.url,
                                           "fps": tl.rate, "proxy": None})
        m: dict[str, Any] = {"type": "manifest", "media": sorted(refs.values(), key=lambda r: r["hash"])}
        if proxy:
            m["proxy"] = proxy  # whole-timeline proxy render
        return self.put_json(m)

    def snapshot(self, path: str | Path, message: str, project: str | Path | None = None,
                 author: str | None = None, proxy: str | Path | None = None) -> str | None:
        """Commit a timeline export (and optionally the opaque project file). None if nothing changed."""
        path = Path(path)
        if path.suffix.lower() not in TIMELINE_SUFFIXES:
            raise RepoError(f"not a timeline export: {path.name} (use --project for project files)")
        head = self.head()
        prev = self.timeline("HEAD") if head else None
        if path.suffix.lower() in (".fcpxml", ".fcpxmld"):
            tl = fcpxml.read_file(path, assign=False)
        else:
            tl = tlmod.read_file(str(path), assign=False)
        manifest = self.manifest_for(tl, path.parent, self.put(Path(proxy).read_bytes()) if proxy else None)  # content hashes first, so id matching sees them
        tlmod.assign_ids(tl, prev)
        proj = self.put(Path(project).read_bytes()) if project else (self.commit(head)["project"] if head else None)
        if head:
            c = self.commit(head)
            if c["timeline"] == self.put(tlmod.dumps(tl)) and c["project"] == proj:
                return None
        return self.make_commit(tl, message, [head] if head else [], manifest, proj, author)

    def log(self, rev: str = "HEAD", limit: int = 200) -> list[dict[str, Any]]:
        """All ancestors, newest first."""
        seen, out, q = set(), [], deque([self.resolve(rev)])
        while q and len(out) < limit:
            oid = q.popleft()
            if oid in seen:
                continue
            seen.add(oid)
            c = self.commit(oid)
            out.append(c)
            q.extend(c["parents"])
        return sorted(out, key=lambda c: c["created_at"], reverse=True)

    def ancestors(self, oid: str) -> set[str]:
        seen, q = set(), [oid]
        while q:
            o = q.pop()
            if o not in seen:
                seen.add(o)
                q.extend(self.commit(o)["parents"])
        return seen

    def merge_base(self, a: str, b: str) -> str | None:
        anc = self.ancestors(a)
        q, seen = deque([b]), set()
        while q:
            o = q.popleft()
            if o in anc:
                return o
            if o not in seen:
                seen.add(o)
                q.extend(self.commit(o)["parents"])
        return None

    # merge
    def merge(self, branch: str, author: str | None = None) -> tuple[str | None, list[Conflict]]:
        """Merge branch into the current one. Returns (commit oid or None if conflicts remain, conflicts)."""
        if (self.dir / "MERGE.json").exists():
            raise RepoError("merge in progress: resolve conflicts or run cutline merge --abort")
        ours, theirs = self.resolve("HEAD"), self.resolve(branch)
        base = self.merge_base(ours, theirs)
        if base == theirs:
            return ours, []
        if base == ours:  # fast forward
            self.set_branch(self.branch, theirs)
            return theirs, []
        state = {"base": base, "ours": ours, "theirs": theirs, "branch": branch, "choices": {}, "author": author}
        return self._finish_merge(state)

    def merge_state(self) -> dict[str, Any] | None:
        return self._read("MERGE.json", None)

    def merge_preview(self, state: dict[str, Any]) -> tuple[Timeline, list[Conflict]]:
        empty = Timeline("", 24.0)
        base = tlmod.loads(self.get(self.commit(state["base"])["timeline"])) if state["base"] else empty
        get = lambda o: tlmod.loads(self.get(self.commit(o)["timeline"]))
        return merge(base, get(state["ours"]), get(state["theirs"]), state["choices"])

    def resolve_conflict(self, conflict_id: str, take: str) -> tuple[str | None, list[Conflict]]:
        state = self.merge_state()
        if not state:
            raise RepoError("no merge in progress")
        if take not in ("ours", "theirs"):
            raise RepoError("take must be ours or theirs")
        _, conflicts = self.merge_preview(state)
        if conflict_id not in {c["id"] for c in conflicts}:
            raise RepoError(f"no such conflict: {conflict_id}")
        state["choices"][conflict_id] = take
        return self._finish_merge(state)

    def abort_merge(self) -> None:
        (self.dir / "MERGE.json").unlink(missing_ok=True)

    def _finish_merge(self, state: dict[str, Any]) -> tuple[str | None, list[Conflict]]:
        tl, conflicts = self.merge_preview(state)
        if any(c["resolved"] is None for c in conflicts):
            self._write("MERGE.json", state)
            return None, conflicts
        manifest = self._merge_manifest(state["ours"], state["theirs"])
        proj = self.commit(state["ours"])["project"]
        oid = self.make_commit(tl, f"Merge {state['branch']} into {self.branch}",
                               [state["ours"], state["theirs"]], manifest, proj, state.get("author"))
        self.abort_merge()
        return oid, conflicts

    def _merge_manifest(self, a: str, b: str) -> str:
        refs = {}
        for oid in (b, a):
            for r in self.get_json(self.commit(oid)["manifest"])["media"]:
                refs[r["hash"]] = r
        return self.put_json({"type": "manifest", "media": sorted(refs.values(), key=lambda r: r["hash"])})

    # approvals
    def approvals(self) -> list[dict[str, Any]]:
        return self._read("approvals.json", [])

    def approve(self, rev: str, note: str = "", reviewer: str | None = None, status: str = "approved") -> str:
        oid = self.resolve(rev)
        self._write("approvals.json", self.approvals() + [{
            "commit": oid, "reviewer": reviewer or os.environ.get("CUTLINE_USER") or getpass.getuser(),
            "status": status, "note": note, "at": time.time()}])
        return oid

    def last_approved(self, rev: str = "HEAD") -> dict[str, Any] | None:
        approved = {a["commit"]: a for a in self.approvals() if a["status"] == "approved"}
        oid: str | None = self.resolve(rev)
        while oid:  # first-parent history of this branch
            if oid in approved:
                return approved[oid]
            parents = self.commit(oid)["parents"]
            oid = parents[0] if parents else None
        return None

    def since_approval(self, rev: str = "HEAD") -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        a = self.last_approved(rev)
        if not a:
            return None, []
        return a, diff(self.timeline(a["commit"]), self.timeline(rev))
