"""cutline CLI: thin wrapper over cutline_core.repo and the server client."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import typer

from cutline_core.convert import FORMATS, dump_bytes
from cutline_core.diff import diff as diff_tl
from cutline_core.diff import summary
from cutline_core.repo import Repo, RepoError

app = typer.Typer(no_args_is_help=True, add_completion=False)


def repo() -> Repo:
    try:
        return Repo.find()
    except RepoError as e:
        raise typer.BadParameter(str(e)) from e


def fail(e: Exception) -> None:
    typer.secho(f"error: {e}", fg="red", err=True)
    raise typer.Exit(1)


def print_ops(ops: list[dict[str, Any]], rate: float) -> None:
    for o in ops:
        at = f"{o['at'] / rate:7.2f}s" if o.get("at") is not None else "        "
        typer.echo(f"  {at}  {o['op']:<16} {o['name']}")
    typer.secho(summary(ops, rate), bold=True)


def print_conflicts(conflicts: list[dict[str, Any]]) -> None:
    for c in conflicts:
        state = c["resolved"] or "unresolved"
        typer.echo(f"  {c['id']:<28} {c['name']:<20} {c['domain']:<14} {state}")
        if not c["resolved"]:
            typer.echo(f"      ours:   {c['ours']}\n      theirs: {c['theirs']}")


@app.command()
def init(name: str = typer.Argument(""), remote: str = typer.Option(None, help="server URL")) -> None:
    """Create a repo in the current folder."""
    try:
        r = Repo.init(".", name, remote)
    except RepoError as e:
        fail(e)
    typer.echo(f"initialized {r.config['name']} on branch main")


@app.command()
def snap(file: Path, m: str = typer.Option(..., "-m", help="message"),
         project: Path = typer.Option(None, help="opaque NLE project file to store alongside")) -> None:
    """Snapshot a timeline export (.otio, .fcpxml, .xml, .edl)."""
    try:
        r = repo()
        oid = r.snapshot(file, m, project)
    except RepoError as e:
        fail(e)
    if oid is None:
        typer.echo("no changes")
        return
    c = r.commit(oid)
    parents = c["parents"]
    ops = diff_tl(r.timeline(parents[0]), r.timeline(oid)) if parents else []
    typer.echo(f"[{r.branch} {oid[:8]}] {m}")
    if parents:
        typer.echo(f"  {summary(ops, r.timeline(oid).rate)}")


@app.command()
def log(graph: bool = typer.Option(False, "--graph"), rev: str = typer.Argument("HEAD")) -> None:
    """Show history."""
    r = repo()
    try:
        commits = r.log(rev)
    except RepoError as e:
        fail(e)
    heads: dict[str, list[str]] = {}
    for b, oid in r.branches().items():
        heads.setdefault(oid, []).append(b)
    approved = {a["commit"] for a in r.approvals() if a["status"] == "approved"}
    for c in commits:
        marks = [f"({', '.join(heads[c['id']])})"] if c["id"] in heads else []
        if c["id"] in approved:
            marks.append("[approved]")
        prefix = ("*" if len(c["parents"]) < 2 else "M") + " " if graph else ""
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(c["created_at"]))
        typer.echo(f"{prefix}{c['id'][:8]} {when} {c['author']:<10} {c['message']} {' '.join(marks)}".rstrip())


@app.command()
def diff(a: str, b: str = typer.Argument("HEAD")) -> None:
    """Typed changes from a to b, plus a summary."""
    r = repo()
    try:
        tb = r.timeline(b)
        print_ops(diff_tl(r.timeline(a), tb), tb.rate)
    except RepoError as e:
        fail(e)


@app.command()
def branch(name: str = typer.Argument(None), from_: str = typer.Option(None, "--from")) -> None:
    """Create a branch, or list branches."""
    r = repo()
    if not name:
        for b, oid in r.branches().items():
            typer.echo(f"{'*' if b == r.branch else ' '} {b:<20} {oid[:8]}")
        return
    try:
        oid = r.create_branch(name, from_)
    except RepoError as e:
        fail(e)
    typer.echo(f"created {name} at {oid[:8]}")


@app.command()
def switch(name: str) -> None:
    """Switch the current branch."""
    try:
        repo().switch(name)
    except RepoError as e:
        fail(e)
    typer.echo(f"on {name}")


@app.command()
def merge(branch: str = typer.Argument(None), abort: bool = typer.Option(False, "--abort"),
          out: Path = typer.Option(None, help="write the merged timeline here (format from suffix)")) -> None:
    """Merge a branch into the current one. Prints conflicts."""
    r = repo()
    if abort:
        r.abort_merge()
        typer.echo("merge aborted")
        return
    try:
        if branch:
            oid, conflicts = r.merge(branch)
        else:
            state = r.merge_state()
            if not state:
                fail(RepoError("give a branch to merge"))
            oid, conflicts = None, r.merge_preview(state)[1]
    except RepoError as e:
        fail(e)
    _merge_result(r, oid, conflicts, out)


@app.command()
def resolve(conflict_id: str, take: str = typer.Option(..., "--take", help="ours or theirs"),
            out: Path = typer.Option(None)) -> None:
    """Pick a side for one conflict. Commits the merge once all are resolved."""
    r = repo()
    try:
        oid, conflicts = r.resolve_conflict(conflict_id, take)
    except RepoError as e:
        fail(e)
    _merge_result(r, oid, conflicts, out)


def _merge_result(r: Repo, oid: str | None, conflicts: list[dict[str, Any]], out: Path | None) -> None:
    if conflicts:
        print_conflicts(conflicts)
    if oid is None:
        typer.secho(f"{sum(not c['resolved'] for c in conflicts)} conflict(s). "
                    "Run cutline resolve <id> --take ours|theirs", fg="yellow")
        state = r.merge_state()
        tl = r.merge_preview(state)[0] if state else None
    else:
        typer.echo(f"merged into {r.branch} at {oid[:8]}")
        tl = r.timeline(oid)
    if out and tl:
        fmt = next((f for f, (_, suffix) in FORMATS.items() if suffix == out.suffix.lower()), "otio")
        out.write_bytes(dump_bytes(tl, fmt)[0])
        typer.echo(f"wrote {out}")


@app.command()
def export(rev: str = typer.Argument("HEAD"), format: str = typer.Option("fcpxml", "--format"),
           out: Path = typer.Option(None, "-o")) -> None:
    """Export a commit's timeline for import into the NLE as a new sequence."""
    if format not in FORMATS:
        fail(RepoError(f"format must be one of {', '.join(FORMATS)}"))
    r = repo()
    try:
        oid = r.resolve(rev)
        data, suffix, notes = dump_bytes(r.timeline(oid), format)
        path = out or Path(f"{r.config['name']}-{oid[:8]}{suffix}")
        path.write_bytes(data)
        for n in notes:
            typer.echo(n)
    except Exception as e:  # noqa: BLE001 - adapter errors surface as plain messages
        fail(e)
    typer.echo(f"wrote {path}. Import it into your NLE as a new sequence.")


@app.command()
def approve(rev: str = typer.Argument("HEAD"), m: str = typer.Option("", "-m"),
            reviewer: str = typer.Option(None)) -> None:
    """Approve a commit."""
    r = repo()
    try:
        oid = r.approve(rev, m, reviewer)
    except RepoError as e:
        fail(e)
    typer.echo(f"approved {oid[:8]}")


@app.command("since-approval")
def since_approval() -> None:
    """Everything changed since the last approved commit on this branch."""
    r = repo()
    a, ops = r.since_approval()
    if not a:
        typer.echo("no approved commit on this branch")
        return
    typer.echo(f"approved by {a['reviewer']} on {a['commit'][:8]}: {len(ops)} change(s) since")
    print_ops(ops, r.timeline("HEAD").rate)


@app.command()
def push() -> None:
    """Upload objects and branch heads to the remote."""
    from .client import push as do_push
    try:
        typer.echo(do_push(repo()))
    except Exception as e:  # noqa: BLE001 - network and server errors all surface to the user the same way
        fail(e)


@app.command()
def pull() -> None:
    """Download objects and branch heads from the remote."""
    from .client import pull as do_pull
    try:
        typer.echo(do_pull(repo()))
    except Exception as e:  # noqa: BLE001
        fail(e)


@app.command()
def lock(path: str) -> None:
    """Take an advisory lock on an opaque project file (needs a remote)."""
    from .client import lock as do_lock
    try:
        typer.echo(do_lock(repo(), path, True))
    except Exception as e:  # noqa: BLE001
        fail(e)


@app.command()
def unlock(path: str) -> None:
    """Release an advisory lock."""
    from .client import lock as do_lock
    try:
        typer.echo(do_lock(repo(), path, False))
    except Exception as e:  # noqa: BLE001
        fail(e)


@app.command()
def serve(port: int = typer.Option(8001), host: str = typer.Option("127.0.0.1")) -> None:
    """Run the Cutline server (SQLite + local folder unless CUTLINE_DB / CUTLINE_S3_* are set)."""
    import uvicorn

    uvicorn.run("cutline_server.app:app", host=host, port=port)


if __name__ == "__main__":
    app()
