"""Streaming from a browser: MediaRecorder chunks in, RTMP out.

The control room's script records the camera or the screen with MediaRecorder
and posts one chunk a second (see ``views.cast_chunk``), each saved as
``<n>.chunk`` in the session's folder. This process feeds those chunks, in
order, to ffmpeg, which publishes to the ingest server with the live's stream
key. The audio is always encoded as AAC. The video is copied when the browser
already sends H.264 that players take as it is (Chrome and Edge do; see
``relay_probe``), which costs the server next to nothing. Otherwise it is
encoded with libx264, a keyframe every two seconds, which keeps a core busy.

One relay per browser session, started detached from the web process::

    python -m apps.live.relay spawn --dir <session folder> --target <rtmp url>

It stops when the browser says so (an ``end`` file), when no chunk arrives for
a while (the tab was closed), or when ffmpeg gives up. ``status.json`` in the
folder tells the web process how it is doing, whether the video is copied or
encoded and what stood in the way of a copy; ``ffmpeg.log`` keeps ffmpeg's
own words. Kept free of Django, like ``apps.media.pipeline``.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from pathlib import Path

from . import relay_probe

#: The stream key travels in the RTMP address (``rtmp://host/live/<playback>?key=<key>``),
#: and ffmpeg prints that address in its log and its errors: whatever is written down
#: from here (a log, a status, an exception) goes through ``redact`` first.
RTMP_ADDRESS = re.compile(r"""rtmps?://[^\s"'<>]+""")
#: A status older than this belongs to a relay that is gone (after a reboot, a
#: crash, a kill): a live relay writes at least every HEARTBEAT_SECONDS.
STALE_SECONDS = 60
#: The status is written at least this often while the relay lives, whatever the
#: pace of the chunks (a browser on a poor uplink may post one every 14 seconds,
#: and a relay that takes them is alive). Every few chunks is not enough for that.
HEARTBEAT_SECONDS = 10
POLL_SECONDS = 0.05
#: Waiting for the first chunk after the session was opened.
FIRST_CHUNK_SECONDS = 30
#: No chunk for this long: the browser is gone.
IDLE_SECONDS = 15
#: A chunk lost on the way is skipped after this long rather than stalling the
#: stream for good.
GAP_SECONDS = 4
#: The first chunks of an H.264 recording are held back until they say whether
#: the video can be copied, which takes two keyframes: three or four chunks
#: when all goes well, and up to these many when a hardware encoder pauses
#: after its first frames. Another codec is encoded from the first chunk on.
PROBE_CHUNKS = 8
PROBE_WAIT_SECONDS = 8.0
STATUS = "status.json"


def command(ffmpeg: str, target: str, *, copy_video: bool = False, annex_b: bool = False,
            preset=relay_probe.HD) -> list[str]:
    if copy_video:
        video = ["-c:v", "copy"]
        if annex_b:
            # Chrome writes a new SPS into the same track when the picture
            # changes size (a shared window being resized). The ingest server
            # drops the parameter sets it finds among the frames and puts
            # those of the stream's header before every keyframe, so the
            # header has to follow the picture: extract_extradata hands each
            # keyframe's parameter sets to the FLV muxer, which writes a new
            # header when they change. It reads start codes only, so it must
            # be kept away from length-prefixed packets.
            video += ["-bsf:v", "extract_extradata"]
    else:
        video = [
            "-vf", f"fps=30,scale=w='min(iw,{preset.width})':h='min(ih,{preset.height})':"
                   "force_original_aspect_ratio=decrease:force_divisible_by=2",
            "-c:v", "libx264", "-preset", "veryfast", "-tune", "zerolatency",
            "-profile:v", "main", "-pix_fmt", "yuv420p",
            "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
            "-b:v", f"{preset.bitrate_kbps}k", "-maxrate", f"{preset.maxrate_kbps}k",
            "-bufsize", f"{preset.bitrate_kbps * 2}k",
        ]
    return [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
        "-fflags", "+genpts+discardcorrupt",
        "-analyzeduration", "2000000", "-probesize", "2000000",
        "-i", "pipe:0",
        "-map", "0:v:0?", "-map", "0:a:0?",
        *video,
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-f", "flv", target,
    ]


class RelayStartError(Exception):
    """The relay process did not start. Its text names the kind of failure only:
    the command that failed holds the stream key."""


def redact(text: str) -> str:
    """The text with every RTMP address taken out, and so every stream key."""
    return RTMP_ADDRESS.sub("rtmp://[redigido]", text)


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None


def is_alive(status: dict, now: float | None = None) -> bool:
    """Whether the relay that wrote this status may still be running: it has not
    stopped or failed, its last word is recent, and (where the host can tell) its
    process exists. A status from a relay that died keeps saying "running"."""
    if status.get("state") not in ("starting", "running"):
        return False
    at = status.get("at")
    if isinstance(at, bool) or not isinstance(at, (int, float)):
        return False
    if (time.time() if now is None else now) - at > STALE_SECONDS:
        return False
    pid = status.get("pid")
    if isinstance(pid, int) and pid > 0 and os.name != "nt":
        # On Windows os.kill(pid, 0) would end the process: there the age is all there is.
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            pass  # it exists, and belongs to someone else
    return True


def read_status(folder: Path) -> dict:
    try:
        return json.loads((Path(folder) / STATUS).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_status(folder: Path, state: str, **extra) -> None:
    folder = Path(folder)
    if isinstance(extra.get("error"), str):
        extra["error"] = redact(extra["error"])
    payload = {"state": state, "at": time.time(), **extra}
    temporary = folder / f".{STATUS}.tmp"
    temporary.write_text(json.dumps(payload), encoding="utf-8")
    temporary.replace(folder / STATUS)


def _sequence(path: Path) -> int:
    try:
        return int(path.stem)
    except ValueError:
        return -1


def _next_waiting(folder: Path, expected: int):
    later = [n for n in (_sequence(p) for p in folder.glob("*.chunk")) if n > expected]
    return min(later) if later else None


def _startup_sample(folder: Path, preset=relay_probe.HD) -> tuple[deque[bytes], relay_probe.Verdict]:
    """Hold back the first chunks until they say whether the video can be
    copied: (the chunks, the verdict). A verdict that is not a copy says why.

    The exact bytes that were looked at are kept for the main loop to send.
    """
    encode = relay_probe.ENCODE
    pending = deque()
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return pending, relay_probe.Verdict(encode, "no-ffprobe")

    deadline = time.monotonic() + PROBE_WAIT_SECONDS
    remaining = preset.sample_bytes
    assessed = 0
    why = "no-video"
    ended = False
    # Each posted file is one recorder timeslice. Keep a contiguous prefix
    # only, and let the main loop handle gaps and wait for subsequent chunks.
    while len(pending) < PROBE_CHUNKS and remaining and time.monotonic() < deadline:
        chunk = folder / f"{len(pending):08d}.chunk"
        try:
            with chunk.open("rb") as source:
                size = os.fstat(source.fileno()).st_size
                if size > remaining:
                    break
                data = source.read(size)
        except FileNotFoundError:
            if _next_waiting(folder, len(pending)) is not None:
                return pending, relay_probe.Verdict(encode, "lost-chunk")
            if (folder / "end").exists() and not chunk.exists():
                ended = True
                break
            time.sleep(POLL_SECONDS)
            continue
        except PermissionError:
            if os.name == "nt":
                # Windows refuses to open a chunk the web process is renaming into
                # place for a moment: wait for it, as for a chunk not yet there.
                time.sleep(POLL_SECONDS)
                continue
            return pending, relay_probe.Verdict(encode, "unreadable")
        except OSError:
            return pending, relay_probe.Verdict(encode, "unreadable")
        pending.append(data)
        remaining -= len(data)
        sample = b"".join(pending)
        codec = relay_probe.other_codec(sample)
        if codec:
            return pending, relay_probe.Verdict(encode, f"codec:{codec}")
        # Asked again only when another whole cluster or fragment has come in.
        usable = relay_probe.usable_prefix(sample)
        if len(usable) > assessed:
            assessed = len(usable)
            verdict = relay_probe.assess(ffprobe, usable, preset)
            if verdict.copy is not relay_probe.WAIT:
                return pending, verdict
            why = verdict.why

    if ended and pending:
        # A recording that is already over is whole: there is nothing to trim.
        verdict = relay_probe.assess(ffprobe, b"".join(pending), preset)
        if verdict.copy is relay_probe.COPY:
            return pending, verdict
        why = verdict.why
    return pending, relay_probe.Verdict(encode, why)


def _log_tail(folder: Path) -> str:
    try:
        lines = (folder / "ffmpeg.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()
    except OSError:
        return ""
    return " / ".join(lines[-3:])[-300:]


def _read_chunk(chunk: Path) -> bytes:
    """The bytes of a chunk. On Windows a chunk the web process is renaming into
    place cannot be opened for a moment (PermissionError): the read waits for it
    rather than ending the stream. Elsewhere a refused read is an error."""
    if os.name != "nt":
        return chunk.read_bytes()
    for _attempt in range(100):
        try:
            return chunk.read_bytes()
        except PermissionError:
            time.sleep(POLL_SECONDS)
    return chunk.read_bytes()


def _copy_redacted(source, sink) -> None:
    """ffmpeg's own words, into the log, with the addresses it prints taken out."""
    for line in iter(source.readline, b""):
        sink.write(redact(line.decode("utf-8", "replace")).encode("utf-8"))
        sink.flush()


def run(folder: Path, target: str, preset=relay_probe.HD) -> int:
    folder = Path(folder)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        write_status(folder, "failed", reason="unavailable", error="ffmpeg is not installed")
        return 1
    with (folder / "ffmpeg.log").open("ab") as log:
        write_status(folder, "running", pid=os.getpid(), fed=0)
        process = None
        reader = None
        pending = deque()
        video = why = ""
        expected = 0
        progress = beat = time.monotonic()  # beat: when the status was last written
        gap_since = None
        reason = "stopped"
        try:
            while True:
                chunk = folder / f"{expected:08d}.chunk"
                if pending or chunk.exists():
                    if process is None:
                        verdict = relay_probe.Verdict(relay_probe.ENCODE, "lost-chunk")
                        if expected == 0:
                            pending, verdict = _startup_sample(folder, preset)
                        copy_video = verdict.copy is relay_probe.COPY
                        video, why = ("copy" if copy_video else "encode"), verdict.why
                        write_status(folder, "running", pid=os.getpid(), fed=0, video=video, why=why)
                        process = subprocess.Popen(
                            command(ffmpeg, target, copy_video=copy_video, annex_b=verdict.annex_b,
                                    preset=preset),
                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                        )
                        # ffmpeg writes the stream key into its log: its words go through the redaction.
                        reader = threading.Thread(target=_copy_redacted, args=(process.stderr, log), daemon=True)
                        reader.start()
                    data = pending.popleft() if pending else _read_chunk(chunk)
                    chunk.unlink(missing_ok=True)
                    try:
                        process.stdin.write(data)
                        process.stdin.flush()
                    except OSError:
                        reason = "failed"
                        break
                    expected += 1
                    progress = time.monotonic()
                    gap_since = None
                    if expected % 5 == 1 or progress - beat >= HEARTBEAT_SECONDS:
                        write_status(folder, "running", pid=os.getpid(), fed=expected, video=video, why=why)
                        beat = time.monotonic()
                    continue
                if process is not None and process.poll() is not None:
                    reason = "failed"
                    break
                waiting = _next_waiting(folder, expected)
                if waiting is None and (folder / "end").exists():
                    break
                if waiting is not None:
                    gap_since = gap_since or time.monotonic()
                    if time.monotonic() - gap_since > GAP_SECONDS:
                        expected, gap_since = waiting, None
                        continue
                limit = FIRST_CHUNK_SECONDS if expected == 0 else IDLE_SECONDS
                if time.monotonic() - progress > limit:
                    reason = "idle"
                    break
                # Waiting for the next chunk is still living: the status says so.
                if time.monotonic() - beat >= HEARTBEAT_SECONDS:
                    write_status(folder, "running", pid=os.getpid(), fed=expected, video=video, why=why)
                    beat = time.monotonic()
                time.sleep(POLL_SECONDS)
        finally:
            if process is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                if reader is not None:
                    reader.join(timeout=10)  # its last words reach the log before the status says so
            for leftover in folder.glob("*.chunk"):
                leftover.unlink(missing_ok=True)
            if reason == "failed":
                write_status(folder, "failed", reason=reason, fed=expected, video=video, why=why,
                             error=_log_tail(folder))
            else:
                write_status(folder, "stopped", reason=reason, fed=expected, video=video, why=why)
    return 0 if reason != "failed" else 1


def spawn(folder: Path, target: str, preset=relay_probe.HD) -> None:
    """Run the relay detached: the caller returns at once and the relay does
    not become a zombie of the web process when it ends (double fork)."""
    if not hasattr(os, "fork"):  # pragma: no cover - not a Linux host
        subprocess.Popen([sys.executable, "-m", "apps.live.relay", "run", "--dir", str(folder),
                          "--target", target, "--height", str(preset.height)], start_new_session=True)
        return
    child = os.fork()
    if child:
        os.waitpid(child, 0)
        return
    os.setsid()
    if os.fork():
        os._exit(0)
    devnull = os.open(os.devnull, os.O_RDWR)
    for stream in (0, 1, 2):
        os.dup2(devnull, stream)
    try:
        code = run(folder, target, preset)
    except Exception as exc:  # noqa: BLE001 - the web process reads the status
        write_status(folder, "failed", reason="failed", error=f"{type(exc).__name__}: {exc}"[:300])
        code = 1
    os._exit(code)


def start(folder: Path, target: str, cwd: Path, *, height: int = 720) -> None:
    """Start a detached relay from the web process. A failure raises RelayStartError,
    whose text says only what kind of failure it was: the command holds the key."""
    write_status(folder, "starting")
    try:
        subprocess.run(
            [sys.executable, "-m", "apps.live.relay", "spawn", "--dir", str(folder),
             "--target", target, "--height", str(height)],
            cwd=str(cwd),
            check=True,
            timeout=15,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RelayStartError(f"the relay did not start ({type(exc).__name__})") from None


def cleanup(root: Path, max_age_seconds: int) -> int:
    """Remove finished or abandoned session folders."""
    root = Path(root)
    removed = 0
    if not root.is_dir():
        return 0
    now = time.time()
    for live_dir in root.iterdir():
        if not live_dir.is_dir():
            continue
        for session in live_dir.iterdir():
            if not session.is_dir():
                continue
            status = read_status(session)
            age = now - session.stat().st_mtime
            # A relay that stopped, failed, or died without a word (a reboot, a kill)
            finished = status.get("state") in ("stopped", "failed") or not is_alive(status, now)
            if age > max_age_seconds and (finished or age > max_age_seconds * 24):
                shutil.rmtree(session, ignore_errors=True)
                removed += 1
        if not any(live_dir.iterdir()):
            live_dir.rmdir()
    return removed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("mode", choices=["spawn", "run"])
    parser.add_argument("--dir", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--height", type=int, choices=(720, 1080), default=720)
    args = parser.parse_args(argv)
    preset = relay_probe.FULL_HD if args.height == 1080 else relay_probe.HD
    if args.mode == "spawn":
        spawn(Path(args.dir), args.target, preset)
        return 0
    return run(Path(args.dir), args.target, preset)


if __name__ == "__main__":
    sys.exit(main())
