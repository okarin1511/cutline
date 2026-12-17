from __future__ import annotations

import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest

os.environ["CUTLINE_DATA"] = tempfile.mkdtemp()
os.environ.pop("CUTLINE_S3_BUCKET", None)

import httpx
import uvicorn

from cutline_cli import client
from cutline_core.repo import Repo
from cutline_demo.seed import main as seed
from cutline_server.app import app


@pytest.fixture(scope="module")
def url() -> str:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="error"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


def test_push_pull_roundtrip(url: str, tmp_path: Path) -> None:
    seed([str(tmp_path / "a")])
    a = Repo(tmp_path / "a")
    a.set_config(remote=url)
    assert "updated" in client.push(a)
    assert "pushed 0 object(s)" in client.push(a)  # nothing new the second time

    b = Repo.init(tmp_path / "b", "phone-review", url)
    client.pull(b)
    assert b.branches() == a.branches() and len(b.approvals()) == 1
    assert b.timeline("main") == a.timeline("main")


def test_api_merge_conflict_resolve_and_approval(url: str) -> None:
    h = httpx.Client(base_url=url, headers={"X-Cutline-User": "jordan"}, timeout=60)
    assert h.post("/demo/seed").status_code == 200
    body = {"into": "main", "source": "sound-fix"}
    prev = h.post("/repos/phone-review/merge", json=body).json()
    assert prev["status"] == "conflicts" and len(prev["conflicts"]) == 1
    cid = prev["conflicts"][0]["id"]
    assert h.post("/repos/phone-review/merge", json={**body, "commit": True}).status_code == 409
    done = h.post("/repos/phone-review/merge", json={**body, "choices": {cid: "theirs"}, "commit": True}).json()
    assert done["status"] == "clean" and done["head"]
    c = h.get(f"/repos/phone-review/commits/{done['head']}").json()
    assert len(c["parents"]) == 2 and c["timeline_view"]["tracks"]

    a = h.get("/repos/phone-review/branches/sponsor-cut/approval").json()
    assert a["approval"]["reviewer"] == "sponsor" and [o["op"] for o in a["ops"]] == ["clip_trimmed"]


def test_comments_carry_across_commits(url: str) -> None:
    h = httpx.Client(base_url=url, headers={"X-Cutline-User": "sponsor"}, timeout=60)
    h.post("/demo/seed")
    commits = h.get("/repos/phone-review/commits", params={"limit": 50}).json()["commits"]
    sponsor = [c for c in commits if c["branch"] == "sponsor-cut"]
    old, new = sponsor[-1]["id"], sponsor[0]["id"]  # oldest and newest sponsor-cut commits
    assert h.post("/repos/phone-review/comments", json={"commit": old, "time": 30.0, "text": "logo too small"}
                  ).status_code == 200
    on_new = h.get(f"/repos/phone-review/commits/{new}/comments").json()
    assert [c["text"] for c in on_new] == ["logo too small"] and on_new[0]["carried"]
    assert h.patch(f"/comments/{on_new[0]['id']}", json={"resolved": True}).json()["resolved"]


def test_locks(url: str) -> None:
    a = httpx.Client(base_url=url, headers={"X-Cutline-User": "jordan"}, timeout=60)
    b = httpx.Client(base_url=url, headers={"X-Cutline-User": "priya"}, timeout=60)
    assert a.post("/repos/phone-review/locks", json={"path": "review.prproj"}).status_code == 200
    assert b.post("/repos/phone-review/locks", json={"path": "review.prproj"}).status_code == 409
    assert a.get("/repos/phone-review/locks").json()[0]["user"] == "jordan"
    assert a.delete("/repos/phone-review/locks", params={"path": "review.prproj"}).status_code == 200


def test_share_link_review(url: str) -> None:
    team = httpx.Client(base_url=url, headers={"X-Cutline-User": "jordan"}, timeout=60)
    team.post("/demo/seed")
    head = team.get("/repos/phone-review/refs").json()["branches"]["sponsor-cut"]
    assert team.post("/repos/phone-review/shares", json={"commit": head, "reviewer": " "}).status_code == 400
    link = team.post("/repos/phone-review/shares", json={"commit": "sponsor-cut", "reviewer": "dbrand"}).json()
    tok = link["token"]
    assert link["url"].endswith(f"/review/{tok}")
    team.post("/repos/phone-review/comments", json={"commit": head, "time": 5.0, "text": "internal note"})

    sponsor = httpx.Client(base_url=url, timeout=60)  # no user header: the token is the only credential
    page = sponsor.get(f"/share/{tok}").json()
    assert page["reviewer"] == "dbrand" and page["commit"]["id"] == head and page["comments"] == []

    cid = sponsor.post(f"/share/{tok}/comments", json={"time": 12.0, "text": "logo bigger please"}).json()["id"]
    team.post("/repos/phone-review/comments", json={"commit": head, "time": 12.0, "text": "on it", "parent_id": cid})
    seen = sponsor.get(f"/share/{tok}").json()["comments"]
    assert [(c["author"], c["text"]) for c in seen] == [("dbrand", "logo bigger please"), ("jordan", "on it")]

    assert sponsor.post(f"/share/{tok}/approve", json={"status": "nope"}).status_code == 400
    assert sponsor.post(f"/share/{tok}/approve", json={"note": "good to go"}).status_code == 200
    assert sponsor.get(f"/share/{tok}").json()["approval"]["status"] == "approved"
    assert team.get("/repos/phone-review/branches/sponsor-cut/approval").json()["approval"]["reviewer"] == "dbrand"

    assert team.delete(f"/shares/{tok}").status_code == 200
    assert sponsor.get(f"/share/{tok}").status_code == 404
    assert sponsor.post(f"/share/{tok}/comments", json={"text": "x"}).status_code == 404


FCPXML = Path(__file__).parents[2] / "core" / "tests" / "fixtures" / "review.fcpxml"


def test_import_fcpxml_and_export(url: str) -> None:
    h = httpx.Client(base_url=url, headers={"X-Cutline-User": "jordan"}, timeout=60)
    text = FCPXML.read_text()
    up = lambda **kw: h.post("/repos/fcp-import/snapshots", json={"filename": "Review.fcpxml", "content": text, **kw})
    first = up(message="From Final Cut").json()
    assert first["status"] == "committed" and first["branch"] == "main"
    assert up().json()["status"] == "unchanged"

    text = text.replace('amount="-12dB"', 'amount="-9dB"')
    snd = up(branch="sound", **{"from": "main"}).json()
    assert snd["status"] == "committed" and "Music bed" in snd["summary"]
    assert h.get("/repos/fcp-import/refs").json()["branches"] == {"main": first["head"], "sound": snd["head"]}
    c = h.get(f"/repos/fcp-import/commits/{snd['head']}").json()
    assert c["parents"] == [first["head"]] and c["message"] == "Imported Review.fcpxml" and c["author"] == "jordan"

    out = h.get(f"/repos/fcp-import/commits/{snd['head']}/export", params={"format": "fcpxml"})
    assert out.status_code == 200 and 'amount="-9dB"' in out.text and "Marques Brownlee" in out.text
    assert out.headers["content-disposition"] == f'attachment; filename="fcp-import-{snd["head"][:8]}.fcpxml"'
    edl = h.get(f"/repos/fcp-import/commits/{snd['head']}/export", params={"format": "edl"})
    assert edl.status_code == 200 and "TITLE" in edl.text
    assert h.get(f"/repos/fcp-import/commits/{snd['head']}/export", params={"format": "mp4"}).status_code == 400

    bad = h.post("/repos/fcp-import/snapshots", json={"filename": "notes.txt", "content": "hi"})
    assert bad.status_code == 400
    broken = h.post("/repos/fcp-import/snapshots", json={"filename": "x.fcpxml", "content": "<xmeml/>"})
    assert broken.status_code == 400 and "x.fcpxml" in broken.json()["detail"]
    assert h.post("/repos/fcp-import/snapshots", json={"filename": "a.fcpxml", "content": text, "branch": "../x"}
                  ).status_code == 400


def test_upload_render_streams_to_safari(url: str) -> None:
    h = httpx.Client(base_url=url, headers={"X-Cutline-User": "jordan"}, timeout=60)
    v1 = h.post("/repos/renders/snapshots", json={"filename": "a.fcpxml", "content": FCPXML.read_text()}).json()["head"]
    assert h.get(f"/repos/renders/commits/{v1}/proxy").json()["url"] is None
    assert h.put(f"/repos/renders/commits/{v1}/proxy", content=b"").status_code == 400
    mp4 = b"\x00\x00\x00\x18ftypmp42" + bytes(range(256)) * 40
    assert h.put(f"/repos/renders/commits/{v1}/proxy", content=mp4).status_code == 200
    v2 = h.post("/repos/renders/snapshots", json={"filename": "a.fcpxml", "content": FCPXML.read_text().replace(
        'amount="-12dB"', 'amount="-9dB"')}).json()["head"]
    p = h.get(f"/repos/renders/commits/{v2}/proxy").json()
    assert p["from"] == v1 and p["url"]  # a new version without its own render shows the last one
    part = httpx.get(p["url"], headers={"Range": "bytes=0-9"})
    assert part.status_code == 206 and part.content == mp4[:10] and part.headers["content-type"] == "video/mp4"
    assert part.headers["accept-ranges"] == "bytes"
