"""Verify the start of a browser recording against the relay's FLV limits."""

import json
import tempfile
from dataclasses import dataclass
from fractions import Fraction
from subprocess import TimeoutExpired, run as run_probe

PROBE_SECONDS = 2
PROBE_OUTPUT_BYTES = 128 * 1024
FPS = 30
GOP_FRAMES = 60


@dataclass(frozen=True)
class VideoPreset:
    width: int
    height: int
    level: int
    bitrate_kbps: int
    maxrate_kbps: int
    sample_bytes: int


HD = VideoPreset(1280, 720, 31, 2500, 2800, 2 * 1024 * 1024)
FULL_HD = VideoPreset(1920, 1080, 41, 4500, 5000, 4 * 1024 * 1024)

# Two reference GOPs plus the following keyframe. Stop before the end of
# a live prefix, which may end partway through a container element.
PROBE_PACKETS = 2 * GOP_FRAMES + 1


def can_copy(ffprobe: str, sample: bytes, preset: VideoPreset = HD) -> bool:
    try:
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
                    "-max_alloc", "16777216", "-threads", "1",
                    # Decoders may allocate macroblock-aligned frames (1088 for 1080).
                    "-max_pixels", str(preset.width * ((preset.height + 15) // 16 * 16)),
                    "-analyzeduration", "1000000", "-probesize", str(preset.sample_bytes),
                    "-select_streams", "v", "-read_intervals", f"%+#{PROBE_PACKETS}",
                    "-show_entries",
                    "format=format_name:"
                    "stream=codec_name,profile,level,pix_fmt,width,height,sample_aspect_ratio,"
                    "has_b_frames,extradata_size,is_avc,nal_length_size,time_base,bit_rate:"
                    "stream_side_data=side_data_type:packet=pts,dts,size,flags:"
                    "packet_side_data=side_data_type:"
                    "frame=pts,key_frame,pix_fmt,width,height,pict_type,sample_aspect_ratio,"
                    "interlaced_frame,repeat_pict:frame_side_data=side_data_type",
                    "-of", "json", "pipe:0",
                ],
                stdin=source, stdout=output, stderr=errors, timeout=PROBE_SECONDS,
            )
            errors.seek(0)
            if result.returncode or errors.read(1):
                return False
            output.seek(0)
            metadata = output.read(PROBE_OUTPUT_BYTES + 1)
        return len(metadata) <= PROBE_OUTPUT_BYTES and _compatible(json.loads(metadata), preset)
    except (OSError, TimeoutExpired, KeyError, TypeError, ValueError, ZeroDivisionError):
        return False


def _compatible(info: dict, preset: VideoPreset) -> bool:
    if info["format"]["format_name"] not in ("matroska,webm", "mov,mp4,m4a,3gp,3g2,mj2"):
        return False
    streams = info["streams"]
    if len(streams) != 1:
        return False
    stream = streams[0]
    width, height = stream["width"], stream["height"]
    max_bitrate = preset.maxrate_kbps * 1000
    if (
        stream["codec_name"] != "h264" or stream["profile"] != "Main"
        or not 0 < stream["level"] <= preset.level or stream["has_b_frames"] != 0
        or stream["pix_fmt"] != "yuv420p" or stream["sample_aspect_ratio"] != "1:1"
        or not (0 < width <= preset.width and 0 < height <= preset.height) or width % 2 or height % 2
        or stream["is_avc"] != "true" or int(stream["nal_length_size"]) != 4
        or stream["extradata_size"] <= 0
        or (("bit_rate" in stream) and not 0 < int(stream["bit_rate"]) <= max_bitrate)
        or stream.get("side_data_list")
    ):
        return False
    time_base = Fraction(stream["time_base"])
    if time_base <= 0:
        return False

    records = info["packets_and_frames"]
    packets = [record for record in records if record["type"] == "packet"]
    frames = [record for record in records if record["type"] == "frame"]
    if not GOP_FRAMES < len(packets) <= PROBE_PACKETS or len(frames) != len(packets):
        return False

    first_pts = packets[0]["pts"]
    previous_pts = first_pts - 1
    keyframes = []
    total_bits = gop_bits = 0
    for index, (packet, frame) in enumerate(zip(packets, frames)):
        pts, size = packet["pts"], int(packet["size"])
        keyframe = frame["key_frame"]
        elapsed = (pts - first_pts) * time_base
        if (
            pts <= previous_pts or pts != packet["dts"] or pts != frame["pts"] or size <= 0
            or abs(elapsed - Fraction(index, FPS)) > Fraction(2, 1000)
            or keyframe not in (0, 1) or str(packet["flags"]).strip("_") != ("K" if keyframe else "")
            or packet.get("side_data_list")
            or frame["pict_type"] not in ("I", "P") or (keyframe and frame["pict_type"] != "I")
            or frame["width"] != width or frame["height"] != height or frame["pix_fmt"] != "yuv420p"
            or frame["interlaced_frame"] != 0 or frame["repeat_pict"] != 0
            or frame["sample_aspect_ratio"] != "1:1"
            or any(side["side_data_type"] == "Display Matrix" for side in frame.get("side_data_list", ()))
        ):
            return False
        if keyframe:
            if keyframes:
                previous_index, previous_time = keyframes[-1]
                if index - previous_index > GOP_FRAMES or gop_bits > max_bitrate * (elapsed - previous_time):
                    return False
            elif index != 0:
                return False
            keyframes.append((index, elapsed))
            gop_bits = 0
        elif not keyframes or index - keyframes[-1][0] >= GOP_FRAMES:
            return False
        previous_pts = pts
        total_bits += size * 8
        gop_bits += size * 8

    # Live Matroska often has no declared video bitrate. Use video packet
    # bytes over the observed time, independent of audio and container overhead.
    return len(keyframes) >= 2 and total_bits <= max_bitrate * (elapsed + Fraction(1, FPS))
