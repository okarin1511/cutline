"""Cutline server. Runs as the shared remote (Postgres + bucket) or as the desktop sidecar (SQLite + folder).

Env: CUTLINE_DB (sqlalchemy url), CUTLINE_DATA (folder), CUTLINE_TOKENS ("name=token,..."; unset = dev mode,
user from X-Cutline-User), CUTLINE_S3_* (see storage.env_config), CUTLINE_PUBLIC_URL (base for review links),
CUTLINE_WEB (built web UI folder served for review links).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, create_engine, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from cutline_core import convert
from cutline_core import timeline as tlm
from cutline_core.diff import diff, summary
from cutline_core.merge import merge
from cutline_core.repo import Repo, canon

from . import storage as st

DATA = Path(os.environ.get("CUTLINE_DATA", "server-data")).resolve()
DATA.mkdir(parents=True, exist_ok=True)
engine = create_engine(os.environ.get("CUTLINE_DB", f"sqlite:///{DATA / 'cutline.db'}"))
SessionLocal = sessionmaker(engine, expire_on_commit=False)
TOKENS = {tok: name for name, _, tok in (p.partition("=") for p in os.environ.get("CUTLINE_TOKENS", "").split(",") if p)}
MAX_PAGE = 1000
OID = re.compile(r"^[0-9a-f]{64}$")
WEB = Path(os.environ.get("CUTLINE_WEB", Path(__file__).resolve().parents[2] / "desktop" / "dist"))


class Base(DeclarativeBase):
    pass


class RepoRow(Base):
    __tablename__ = "repo"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)


class ObjectRow(Base):
    __tablename__ = "object"
    oid: Mapped[str] = mapped_column(String(64), primary_key=True)


class BranchRow(Base):
    __tablename__ = "branch"
    repo_id: Mapped[int] = mapped_column(ForeignKey("repo.id"), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), primary_key=True)
    head: Mapped[str] = mapped_column(String(64))


class CommitRow(Base):
    __tablename__ = "commit_index"
    repo_id: Mapped[int] = mapped_column(ForeignKey("repo.id"), primary_key=True)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    parents: Mapped[list[str]] = mapped_column(JSON)
    author: Mapped[str] = mapped_column(String(200))
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(Float, index=True)
    branch: Mapped[str] = mapped_column(String(200))
    timeline: Mapped[str] = mapped_column(String(64))
    manifest: Mapped[str] = mapped_column(String(64))
    project: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CommentRow(Base):
    __tablename__ = "comment"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repo.id"), index=True)
    commit_id: Mapped[str] = mapped_column(String(64))
    clip_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    offset: Mapped[float] = mapped_column(Float, default=0)  # seconds into the clip, or into the timeline if no clip
    author: Mapped[str] = mapped_column(String(200))
    text: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[float] = mapped_column(Float)


class ApprovalRow(Base):
    __tablename__ = "approval"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repo.id"), index=True)
    commit_id: Mapped[str] = mapped_column(String(64))
    reviewer: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20))
    note: Mapped[str] = mapped_column(Text, default="")
    at: Mapped[float] = mapped_column(Float)


class LockRow(Base):
    __tablename__ = "lock"
    repo_id: Mapped[int] = mapped_column(ForeignKey("repo.id"), primary_key=True)
    path: Mapped[str] = mapped_column(String(500), primary_key=True)
    user: Mapped[str] = mapped_column(String(200))
    acquired_at: Mapped[float] = mapped_column(Float)


class ShareRow(Base):
    """A review link for one exact version. The token is the only credential the reviewer needs."""
    __tablename__ = "share"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    repo_id: Mapped[int] = mapped_column(ForeignKey("repo.id"), index=True)
    commit_id: Mapped[str] = mapped_column(String(64))
    reviewer: Mapped[str] = mapped_column(String(200))
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[float] = mapped_column(Float)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class RenderRow(Base):
    """A review render uploaded for a commit after the fact (manifests are immutable)."""
    __tablename__ = "render"
    repo_id: Mapped[int] = mapped_column(ForeignKey("repo.id"), primary_key=True)
    commit_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    oid: Mapped[str] = mapped_column(String(64))


class SettingRow(Base):
    __tablename__ = "setting"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[dict[str, Any]] = mapped_column(JSON)


Base.metadata.create_all(engine)


def db() -> Any:
    with SessionLocal() as s:
        yield s


def user(authorization: str | None = Header(None), x_cutline_user: str | None = Header(None)) -> str:
    if not TOKENS:
        return x_cutline_user or "dev"
    name = TOKENS.get((authorization or "").removeprefix("Bearer ").strip())
    if not name:
        raise HTTPException(401, "missing or bad token")
    return name


def _storage_cfg() -> dict[str, Any] | None:
    with SessionLocal() as s:
        row = s.get(SettingRow, "storage")
        return row.value if row and row.value.get("bucket") else st.env_config()


_storage: list[st.Storage] = [st.from_config(_storage_cfg(), DATA)]


def storage() -> st.Storage:
    return _storage[0]


app = FastAPI(title="Cutline", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["Content-Disposition", "X-Cutline-Notes"])


def repo_row(s: Session, name: str, create: bool = False) -> RepoRow:
    r = s.scalar(select(RepoRow).where(RepoRow.name == name))
    if r is None:
        if not create:
            raise HTTPException(404, f"no repo {name}")
        r = RepoRow(name=name)
        s.add(r)
        s.flush()
    return r


def commit_dict(c: CommitRow) -> dict[str, Any]:
    return {k: getattr(c, k) for k in ("id", "parents", "author", "message", "created_at", "branch", "timeline",
                                       "manifest", "project")}


def graph(s: Session, repo_id: int) -> dict[str, list[str]]:
    # shortcut: loads every commit id and parent list; fine to ~100k commits, then store generation numbers
    return dict(s.execute(select(CommitRow.id, CommitRow.parents).where(CommitRow.repo_id == repo_id)).all())


def ancestors(g: dict[str, list[str]], oid: str) -> set[str]:
    seen, q = set(), [oid]
    while q:
        o = q.pop()
        if o not in seen and o in g:
            seen.add(o)
            q.extend(g[o])
    return seen


def merge_base(g: dict[str, list[str]], a: str, b: str) -> str | None:
    anc, q, seen = ancestors(g, a), [b], set()
    while q:
        o = q.pop(0)
        if o in anc:
            return o
        if o not in seen:
            seen.add(o)
            q.extend(g.get(o, []))
    return None


@lru_cache(maxsize=256)
def load_timeline(oid: str) -> tlm.Timeline:
    return tlm.loads(storage().get(oid))


def commit_timeline(s: Session, repo_id: int, cid: str) -> tlm.Timeline:
    c = s.get(CommitRow, (repo_id, cid))
    if not c:
        raise HTTPException(404, f"no commit {cid}")
    return load_timeline(c.timeline)


def view(tl: tlm.Timeline) -> dict[str, Any]:
    tracks = []
    for t in tl.tracks:
        pos, items = 0, []
        for it in t.items:
            items.append({"id": it.id, "kind": it.kind, "name": it.name, "media": it.media, "url": it.url,
                          "start": it.start, "dur": it.dur, "at": pos, "meta": it.meta, "markers": it.markers})
            pos += it.dur
        tracks.append({"id": t.id, "name": t.name, "kind": t.kind, "role": t.role, "items": items, "dur": pos})
    return {"name": tl.name, "rate": tl.rate, "markers": tl.markers, "tracks": tracks,
            "dur": max((t["dur"] for t in tracks), default=0)}


def resolve_rev(s: Session, repo_id: int, rev: str) -> str:
    b = s.get(BranchRow, (repo_id, rev))
    if b:
        return b.head
    hits = s.scalars(select(CommitRow.id).where(CommitRow.repo_id == repo_id, CommitRow.id.startswith(rev))
                     .limit(2)).all() if len(rev) >= 4 else []
    if len(hits) != 1:
        raise HTTPException(404, f"unknown rev {rev}")
    return hits[0]


# ---------- repos, objects, push / pull ----------

@app.get("/health")
def health() -> dict[str, Any]:
    return {"ok": True}


@app.get("/me")
def me(u: str = Depends(user)) -> dict[str, str]:
    return {"user": u}


@app.get("/repos")
def list_repos(s: Session = Depends(db), u: str = Depends(user)) -> list[dict[str, Any]]:
    rows = s.scalars(select(RepoRow).order_by(RepoRow.name).limit(MAX_PAGE)).all()
    return [{"name": r.name} for r in rows]


@app.put("/repos/{name}")
def create_repo(name: str, s: Session = Depends(db), u: str = Depends(user)) -> dict[str, str]:
    repo_row(s, name, create=True)
    s.commit()
    return {"name": name}


def _oids(body: dict[str, Any]) -> list[str]:
    oids = body.get("oids", [])
    if len(oids) > MAX_PAGE or not all(isinstance(o, str) and len(o) == 64 for o in oids):
        raise HTTPException(400, f"oids: up to {MAX_PAGE} sha256 hex strings")
    return oids


@app.post("/repos/{name}/objects/missing")
def missing(name: str, body: dict[str, Any] = Body(...), s: Session = Depends(db), u: str = Depends(user)) -> dict:
    oids = _oids(body)
    have = set(s.scalars(select(ObjectRow.oid).where(ObjectRow.oid.in_(oids))).all())
    return {"missing": [o for o in oids if o not in have]}


@app.post("/repos/{name}/objects/upload-urls")
def upload_urls(name: str, request: Request, body: dict[str, Any] = Body(...), u: str = Depends(user)) -> dict:
    base = str(request.base_url)
    return {"urls": {o: storage().upload_url(o, base) for o in _oids(body)}}


@app.post("/repos/{name}/objects/download-urls")
def download_urls(name: str, request: Request, body: dict[str, Any] = Body(...), u: str = Depends(user)) -> dict:
    base = str(request.base_url)
    return {"urls": {o: storage().download_url(o, base) for o in _oids(body)}}


@app.put("/objects/{oid}")
async def put_object(oid: str, request: Request, u: str = Depends(user)) -> dict[str, str]:
    """Upload target for local storage (S3 storage uses presigned URLs instead)."""
    if not isinstance(storage(), st.LocalStorage):
        raise HTTPException(400, "server uses a bucket; use the presigned URL")
    try:
        storage().put(oid, await request.body())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return {"oid": oid}


@app.get("/objects/{oid}")
def get_object(oid: str) -> Response:
    # no auth: oids are unguessable content hashes, and <video> tags cannot send headers
    if not isinstance(storage(), st.LocalStorage):
        raise HTTPException(400, "server uses a bucket; use the presigned URL")
    if not OID.match(oid):  # oids come from the URL; anything else could walk out of the object folder
        raise HTTPException(404, "no such object")
    path = storage()._path(oid)
    if not path.is_file():
        raise HTTPException(404, "no such object")
    with path.open("rb") as f:
        head = f.read(12)
    # Safari only plays video with a video type and byte ranges (FileResponse serves ranges).
    kind = {b"ftypqt": "video/quicktime"}.get(head[4:10], "video/mp4") if head[4:8] == b"ftyp" else "application/octet-stream"
    return FileResponse(path, media_type=kind)


def register(s: Session, r: RepoRow, objects: list[str], commits: dict[str, dict[str, Any]],
             branches: dict[str, dict[str, Any]], approvals: list[dict[str, Any]], force: bool = False) -> dict:
    """Record pushed objects, commits, branch moves and approvals in one transaction."""
    have = set(s.scalars(select(ObjectRow.oid).where(ObjectRow.oid.in_(objects))).all())
    s.add_all(ObjectRow(oid=o) for o in set(objects) - have)
    known = set(s.scalars(select(CommitRow.id).where(CommitRow.repo_id == r.id, CommitRow.id.in_(list(commits))))
                .all())
    for oid, c in commits.items():
        if hashlib.sha256(canon(c)).hexdigest() != oid or c.get("type") != "commit":
            raise HTTPException(400, f"commit body does not match {oid}")
        if oid not in known:
            s.add(CommitRow(repo_id=r.id, id=oid, **{k: c.get(k) for k in (
                "parents", "author", "message", "created_at", "branch", "timeline", "manifest", "project")}))
    s.flush()
    g = graph(s, r.id)
    rejected = []
    for name, ref in branches.items():
        new = ref["new"]
        if new not in g:
            raise HTTPException(400, f"branch {name} points at unknown commit {new}")
        row = s.get(BranchRow, (r.id, name))
        if row and row.head != new and row.head not in ancestors(g, new) and not force:
            rejected.append(name)  # not a fast forward: pull and merge first
            continue
        if row:
            row.head = new
        else:
            s.add(BranchRow(repo_id=r.id, name=name, head=new))
    seen = {(a.commit_id, a.reviewer, a.at) for a in s.scalars(select(ApprovalRow).where(ApprovalRow.repo_id == r.id))}
    for a in approvals:
        if (a["commit"], a["reviewer"], a["at"]) not in seen:
            s.add(ApprovalRow(repo_id=r.id, commit_id=a["commit"], reviewer=a["reviewer"], status=a["status"],
                              note=a.get("note", ""), at=a["at"]))
    s.commit()
    return {"updated": [b for b in branches if b not in rejected], "rejected": rejected}


@app.post("/repos/{name}/push")
def push(name: str, body: dict[str, Any] = Body(...), s: Session = Depends(db), u: str = Depends(user)) -> dict:
    r = repo_row(s, name, create=True)
    return register(s, r, body.get("objects", []), body.get("commits", {}), body.get("branches", {}),
                    body.get("approvals", []), body.get("force", False))


@app.get("/repos/{name}/refs")
def refs(name: str, s: Session = Depends(db), u: str = Depends(user)) -> dict[str, Any]:
    r = repo_row(s, name)
    branches = {b.name: b.head for b in s.scalars(select(BranchRow).where(BranchRow.repo_id == r.id))}
    approvals = [{"commit": a.commit_id, "reviewer": a.reviewer, "status": a.status, "note": a.note, "at": a.at}
                 for a in s.scalars(select(ApprovalRow).where(ApprovalRow.repo_id == r.id).order_by(ApprovalRow.at))]
    return {"branches": branches, "approvals": approvals}


@app.get("/repos/{name}/commits")
def commits(name: str, limit: int = 200, offset: int = 0, s: Session = Depends(db), u: str = Depends(user)) -> dict:
    r = repo_row(s, name)
    q = select(CommitRow).where(CommitRow.repo_id == r.id).order_by(CommitRow.created_at.desc(), CommitRow.id)
    rows = s.scalars(q.limit(min(limit, MAX_PAGE)).offset(offset)).all()
    return {"commits": [commit_dict(c) for c in rows], "offset": offset, "more": len(rows) == min(limit, MAX_PAGE)}


@app.get("/repos/{name}/commits/{cid}")
def get_commit(name: str, cid: str, s: Session = Depends(db), u: str = Depends(user)) -> dict[str, Any]:
    r = repo_row(s, name)
    c = s.get(CommitRow, (r.id, resolve_rev(s, r.id, cid)))
    out = commit_dict(c)
    out["timeline_view"] = view(load_timeline(c.timeline))
    if c.parents:
        ops = diff(commit_timeline(s, r.id, c.parents[0]), load_timeline(c.timeline))
        out["summary"] = summary(ops, out["timeline_view"]["rate"])
    return out


@app.get("/repos/{name}/commits/{cid}/proxy")
def proxy(name: str, cid: str, request: Request, s: Session = Depends(db), u: str = Depends(user)) -> dict:
    """Proxy render for a commit; merges inherit the nearest first parent's proxy."""
    r = repo_row(s, name)
    oid: str | None = resolve_rev(s, r.id, cid)
    while oid:
        c = s.get(CommitRow, (r.id, oid))
        render = s.get(RenderRow, (r.id, oid))
        p = render.oid if render else json.loads(storage().get(c.manifest)).get("proxy")
        if p:
            return {"url": storage().download_url(p, str(request.base_url)), "from": oid}
        oid = c.parents[0] if c.parents else None
    return {"url": None}


@app.put("/repos/{name}/commits/{cid}/proxy")
async def upload_render(name: str, cid: str, request: Request, s: Session = Depends(db),
                        u: str = Depends(user)) -> dict[str, str]:
    """Body: the video file (an H.264 export sized for review). Later versions show it until they get their own."""
    r = repo_row(s, name)
    cid = resolve_rev(s, r.id, cid)
    data = await request.body()  # shortcut: whole file in memory; stream to storage if renders grow past ~1 GB
    if not data:
        raise HTTPException(400, "empty upload")
    oid = hashlib.sha256(data).hexdigest()
    storage().put(oid, data)
    s.merge(RenderRow(repo_id=r.id, commit_id=cid, oid=oid))
    s.commit()
    return {"oid": oid}


@app.post("/repos/{name}/branches")
def create_branch(name: str, body: dict[str, Any] = Body(...), s: Session = Depends(db),
                  u: str = Depends(user)) -> dict:
    r = repo_row(s, name)
    if s.get(BranchRow, (r.id, body["name"])):
        raise HTTPException(409, "branch exists")
    head = resolve_rev(s, r.id, body.get("from") or "main")
    s.add(BranchRow(repo_id=r.id, name=body["name"], head=head))
    s.commit()
    return {"name": body["name"], "head": head}


# ---------- diff, merge, approvals ----------

@app.get("/repos/{name}/diff")
def get_diff(name: str, a: str, b: str, s: Session = Depends(db), u: str = Depends(user)) -> dict[str, Any]:
    r = repo_row(s, name)
    ca, cb = resolve_rev(s, r.id, a), resolve_rev(s, r.id, b)
    ta, tb = commit_timeline(s, r.id, ca), commit_timeline(s, r.id, cb)
    ops = cached_diff(s.get(CommitRow, (r.id, ca)).timeline, s.get(CommitRow, (r.id, cb)).timeline)
    return {"a": ca, "b": cb, "ops": ops, "summary": summary(ops, tb.rate), "before": view(ta), "after": view(tb)}


@lru_cache(maxsize=512)
def cached_diff(ta: str, tb: str) -> list[dict[str, Any]]:
    return diff(load_timeline(ta), load_timeline(tb))


@app.post("/repos/{name}/merge")
def merge_branches(name: str, body: dict[str, Any] = Body(...), s: Session = Depends(db),
                   u: str = Depends(user)) -> dict[str, Any]:
    """Preview (commit=false) or commit a merge of `source` into `into`. `choices` resolve conflicts."""
    r = repo_row(s, name)
    into, source = s.get(BranchRow, (r.id, body["into"])), s.get(BranchRow, (r.id, body["source"]))
    if not into or not source:
        raise HTTPException(404, "unknown branch")
    g = graph(s, r.id)
    base = merge_base(g, into.head, source.head)
    if base == source.head:
        return {"status": "up_to_date", "conflicts": [], "ops": [], "summary": "Already up to date"}
    ours, theirs = commit_timeline(s, r.id, into.head), commit_timeline(s, r.id, source.head)
    if base == into.head:
        ops = diff(ours, theirs)
        if body.get("commit"):
            into.head = source.head
            s.commit()
        return {"status": "fast_forward", "conflicts": [], "ops": ops, "summary": summary(ops, ours.rate),
                "head": source.head if body.get("commit") else None, "after": view(theirs)}
    base_tl = commit_timeline(s, r.id, base) if base else tlm.Timeline("", ours.rate)
    merged, conflicts = merge(base_tl, ours, theirs, body.get("choices") or {})
    ops = diff(ours, merged)
    out = {"status": "conflicts" if any(c["resolved"] is None for c in conflicts) else "clean",
           "conflicts": conflicts, "ops": ops, "summary": summary(ops, ours.rate), "after": view(merged),
           "base": base, "ours": into.head, "theirs": source.head}
    if body.get("commit"):
        if out["status"] == "conflicts":
            raise HTTPException(409, "resolve every conflict first")
        out["head"] = new_commit(s, r, merged, f"Merge {source.name} into {into.name}", [into.head, source.head],
                                 into.name, u)
    return out


def new_commit(s: Session, r: RepoRow, tl: tlm.Timeline, message: str, parents: list[str], branch: str,
               author: str, media_refs: list[dict[str, Any]] = ()) -> str:
    data = tlm.dumps(tl)
    toid = hashlib.sha256(data).hexdigest()
    storage().put(toid, data)
    manifests = [s.get(CommitRow, (r.id, p)).manifest for p in parents]
    media: dict[str, Any] = {ref["hash"]: ref for ref in media_refs}
    for m in manifests:
        for ref in json.loads(storage().get(m))["media"]:
            media[ref["hash"]] = ref
    mdata = canon({"type": "manifest", "media": sorted(media.values(), key=lambda x: x["hash"])})
    moid = hashlib.sha256(mdata).hexdigest()
    storage().put(moid, mdata)
    c = {"type": "commit", "parents": parents, "author": author, "message": message, "created_at": time.time(),
         "branch": branch, "timeline": toid, "project": s.get(CommitRow, (r.id, parents[0])).project if parents else None,
         "manifest": moid}
    cdata = canon(c)
    coid = hashlib.sha256(cdata).hexdigest()
    storage().put(coid, cdata)
    register(s, r, [toid, moid, coid], {coid: c}, {branch: {"new": coid}}, [])
    return coid


NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")


@app.post("/repos/{name}/snapshots")
def import_snapshot(name: str, body: dict[str, Any] = Body(...), s: Session = Depends(db),
                    u: str = Depends(user)) -> dict[str, Any]:
    """Commit an NLE export uploaded from the app. Body: filename, content (file text), branch (default main),
    message, from (where a new branch starts). Footage is never uploaded: clips are identified by the NLE's asset ids."""
    filename, branch = str(body.get("filename", "")), str(body.get("branch") or "main").strip()
    if not NAME.match(name) or not NAME.match(branch):
        raise HTTPException(400, "names may use letters, digits, dot, dash and underscore")
    try:
        tl = convert.load_bytes(filename, str(body.get("content", "")).encode("utf-8"))
    except Exception as e:
        raise HTTPException(400, f"Could not read {filename}: {e}") from e
    r = repo_row(s, name, create=True)
    head = s.get(BranchRow, (r.id, branch))
    parent = head.head if head else resolve_rev(s, r.id, body["from"]) if body.get("from") else None
    prev = commit_timeline(s, r.id, parent) if parent else None
    tlm.assign_ids(tl, prev)
    if parent and hashlib.sha256(tlm.dumps(tl)).hexdigest() == s.get(CommitRow, (r.id, parent)).timeline:
        if not head:
            register(s, r, [], {}, {branch: {"new": parent}}, [])
        return {"status": "unchanged", "branch": branch, "head": parent}
    refs = [{"hash": it.media, "original_path_hint": it.url, "fps": tl.rate, "proxy": None}
            for t in tl.tracks for it in t.items if it.kind == "clip" and it.media]
    message = str(body.get("message") or "").strip() or f"Imported {filename}"
    cid = new_commit(s, r, tl, message, [parent] if parent else [], branch, u, refs)
    return {"status": "committed", "branch": branch, "head": cid,
            "summary": summary(diff(prev, tl), tl.rate) if prev else f"First version of {tl.name or filename}"}


@app.get("/repos/{name}/commits/{cid}/export")
def export_commit(name: str, cid: str, format: str = "fcpxml", s: Session = Depends(db),
                  u: str = Depends(user)) -> Response:
    """The version as a file to import into the NLE as a new project or sequence."""
    r = repo_row(s, name)
    cid = resolve_rev(s, r.id, cid)
    try:
        data, suffix, notes = convert.dump_bytes(commit_timeline(s, r.id, cid), format)
    except Exception as e:
        raise HTTPException(400 if isinstance(e, ValueError) else 500, f"Export failed: {e}") from e
    return Response(data, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{name}-{cid[:8]}{suffix}"', "X-Cutline-Notes": "; ".join(notes)})


@app.post("/repos/{name}/approvals")
def approve(name: str, body: dict[str, Any] = Body(...), s: Session = Depends(db), u: str = Depends(user)) -> dict:
    r = repo_row(s, name)
    if body.get("status", "approved") not in ("approved", "changes_requested"):
        raise HTTPException(400, "status must be approved or changes_requested")
    a = ApprovalRow(repo_id=r.id, commit_id=resolve_rev(s, r.id, body["commit"]), reviewer=u,
                    status=body.get("status", "approved"), note=body.get("note", ""), at=time.time())
    s.add(a)
    s.commit()
    return {"id": a.id, "commit": a.commit_id}


@app.get("/repos/{name}/branches/{branch}/approval")
def since_approval(name: str, branch: str, s: Session = Depends(db), u: str = Depends(user)) -> dict[str, Any]:
    """Last approved commit in this branch's first parent history, and everything changed since."""
    r = repo_row(s, name)
    head = resolve_rev(s, r.id, branch)
    approved = {a.commit_id: a for a in s.scalars(select(ApprovalRow).where(
        ApprovalRow.repo_id == r.id, ApprovalRow.status == "approved").order_by(ApprovalRow.at))}
    g = graph(s, r.id)
    oid: str | None = head
    while oid and oid not in approved:
        oid = (g.get(oid) or [None])[0]
    if not oid:
        return {"approval": None}
    a = approved[oid]
    ta, tb = commit_timeline(s, r.id, oid), commit_timeline(s, r.id, head)
    ops = diff(ta, tb)
    return {"approval": {"commit": a.commit_id, "reviewer": a.reviewer, "note": a.note, "at": a.at},
            "head": head, "ops": ops, "summary": summary(ops, tb.rate)}


# ---------- comments ----------

@app.get("/repos/{name}/commits/{cid}/comments")
def list_comments(name: str, cid: str, s: Session = Depends(db), u: str = Depends(user)) -> list[dict[str, Any]]:
    """Comments on this commit or its ancestors whose clip survived, placed at the clip's current position."""
    r = repo_row(s, name)
    cid = resolve_rev(s, r.id, cid)
    anc = ancestors(graph(s, r.id), cid)
    clips = commit_timeline(s, r.id, cid).clips()
    rate = commit_timeline(s, r.id, cid).rate
    out = []
    rows = s.scalars(select(CommentRow).where(CommentRow.repo_id == r.id).order_by(CommentRow.created_at)
                     .limit(5000)).all()
    for c in rows:
        if c.commit_id not in anc:
            continue
        if c.clip_id:
            if c.clip_id not in clips:
                continue  # clip was cut
            time_s = clips[c.clip_id][3] / rate + c.offset
        elif c.commit_id == cid:
            time_s = c.offset
        else:
            continue
        out.append({"id": c.id, "commit": c.commit_id, "clip": c.clip_id, "time": time_s, "author": c.author,
                    "text": c.text, "parent_id": c.parent_id, "resolved": c.resolved, "created_at": c.created_at,
                    "carried": c.commit_id != cid})
    return out


@app.post("/repos/{name}/comments")
def add_comment(name: str, body: dict[str, Any] = Body(...), s: Session = Depends(db), u: str = Depends(user)) -> dict:
    """Body: commit, time (seconds on the timeline), text, parent_id. Anchors to the clip under the playhead."""
    r = repo_row(s, name)
    cid = resolve_rev(s, r.id, body["commit"])
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "text is required")
    tl = commit_timeline(s, r.id, cid)
    t = float(body.get("time", 0))
    clip_id, offset = None, t
    frame = round(t * tl.rate)
    for track in tl.tracks:  # anchor to the topmost picture clip under the playhead
        if track.kind != "Video" or track.role != "picture":
            continue
        pos = 0
        for it in track.items:
            if it.kind == "clip" and pos <= frame < pos + it.dur:
                clip_id, offset = it.id, (frame - pos) / tl.rate
            pos += it.dur
    row = CommentRow(repo_id=r.id, commit_id=cid, clip_id=clip_id, offset=offset, author=u, text=text,
                     parent_id=body.get("parent_id"), resolved=False, created_at=time.time())
    s.add(row)
    s.commit()
    return {"id": row.id}


@app.patch("/comments/{comment_id}")
def update_comment(comment_id: int, body: dict[str, Any] = Body(...), s: Session = Depends(db),
                   u: str = Depends(user)) -> dict:
    c = s.get(CommentRow, comment_id)
    if not c:
        raise HTTPException(404, "no such comment")
    c.resolved = bool(body.get("resolved", c.resolved))
    s.commit()
    return {"id": c.id, "resolved": c.resolved}


# ---------- review links ----------

@app.post("/repos/{name}/shares")
def create_share(name: str, request: Request, body: dict[str, Any] = Body(...), s: Session = Depends(db),
                 u: str = Depends(user)) -> dict[str, str]:
    """Body: commit, reviewer (shown as the author of their comments and approval)."""
    r = repo_row(s, name)
    reviewer = str(body.get("reviewer", "")).strip()
    if not reviewer:
        raise HTTPException(400, "reviewer is required")
    row = ShareRow(token=secrets.token_urlsafe(24), repo_id=r.id, commit_id=resolve_rev(s, r.id, body["commit"]),
                   reviewer=reviewer, created_by=u, created_at=time.time())
    s.add(row)
    s.commit()
    base = os.environ.get("CUTLINE_PUBLIC_URL") or str(request.base_url)
    return {"token": row.token, "url": f"{base.rstrip('/')}/review/{row.token}"}


@app.delete("/shares/{token}")
def revoke_share(token: str, s: Session = Depends(db), u: str = Depends(user)) -> dict[str, bool]:
    row = s.get(ShareRow, token)
    if not row:
        raise HTTPException(404, "no such link")
    row.revoked = True
    s.commit()
    return {"ok": True}


def share_row(s: Session, token: str) -> tuple[ShareRow, str]:
    row = s.get(ShareRow, token)
    if not row or row.revoked:
        raise HTTPException(404, "This review link is not valid. Ask the team for a new one.")
    return row, s.get(RepoRow, row.repo_id).name


@app.get("/share/{token}")
def open_share(token: str, request: Request, s: Session = Depends(db)) -> dict[str, Any]:
    row, name = share_row(s, token)
    # Reviewers see only threads they started; team comments stay internal.
    every = list_comments(name, row.commit_id, s, row.reviewer)
    mine = {c["id"] for c in every if not c["parent_id"] and c["author"] == row.reviewer}
    last = s.scalars(select(ApprovalRow).where(ApprovalRow.repo_id == row.repo_id, ApprovalRow.commit_id ==
                     row.commit_id, ApprovalRow.reviewer == row.reviewer).order_by(ApprovalRow.at.desc())).first()
    return {"reviewer": row.reviewer, "commit": get_commit(name, row.commit_id, s, row.reviewer),
            "proxy": proxy(name, row.commit_id, request, s, row.reviewer)["url"],
            "comments": [c for c in every if c["id"] in mine or c["parent_id"] in mine],
            "approval": {"status": last.status, "note": last.note, "at": last.at} if last else None}


@app.post("/share/{token}/comments")
def share_comment(token: str, body: dict[str, Any] = Body(...), s: Session = Depends(db)) -> dict:
    row, name = share_row(s, token)
    return add_comment(name, {"commit": row.commit_id, "time": body.get("time", 0), "text": body.get("text", ""),
                              "parent_id": body.get("parent_id")}, s, row.reviewer)


@app.post("/share/{token}/approve")
def share_approve(token: str, body: dict[str, Any] = Body(...), s: Session = Depends(db)) -> dict:
    row, name = share_row(s, token)
    return approve(name, {"commit": row.commit_id, "status": body.get("status", "approved"),
                          "note": body.get("note", "")}, s, row.reviewer)


@app.get("/review/{token}")
def review_page(token: str) -> FileResponse:
    if not (WEB / "index.html").exists():
        raise HTTPException(404, "Web UI not built. Run: cd packages/desktop && npm run build")
    return FileResponse(WEB / "index.html")


if (WEB / "assets").exists():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


# ---------- locks ----------

@app.get("/repos/{name}/locks")
def list_locks(name: str, s: Session = Depends(db), u: str = Depends(user)) -> list[dict[str, Any]]:
    r = repo_row(s, name)
    now = time.time()
    return [{"path": x.path, "user": x.user, "acquired_at": x.acquired_at, "age_s": now - x.acquired_at}
            for x in s.scalars(select(LockRow).where(LockRow.repo_id == r.id).limit(MAX_PAGE))]


@app.post("/repos/{name}/locks")
def take_lock(name: str, body: dict[str, Any] = Body(...), s: Session = Depends(db), u: str = Depends(user)) -> dict:
    r = repo_row(s, name, create=True)
    row = s.get(LockRow, (r.id, body["path"]))
    if row and row.user != u:
        raise HTTPException(409, f"locked by {row.user} {int((time.time() - row.acquired_at) / 60)} min ago")
    if not row:
        s.add(LockRow(repo_id=r.id, path=body["path"], user=u, acquired_at=time.time()))
        s.commit()
    return {"path": body["path"], "user": u}


@app.delete("/repos/{name}/locks")
def release_lock(name: str, path: str, force: bool = False, s: Session = Depends(db), u: str = Depends(user)) -> dict:
    r = repo_row(s, name)
    row = s.get(LockRow, (r.id, path))
    if not row:
        raise HTTPException(404, "not locked")
    if row.user != u and not force:
        raise HTTPException(409, f"locked by {row.user}")
    s.delete(row)
    s.commit()
    return {"path": path, "released": True}


# ---------- storage settings ----------

SECRET_MASK = "********"


@app.get("/settings/storage")
def get_storage(s: Session = Depends(db), u: str = Depends(user)) -> dict[str, Any]:
    cfg = _storage_cfg() or {}
    row = s.get(SettingRow, "managed")
    return {**cfg, "secret": SECRET_MASK if cfg.get("secret") else "", "mode": "bucket" if cfg else "local",
            "managed": bool(row and row.value.get("on"))}


@app.put("/settings/storage")
def put_storage(body: dict[str, Any] = Body(...), s: Session = Depends(db), u: str = Depends(user)) -> dict:
    old = _storage_cfg() or {}
    cfg = {k: body.get(k, "") for k in ("endpoint", "public_endpoint", "bucket", "key", "secret", "region")}
    if cfg["secret"] == SECRET_MASK:
        cfg["secret"] = old.get("secret", "")
    row = s.get(SettingRow, "storage") or SettingRow(key="storage", value={})
    row.value = cfg
    s.merge(row)
    m = s.get(SettingRow, "managed") or SettingRow(key="managed", value={})
    m.value = {"on": bool(body.get("managed"))}
    s.merge(m)
    s.commit()
    _storage[0] = st.from_config(_storage_cfg(), DATA)
    return {"ok": True}


@app.post("/settings/storage/test")
def test_storage(body: dict[str, Any] = Body(None), u: str = Depends(user)) -> dict[str, Any]:
    cfg = body or _storage_cfg()
    if cfg and cfg.get("secret") == SECRET_MASK:
        cfg = {**cfg, "secret": (_storage_cfg() or {}).get("secret", "")}
    try:
        return {"ok": True, "message": st.from_config(cfg, DATA).test()}
    except Exception as e:  # noqa: BLE001 - any connection failure is reported to the settings page
        return {"ok": False, "message": str(e)}


# ---------- demo ----------

def import_local(s: Session, local: Repo, name: str) -> dict[str, Any]:
    r = repo_row(s, name, create=True)
    oids = local.all_objects()
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda o: storage().put(o, local.get(o)), oids))
    commits = {}
    for o in oids:
        try:
            c = local.get_json(o)
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(c, dict) and c.get("type") == "commit":
            commits[o] = c
    branches = {b: {"new": h} for b, h in local.branches().items()}
    return register(s, r, oids, commits, branches, local.approvals(), force=True)


@app.post("/demo/seed")
def seed(s: Session = Depends(db), u: str = Depends(user)) -> dict[str, Any]:
    """Recreate the phone-review demo repo."""
    from cutline_demo.seed import main as seed_main

    old = s.scalar(select(RepoRow).where(RepoRow.name == "phone-review"))
    if old:
        for model in (BranchRow, CommitRow, CommentRow, ApprovalRow, LockRow):
            s.query(model).filter(model.repo_id == old.id).delete()
        s.delete(old)
        s.commit()
    with tempfile.TemporaryDirectory() as tmp:
        seed_main([tmp + "/phone-review"])
        return import_local(s, Repo(tmp + "/phone-review"), "phone-review")
