"""Seed the section 10 demo: a 12 minute phone review, ~140 clips, role branches, merges, a conflict,
deliverable branches and a sponsor approval. Run: cutline-demo [folder]."""

from __future__ import annotations

import random
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from cutline_core import timeline as tlm
from cutline_core.repo import Repo
from cutline_core.timeline import Item, Timeline, Track

RATE = 24.0
SEGMENTS = [  # (name, seconds); picture alternates A-roll and B-roll
    ("intro", 60), ("unboxing", 75), ("design", 90), ("display", 90), ("outdoor camera", 105),
    ("performance", 90), ("battery", 75), ("software", 60), ("verdict", 75),
]


def _clip(name: str, dur_s: float, media: str, start: int = 0, **meta: Any) -> Item:
    return Item(tlm.new_id(), "clip", name, f"demo-{media}", f"media/{media}.mov", start, round(dur_s * RATE),
                meta)


def rough_cut() -> Timeline:
    rnd = random.Random(7)
    v1, dialog = [], []
    for seg, secs in SEGMENTS:
        left, n = secs, 0
        while left > 0:
            n += 1
            d = min(left, rnd.choice([4, 5, 6, 7, 8]))
            roll = "A-roll" if n % 2 else "B-roll"
            v1.append(_clip(f"{seg} {roll} {n}", d, f"{seg.replace(' ', '_')}_{roll}_{n}", rnd.randrange(0, 400)))
            left -= d
        for i in range(3):  # three dialog takes per segment
            dialog.append(_clip(f"{seg} VO {i + 1}", secs / 3, f"{seg.replace(' ', '_')}_vo_{i + 1}",
                                rnd.randrange(0, 200), audio_gain_db=0))
    music = [_clip(f"music bed {i + 1}", 180, f"bed_{i + 1}") for i in range(4)]
    sfx = [_clip(f"whoosh {i + 1}", 1, f"whoosh_{i + 1}") for i in range(6)]
    for s in sfx:  # spread sound effects with gaps
        s.meta["audio_gain_db"] = -6
    sfx_items: list[Item] = []
    for s in sfx:
        sfx_items += [Item(tlm.new_id(), "gap", dur=round(110 * RATE)), s]
    return Timeline("Phone review", RATE, [
        Track(tlm.new_id(), "V1", "Video", "picture", v1),
        Track(tlm.new_id(), "Graphics", "Video", "graphics", [Item(tlm.new_id(), "gap", dur=round(720 * RATE))]),
        Track(tlm.new_id(), "Dialog", "Audio", "dialog", dialog),
        Track(tlm.new_id(), "Music", "Audio", "music", music),
        Track(tlm.new_id(), "SFX", "Audio", "sfx", sfx_items),
    ])


def make_proxy(seconds: int) -> Path | None:
    """Bars with burned in timecode, 360p H.264. Cached; None without ffmpeg."""
    out = Path.home() / ".cache" / "cutline" / f"demo-proxy-{seconds}.mp4"
    if out.exists():
        return out
    if not shutil.which("ffmpeg"):
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    tc = "drawtext=timecode='00\\:00\\:00\\:00':rate=24:fontsize=48:fontcolor=white:x=(w-tw)/2:y=h-th-30" \
         ":box=1:boxcolor=black@0.7:boxborderw=10"
    tmp = out.with_suffix(".tmp.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"smptehdbars=size=640x360:rate=24:duration={seconds}", "-vf", tc, "-c:v", "libx264",
                    "-preset", "ultrafast", "-crf", "30", "-g", "48", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(tmp)], check=True)
    tmp.replace(out)
    return out


def track(tl: Timeline, name: str) -> Track:
    return next(t for t in tl.tracks if t.name == name)


def named(tl: Timeline, prefix: str) -> list[Item]:
    return [it for t in tl.tracks for it in t.items if it.name.startswith(prefix)]


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    root = Path(argv[0] if argv else "demo-out").resolve()
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    r = Repo.init(root, "phone-review")
    cut = root / "cut.otio"

    proxy = make_proxy(sum(s for _, s in SEGMENTS) + 60)

    def snap(tl: Timeline, msg: str, who: str) -> str:
        tlm.write_file(tl, str(cut))
        # shortcut: one bars-and-timecode proxy stands in for every commit until the proxy pipeline (phase 5)
        oid = r.snapshot(cut, msg, author=who, proxy=proxy)
        assert oid, msg
        return oid

    def on(branch: str) -> Timeline:
        r.switch(branch)
        return r.timeline("HEAD")

    # 1. rough cut on main
    snap(rough_cut(), "Rough cut v1", "jordan")
    for b in ("editor", "sound", "color", "graphics"):
        r.create_branch(b)

    # 2. editor: trim intro, swap two B-roll shots, add a segue
    t = on("editor")
    intro = named(t, "intro A-roll 1")[0]
    intro.start += 29
    intro.dur -= 29
    for it, alt in zip(named(t, "design B-roll")[:2], ("design_B-roll_alt_1", "design_B-roll_alt_2")):
        it.media, it.url, it.name = f"demo-{alt}", f"media/{alt}.mov", it.name + " (alt)"
    v1 = track(t, "V1").items
    first_display = v1.index(named(t, "display")[0])
    v1.insert(first_display, _clip("segue to display", 3, "segue_display"))
    snap(t, "Tighten intro, swap design B-roll, add segue", "jordan")

    # 3. sound: new music bed, lower dialog gain in two sections
    t = on("sound")
    bed = named(t, "music bed 1")[0]
    bed.media, bed.url, bed.name = "demo-bed_upbeat", "media/bed_upbeat.mov", "music bed upbeat"
    for it in named(t, "unboxing VO") + named(t, "battery VO"):
        it.meta["audio_gain_db"] = -3
    snap(t, "Swap music bed, lower dialog in unboxing and battery", "priya")

    # 4. color: regrade the outdoor sequence
    t = on("color")
    for it in named(t, "outdoor camera"):
        if it.kind == "clip" and track(t, "V1").items.count(it):
            it.meta["color"] = {"exposure": 0.3, "temperature": -200, "saturation": 1.1}
    snap(t, "Regrade outdoor sequence", "cora")

    # 5. graphics: lower thirds and spec cards
    t = on("graphics")
    track(t, "Graphics").items = [
        Item(tlm.new_id(), "gap", dur=round(5 * RATE)),
        _clip("lower third: host", 6, "gfx_lt_host"),
        Item(tlm.new_id(), "gap", dur=round(200 * RATE)),
        _clip("spec card: display", 8, "gfx_spec_display"),
        Item(tlm.new_id(), "gap", dur=round(160 * RATE)),
        _clip("spec card: camera", 8, "gfx_spec_camera"),
        Item(tlm.new_id(), "gap", dur=round(140 * RATE)),
        _clip("spec card: battery", 8, "gfx_spec_battery"),
    ]
    snap(t, "Add lower thirds and spec cards", "gabe")

    # 6. merge all four, zero conflicts
    r.switch("main")
    for b in ("editor", "sound", "color", "graphics"):
        oid, conflicts = r.merge(b, author="jordan")
        assert oid and not conflicts, (b, conflicts)

    # 7. deliverable branches
    r.create_branch("shorts-9x16")
    r.create_branch("sponsor-cut")
    t = on("shorts-9x16")
    t.name = "Phone review (Shorts 9:16)"
    keep = {it.id for it in named(t, "outdoor camera") + named(t, "verdict")}
    for tr in t.tracks:
        tr.items = [it for it in tr.items if it.id in keep] if tr.name in ("V1", "Dialog") else []
    snap(t, "Shorts cut: camera and verdict only", "jordan")

    t = on("sponsor-cut")
    v1 = track(t, "V1").items
    at = v1.index(named(t, "performance")[0])
    v1[at:at] = [_clip("sponsor read A-roll", 20, "sponsor_read"), _clip("sponsor product B-roll", 10, "sponsor_broll")]
    dlg = track(t, "Dialog").items
    at = dlg.index(named(t, "performance VO")[0])
    dlg[at:at] = [_clip("sponsor VO", 30, "sponsor_vo", audio_gain_db=0)]
    snap(t, "Sponsor integration v1", "jordan")
    named(t, "sponsor product B-roll")[0].dur += 48
    snap(t, "Sponsor integration v2: longer product shot", "jordan")
    named(t, "sponsor VO")[0].meta["audio_gain_db"] = 2
    v3 = snap(t, "Sponsor integration v3", "jordan")

    # 8. sponsor approves v3, then the editor changes the integration
    r.approve(v3, "Approved for publish", reviewer="sponsor")
    named(t, "sponsor read A-roll")[0].dur -= 36
    snap(t, "Shorten sponsor read", "jordan")

    # deliberate conflict on main: editor and sound both change the same dialog clip
    r.switch("main")
    r.create_branch("editor-fix")
    r.create_branch("sound-fix")
    t = on("editor-fix")
    named(t, "verdict VO 2")[0].dur -= 24
    snap(t, "Tighten verdict VO", "jordan")
    t = on("sound-fix")
    named(t, "verdict VO 2")[0].dur += 12
    snap(t, "Extend verdict VO for breath", "priya")
    r.switch("main")
    r.merge("editor-fix", author="jordan")
    print(f"seeded {root}")
    print("merge sound-fix into main to see the deliberate conflict (in the app, or cutline merge sound-fix)")


if __name__ == "__main__":
    main()
