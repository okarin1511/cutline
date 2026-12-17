"""Talks to a Cutline server: push, pull, locks."""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from cutline_core.repo import Repo, RepoError

BATCH = 1000


def _client(r: Repo) -> tuple[httpx.Client, str]:
    remote = r.config.get("remote")
    if not remote:
        raise RepoError("no remote: cutline init --remote <url>, or set remote in .cutline/config.json")
    headers = {"X-Cutline-User": os.environ.get("CUTLINE_USER", "")}
    if os.environ.get("CUTLINE_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['CUTLINE_TOKEN']}"
    return httpx.Client(base_url=remote.rstrip("/"), headers=headers, timeout=60), r.config["name"]


def _post(c: httpx.Client, url: str, body: dict[str, Any]) -> dict[str, Any]:
    res = c.post(url, json=body)
    if res.status_code >= 400:
        raise RepoError(f"{url}: {res.status_code} {res.text}")
    return res.json()


def _batched(c: httpx.Client, url: str, oids: list[str], key: str) -> Any:
    out: Any = [] if key == "missing" else {}
    for i in range(0, len(oids), BATCH):
        part = _post(c, url, {"oids": oids[i:i + BATCH]})[key]
        out = out + part if key == "missing" else {**out, **part}
    return out


def _transfer(c: httpx.Client, urls: dict[str, str], fn: Any) -> None:
    with ThreadPoolExecutor(8) as pool:
        for res in pool.map(fn, urls.items()):
            if res is not None and res.status_code >= 400:
                raise RepoError(f"transfer failed: {res.status_code} {res.text[:200]}")


def push(r: Repo) -> str:
    c, name = _client(r)
    with c:
        oids = r.all_objects()
        need = _batched(c, f"/repos/{name}/objects/missing", oids, "missing")
        urls = _batched(c, f"/repos/{name}/objects/upload-urls", need, "urls")
        # presigned S3 URLs must not carry our auth header
        _transfer(c, urls, lambda kv: (c if kv[1].startswith(str(c.base_url)) else httpx).put(
            kv[1], content=r.get(kv[0])))
        commits = {}
        for o in oids:
            try:
                obj = r.get_json(o)
            except ValueError:
                continue
            if isinstance(obj, dict) and obj.get("type") == "commit":
                commits[o] = obj
        res = _post(c, f"/repos/{name}/push", {
            "objects": oids, "commits": commits, "approvals": r.approvals(),
            "branches": {b: {"new": h} for b, h in r.branches().items()},
        })
    msg = f"pushed {len(need)} object(s); updated {', '.join(res['updated']) or 'nothing'}"
    if res["rejected"]:
        msg += f"; rejected {', '.join(res['rejected'])} (remote has new commits: pull and merge first)"
    return msg


def pull(r: Repo) -> str:
    c, name = _client(r)
    with c:
        res = c.get(f"/repos/{name}/refs")
        if res.status_code >= 400:
            raise RepoError(f"refs: {res.status_code} {res.text}")
        refs = res.json()
        commits, offset = [], 0
        while True:
            page = c.get(f"/repos/{name}/commits", params={"limit": BATCH, "offset": offset}).json()
            commits += page["commits"]
            offset += len(page["commits"])
            if not page["more"]:
                break
        want = {o for cm in commits for o in (cm["id"], cm["timeline"], cm["manifest"], cm["project"]) if o}
        need = sorted(o for o in want if not r.has(o))
        urls = _batched(c, f"/repos/{name}/objects/download-urls", need, "urls")

        def fetch(kv: tuple[str, str]) -> None:
            oid, url = kv
            data = (c if url.startswith(str(c.base_url)) else httpx).get(url).raise_for_status().content
            if hashlib.sha256(data).hexdigest() != oid:
                raise RepoError(f"corrupt object {oid}")
            r.put(data)

        _transfer(c, urls, fetch)
    updated, diverged = [], []
    for b, head in refs["branches"].items():
        local = r.head(b)
        if local == head:
            continue
        if local is None or local in r.ancestors(head):
            r.set_branch(b, head)
            updated.append(b)
        elif head not in r.ancestors(local):
            diverged.append(b)
    known = {(a["commit"], a["reviewer"], a["at"]) for a in r.approvals()}
    r._write("approvals.json", r.approvals() + [a for a in refs["approvals"]
                                                 if (a["commit"], a["reviewer"], a["at"]) not in known])
    msg = f"pulled {len(need)} object(s); updated {', '.join(updated) or 'nothing'}"
    if diverged:
        msg += f"; diverged {', '.join(diverged)} (merge the remote branch locally)"
    return msg


def lock(r: Repo, path: str, take: bool) -> str:
    c, name = _client(r)
    with c:
        res = c.post(f"/repos/{name}/locks", json={"path": path}) if take else \
            c.delete(f"/repos/{name}/locks", params={"path": path})
    if res.status_code >= 400:
        raise RepoError(res.json().get("detail", res.text))
    return f"{'locked' if take else 'unlocked'} {path}"
