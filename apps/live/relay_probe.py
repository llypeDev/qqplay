"""Decide whether the video of a browser recording can be relayed as it is.

The relay publishes to the ingest server as an encoder would, and the ingest
server repackages whatever H.264 an encoder sends. So the question here is not
whether the browser's video equals what libx264 would have made of it, but
whether a player takes it as it is: H.264 in 8-bit 4:2:0, no taller or wider
than the stream was asked to be, no frame reordering, and keyframes that keep
coming (the HLS segments are cut there). The cadence and the exact bit rate
are the browser's own, as they are an encoder's.

What browsers send, measured on Chrome 158 for Windows (``video/webm;
codecs=h264``, the type the control room asks for first):

- Matroska with Annex B packets and no CodecPrivate; ffmpeg reads the
  parameter sets from the first keyframe.
- Baseline from a hardware encoder and Constrained Baseline from the software
  one; level 3.1 or 3.2 at 720p and 4.0 or 4.2 at 1080p.
- Timestamps in milliseconds with the camera's jitter, not a fixed cadence.
- A keyframe on the first frame 2000 ms after the previous one, so 60 or 61
  frames apart. A hardware encoder stops for a while right after its first
  frames (from one to five seconds in our recordings), so its first two
  keyframes can be that far apart, with only a handful of frames in between.
- A new SPS in the same track when the picture changes size (a shared window
  being resized); the relay's copy carries it on (see ``relay.command``).

Chrome's MP4, like Safari's, is the other H.264 framing: length-prefixed
packets, with the parameter sets in the container. It also arrives a fragment
at a time, two seconds, which is why the control room asks for Matroska first.

``assess`` is asked again as chunks arrive, until the start of the recording
says enough: copy, encode, or not known yet.
"""

import json
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from subprocess import TimeoutExpired, run as run_probe
from typing import NamedTuple

PROBE_SECONDS = 3
PROBE_OUTPUT_BYTES = 256 * 1024

#: Packets read from the sample; ten seconds of 30 fps, more than a sample holds.
MAX_PACKETS = 300
#: Frames decoded once the packets look right: a group of pictures and the
#: keyframe after it. Decoding is what costs, so it is done once and bounded.
DECODED_PACKETS = 62

#: Anything a browser plays without being asked twice.
PROFILES = frozenset({"Constrained Baseline", "Baseline", "Main", "High"})
PIX_FMTS = frozenset({"yuv420p", "yuvj420p"})
#: 1080p at 60 fps. A stream that declares more is not what was asked for.
MAX_LEVEL = 42
#: Seconds between keyframes, not counting the longest stretch without any
#: frame in between (the pause of a hardware encoder that is starting, see
#: above: nothing was left out, there was nothing to send). The control room
#: asks for two seconds; a browser that ignores the request and sends a
#: keyframe every 100 frames stays under this too.
MAX_KEYFRAME_GAP = Fraction(9, 2)
#: Over the nominal maximum, as for a copied rendition (media.pipeline).
BITRATE_HEADROOM = Fraction(8, 5)
#: The largest picture ffprobe is allowed to look at (4096 x 2304).
MAX_PIXELS = 4096 * 2304

EBML = b"\x1a\x45\xdf\xa3"
CLUSTER = b"\x1f\x43\xb6\x75"

#: How the other video codecs are named in the header of a Matroska or an MP4
#: recording.
OTHER_CODECS = (
    (b"V_VP8", "vp8"), (b"V_VP9", "vp9"), (b"V_AV1", "av1"), (b"V_MPEGH/ISO/HEVC", "hevc"),
    (b"vp08", "vp8"), (b"vp09", "vp9"), (b"av01", "av1"), (b"hvc1", "hevc"), (b"hev1", "hevc"),
)
HEADER_BYTES = 8192

#: What ``assess`` can say: True copies, False encodes, None needs more chunks.
COPY, ENCODE, WAIT = True, False, None


class Verdict(NamedTuple):
    copy: bool | None
    #: What stood in the way of a copy; empty when nothing did.
    why: str = ""
    #: The packets are Annex B, with their parameter sets among the frames
    #: (Chrome's Matroska), rather than length-prefixed with the parameter
    #: sets in the container (MP4). The relay treats the two differently.
    annex_b: bool = False


@dataclass(frozen=True)
class VideoPreset:
    width: int
    height: int
    bitrate_kbps: int
    maxrate_kbps: int
    sample_bytes: int


HD = VideoPreset(1280, 720, 2500, 2800, 4 * 1024 * 1024)
FULL_HD = VideoPreset(1920, 1080, 4500, 5000, 8 * 1024 * 1024)


def other_codec(sample: bytes) -> str:
    """The video codec a recording's header names when it is not H.264.

    Firefox records VP8: there is nothing to copy, and the header in the first
    chunk says so. No need to hold the stream back for seconds to find out.
    Empty when the header names H.264, or nothing this knows.
    """
    for boundary in (CLUSTER, b"moof"):
        end = sample.find(boundary, 0, HEADER_BYTES)
        if end >= 0:
            break
    header = sample[:end if end >= 0 else HEADER_BYTES]
    for marker, name in OTHER_CODECS:
        if marker in header:
            return name
    return ""


def usable_prefix(sample: bytes) -> bytes:
    """The part of a recording still being written that a demuxer reads cleanly.

    A recording cut where a chunk happens to end stops inside a block or a
    fragment, and the demuxer reports it as damage. Cut at the start of its
    last Matroska cluster, or after its last whole MP4 fragment, nothing is
    left half-read. Empty while there is not one whole cluster or fragment.
    """
    if sample.startswith(EBML):
        first = sample.find(CLUSTER)
        last = sample.rfind(CLUSTER)
        return sample[:last] if last > first >= 0 else b""
    if sample[4:8] == b"ftyp":
        return sample[:_fragments_end(sample)]
    return b""


def _fragments_end(sample: bytes) -> int:
    """Where the last whole ``moof`` + ``mdat`` pair of a fragmented MP4 ends."""
    position = end = 0
    fragment = False
    while position + 8 <= len(sample):
        size = int.from_bytes(sample[position:position + 4], "big")
        kind = sample[position + 4:position + 8]
        if size == 1:
            if position + 16 > len(sample):
                break
            size = int.from_bytes(sample[position + 8:position + 16], "big")
        if size < 8 or position + size > len(sample):
            break
        position += size
        if kind == b"moof":
            fragment = True
        elif kind == b"mdat" and fragment:
            end, fragment = position, False
    return end


def _ffprobe(ffprobe: str, sample: bytes, packets: int, entries: str) -> dict:
    """ffprobe's JSON for the sample, or ``{}`` when it had anything to complain about."""
    # File-backed stdio keeps pipe backpressure from delaying the timeout
    # on Windows and lets us bound how much probe output we load.
    with (
        tempfile.TemporaryFile() as source,
        tempfile.TemporaryFile() as output,
        tempfile.TemporaryFile() as errors,
    ):
        source.write(sample)
        source.seek(0)
        result = run_probe(
            [
                ffprobe, "-v", "error", "-protocol_whitelist", "pipe",
                "-max_alloc", "16777216", "-threads", "1", "-max_pixels", str(MAX_PIXELS),
                # The whole sample may be read to find the picture: Chrome's MP4
                # fragments carry two seconds of sound before their video.
                "-analyzeduration", "5000000", "-probesize", str(max(len(sample), 32)),
                "-select_streams", "v", "-read_intervals", f"%+#{packets}",
                "-show_entries", entries, "-of", "json=c=1", "pipe:0",
            ],
            stdin=source, stdout=output, stderr=errors, timeout=PROBE_SECONDS,
        )
        errors.seek(0)
        if result.returncode or errors.read(1):
            return {}
        output.seek(0)
        metadata = output.read(PROBE_OUTPUT_BYTES + 1)
    return json.loads(metadata) if len(metadata) <= PROBE_OUTPUT_BYTES else {}


def assess(ffprobe: str, sample: bytes, preset: VideoPreset = HD) -> Verdict:
    """What to do with the video, from the start of a recording: ``COPY``,
    ``ENCODE`` or ``WAIT``. ``sample`` must end where the container can end
    (``usable_prefix``, or a recording that is over).
    """
    try:
        info = _ffprobe(
            ffprobe, sample, MAX_PACKETS,
            "format=format_name:stream=codec_name,profile,level,pix_fmt,width,height,"
            "sample_aspect_ratio,has_b_frames,extradata_size,is_avc,time_base:"
            "stream_side_data=side_data_type:packet=pts,dts,size,flags:packet_side_data=side_data_type",
        )
        if not info:
            return Verdict(ENCODE, "unreadable")
        verdict, why, decoded = _packets(info, preset)
        if verdict is not COPY:
            return Verdict(verdict, why)
        frames = _ffprobe(
            ffprobe, sample, decoded,
            "packet=pts,flags:frame=pts,key_frame,pix_fmt,width,height,pict_type,"
            "sample_aspect_ratio,interlaced_frame,repeat_pict:frame_side_data=side_data_type",
        )
        if not frames:
            return Verdict(ENCODE, "undecodable")
        stream = info["streams"][0]
        why = _frames(frames, stream)
        if why:
            return Verdict(ENCODE, why)
        # Only on ffprobe's word that there are start codes: taking
        # length-prefixed packets for Annex B would lose most of them.
        return Verdict(COPY, "", stream.get("is_avc") == "false")
    except TimeoutExpired:
        return Verdict(ENCODE, "probe-timeout")
    except (OSError, KeyError, IndexError, TypeError, ValueError, ZeroDivisionError):
        return Verdict(ENCODE, "unreadable")


def can_copy(ffprobe: str, sample: bytes, preset: VideoPreset = HD) -> bool:
    """Whether a whole recording, or a clean prefix of one, can be copied."""
    return assess(ffprobe, sample, preset).copy is COPY


def _square(ratio) -> bool:
    return ratio in (None, "1:1", "0:1", "N/A")


def _packets(info: dict, preset: VideoPreset) -> tuple[bool | None, str, int]:
    """Judge the stream and its packets: (verdict, why, packets to decode)."""
    if info["format"]["format_name"] not in ("matroska,webm", "mov,mp4,m4a,3gp,3g2,mj2"):
        return ENCODE, "container", 0
    streams = info.get("streams") or []
    if not streams:
        # No picture among the first chunks: audio only, or not started yet.
        return WAIT, "no-video", 0
    if len(streams) != 1:
        return ENCODE, "streams", 0
    stream = streams[0]
    codec = stream.get("codec_name")
    if codec != "h264":
        return ENCODE, f"codec:{codec}", 0
    if stream.get("profile") not in PROFILES:
        return ENCODE, f"profile:{stream.get('profile')}", 0
    if stream.get("pix_fmt") not in PIX_FMTS:
        return ENCODE, f"pixels:{stream.get('pix_fmt')}", 0
    if not 0 < int(stream.get("level") or 0) <= MAX_LEVEL:
        return ENCODE, f"level:{stream.get('level')}", 0
    width, height = int(stream.get("width") or 0), int(stream.get("height") or 0)
    if not (0 < width <= preset.width and 0 < height <= preset.height) or width % 2 or height % 2:
        return ENCODE, f"size:{width}x{height}", 0
    if stream.get("has_b_frames") != 0:
        return ENCODE, "reordering", 0
    if not _square(stream.get("sample_aspect_ratio")):
        return ENCODE, "aspect", 0
    if stream.get("side_data_list"):
        return ENCODE, "side-data", 0
    if int(stream.get("extradata_size") or 0) <= 0:
        return ENCODE, "no-parameter-sets", 0
    time_base = Fraction(stream["time_base"])
    if time_base <= 0:
        return ENCODE, "time-base", 0

    packets = info.get("packets") or []
    if not packets:
        return WAIT, "no-frames", 0
    first = packets[0]["pts"]
    previous = first - 1
    keyframes = []
    elapsed = before = pause = Fraction(0)
    for index, packet in enumerate(packets):
        pts, size = packet["pts"], int(packet["size"])
        flags = str(packet["flags"]).strip("_")
        if flags not in ("", "K") or size <= 0 or packet.get("side_data_list"):
            return ENCODE, "damaged", 0
        if pts <= previous:
            return ENCODE, "timestamps", 0
        # Packets read while the stream was being identified carry no dts.
        if packet.get("dts", pts) != pts:
            return ENCODE, "reordering", 0
        previous = pts
        elapsed = (pts - first) * time_base
        # The longest stretch without a frame since the last keyframe.
        pause = max(pause, elapsed - before)
        before = elapsed
        if flags == "K":
            if not keyframes and index:
                return ENCODE, "no-leading-keyframe", 0
            if keyframes and elapsed - keyframes[-1][1] - pause > MAX_KEYFRAME_GAP:
                return ENCODE, "keyframes", 0
            keyframes.append((index, elapsed))
            pause = Fraction(0)
        elif not keyframes:
            return ENCODE, "no-leading-keyframe", 0
    if elapsed - keyframes[-1][1] - pause > MAX_KEYFRAME_GAP:
        return ENCODE, "keyframes", 0
    if len(keyframes) < 2:
        return WAIT, "one-keyframe", 0
    # The packets from the first keyframe up to the last one seen, so the sum
    # starts and ends on a keyframe and neither end weighs more than the other.
    last_index, last_time = keyframes[-1]
    span_bits = sum(int(packet["size"]) for packet in packets[:last_index]) * 8
    if span_bits > preset.maxrate_kbps * 1000 * BITRATE_HEADROOM * last_time:
        return ENCODE, "bitrate", 0
    return COPY, "", min(len(packets), max(DECODED_PACKETS, keyframes[1][0] + 2))


def _frames(info: dict, stream: dict) -> str:
    """What is wrong with the decoded start of the video; empty when nothing is."""
    records = info["packets_and_frames"]
    packets = [record for record in records if record["type"] == "packet"]
    frames = [record for record in records if record["type"] == "frame"]
    if not frames or len(frames) != len(packets):
        return "undecodable"
    for packet, frame in zip(packets, frames):
        keyframe = frame["key_frame"]
        if packet["pts"] != frame["pts"]:
            return "reordering"
        if keyframe not in (0, 1) or str(packet["flags"]).strip("_") != ("K" if keyframe else ""):
            return "keyframe-flags"
        if frame["pict_type"] not in ("I", "P") or (keyframe and frame["pict_type"] != "I"):
            return "reordering"
        if (frame["width"], frame["height"]) != (stream["width"], stream["height"]):
            return "size-changes"
        if frame["pix_fmt"] not in PIX_FMTS:
            return f"pixels:{frame['pix_fmt']}"
        if frame.get("interlaced_frame") or frame.get("repeat_pict"):
            return "interlaced"
        if not _square(frame.get("sample_aspect_ratio")):
            return "aspect"
        if any(side.get("side_data_type") == "Display Matrix" for side in frame.get("side_data_list", ())):
            return "rotated"
    return ""
