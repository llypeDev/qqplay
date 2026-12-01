"""Relay tests.

FFmpeg stands in for the browser where any H.264 will do, and writes the FLV
the ingest server would get. Whether the video is copied is decided on what a
browser really sends, so that part runs on recordings made by Chrome
(``testdata/``): no encoder setting of FFmpeg's produces their format.
"""

import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from dataclasses import replace
from decimal import Decimal
from itertools import accumulate
from pathlib import Path
from unittest import mock

from . import relay, relay_probe
from .relay_probe import COPY, ENCODE, WAIT, Verdict

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
TESTDATA = Path(__file__).parent / "testdata"

#: Chrome's recordings and the size of each piece it posted, in order.
CHROME_HARDWARE = ("chrome158-hardware.mkv", (1, 46796, 40167, 45684, 41355, 43204, 26115))
CHROME_SOFTWARE = ("chrome158-software.mkv", (21282, 23449, 26443, 22928, 26784, 23149, 24493))
CHROME_RESIZE = ("chrome158-resize.mkv", (38503, 34275, 39789, 33180, 32082, 22801, 25823, 21910))


class RelayCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.root)))

    @staticmethod
    def ffmpeg(*args):
        subprocess.run([FFMPEG, "-v", "error", "-y", *args], check=True, capture_output=True, timeout=120)

    @classmethod
    def record(cls, target, *, size="640x360", fps=30, gop=60, profile="main", level="3.1", bitrate="2500k",
               seconds=6, pix_fmt="yuv420p", extra=()):
        cls.ffmpeg(
            "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=sample_rate=48000:duration={seconds}",
            "-c:v", "libx264", "-threads:v", "2", "-preset", "veryfast", "-tune", "zerolatency",
            "-profile:v", profile, "-level:v", level, "-pix_fmt", pix_fmt,
            "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
            "-b:v", bitrate, "-minrate", bitrate, "-maxrate", bitrate, "-bufsize", "5000k",
            "-x264-params", "nal-hrd=cbr", *extra,
            "-c:a", "libopus", "-live", "1", "-cluster_time_limit", "1000", str(target),
        )

    def clear(self, keep=None):
        for path in self.folder.glob("*"):
            if path != keep:
                path.unlink()

    def post(self, source, chunks):
        """Leave the recording in the session folder as the pieces a browser
        posted: that many equal ones, or pieces of the given sizes."""
        data = Path(source).read_bytes()
        if isinstance(chunks, int):
            bounds = [len(data) * seq // chunks for seq in range(chunks + 1)]
        else:
            bounds = [0, *accumulate(chunks)]
            self.assertEqual(bounds[-1], len(data))
        for seq, (start, end) in enumerate(zip(bounds, bounds[1:])):
            (self.folder / f"{seq:08d}.chunk").write_bytes(data[start:end])
        return len(bounds) - 1

    def relay(self, source, *, chunks=6, copy_video, annex_b=False, preset=relay_probe.HD):
        posted = self.post(source, chunks)
        (self.folder / "end").touch()
        output = self.folder / "out.flv"
        with mock.patch.object(relay, "command", wraps=relay.command) as command:
            self.assertEqual(relay.run(self.folder, str(output), preset), 0)
        command.assert_called_once_with(
            FFMPEG, str(output), copy_video=copy_video, annex_b=annex_b, preset=preset,
        )
        status = relay.read_status(self.folder)
        self.assertEqual((status["state"], status["fed"]), ("stopped", posted))
        # The control room is told which way the video went, and why not the cheap one.
        self.assertEqual(status["video"], "copy" if copy_video else "encode")
        self.assertEqual(bool(status["why"]), not copy_video)
        self.assertEqual(list(self.folder.glob("*.chunk")), [])
        self.assertEqual((self.folder / "ffmpeg.log").read_text(encoding="utf-8", errors="replace").count("Error"), 0)
        self.ffmpeg("-xerror", "-i", str(output), "-f", "null", "-")
        return output

    def inspect(self, path):
        result = subprocess.run(
            [
                FFPROBE, "-v", "error", "-show_data_hash", "sha256", "-show_entries",
                "stream=codec_name,codec_type,profile,width,height,sample_rate,channels,extradata_hash:"
                "packet=codec_type,pts_time,dts_time,flags,data_hash", "-of", "json", str(path),
            ],
            check=True, capture_output=True, timeout=30,
        )
        info = json.loads(result.stdout)
        video, audio = sorted(info["streams"], key=lambda stream: stream["codec_type"], reverse=True)
        packets = [packet for packet in info["packets"] if packet["codec_type"] == "video"]
        return video, audio, packets

    def assert_aac(self, audio):
        self.assertEqual((audio["codec_name"], audio["sample_rate"], audio["channels"]), ("aac", "44100", 2))

    def assert_same_timing(self, packets, input_packets):
        self.assertEqual(len(packets), len(input_packets))
        self.assertEqual(
            [i for i, p in enumerate(packets) if "K" in p["flags"]],
            [i for i, p in enumerate(input_packets) if "K" in p["flags"]],
        )
        # FLV uses millisecond timestamps and may shift both tracks.
        start, input_start = Decimal(packets[0]["pts_time"]), Decimal(input_packets[0]["pts_time"])
        for pkt, input_pkt in zip(packets, input_packets):
            self.assertAlmostEqual(
                Decimal(pkt["pts_time"]) - start,
                Decimal(input_pkt["pts_time"]) - input_start,
                delta=Decimal("0.001"),
            )
            self.assertEqual(pkt["pts_time"], pkt["dts_time"])

    def assert_copy(self, source, output, *, keyframes=(0, 60, 120), count=180):
        input_video, _, input_packets = self.inspect(source)
        video, audio, packets = self.inspect(output)
        self.assertEqual(video, input_video)
        self.assert_aac(audio)
        self.assertEqual(len(packets), count)
        self.assertEqual([p["data_hash"] for p in packets], [p["data_hash"] for p in input_packets])
        self.assertEqual([i for i, p in enumerate(packets) if "K" in p["flags"]], list(keyframes))
        self.assert_same_timing(packets, input_packets)


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg and ffprobe are required")
class RelayVideoTests(RelayCase):
    """H.264 as FFmpeg writes it: length-prefixed, parameter sets in the container."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.source = cls.root / "browser.mkv"
        cls.record(cls.source, size="1280x720")

    def fragmented(self):
        source = self.folder / "browser.mp4"
        self.ffmpeg(
            "-i", str(self.source), "-c:v", "copy", "-c:a", "aac",
            "-movflags", "+frag_keyframe+delay_moov+default_base_moof", str(source),
        )
        return source

    def test_matroska_copy_preserves_every_packet_and_decoder_configuration(self):
        self.assert_copy(self.source, self.relay(self.source, copy_video=True))

    def test_fragmented_mp4_can_also_be_copied(self):
        source = self.fragmented()
        self.assert_copy(source, self.relay(source, copy_video=True))

    def test_full_hd_copy_preserves_video(self):
        source = self.folder / "full-hd.mkv"
        self.record(source, size="1920x1080", level="4.1", bitrate="4500k")
        self.assert_copy(source, self.relay(source, copy_video=True, preset=relay_probe.FULL_HD))

    def test_other_cadences_and_profiles_are_copied_as_they_are(self):
        # What an encoder may send to the ingest server, a browser may too.
        for options, keyframes, count in (
            ({"fps": 25, "gop": 50}, (0, 50, 100), 150),
            ({"profile": "high"}, (0, 60, 120), 180),
            ({"profile": "baseline", "gop": 90}, (0, 90), 180),
        ):
            with self.subTest(options=options):
                source = self.folder / "other.mkv"
                self.record(source, **options)
                self.clear(keep=source)
                self.assert_copy(source, self.relay(source, copy_video=True), keyframes=keyframes, count=count)

    def test_irregular_timestamps_are_copied_as_they_are(self):
        source = self.folder / "irregular.mkv"
        # A camera's frames do not arrive on a grid: shift one by 10 ms.
        self.ffmpeg(
            "-i", str(self.source), "-c", "copy", "-bsf:v",
            r"setts=pts=PTS+if(eq(N\,30)\,10\,0):dts=DTS+if(eq(N\,30)\,10\,0)",
            "-live", "1", str(source),
        )
        self.assert_copy(source, self.relay(source, copy_video=True))

    def test_full_hd_fallback_preserves_1080p(self):
        source = self.folder / "full-hd-b-frames.mkv"
        self.record(source, size="1920x1080", level="4.1", extra=("-bf", "2"))
        video, audio, packets = self.inspect(self.relay(source, copy_video=False, preset=relay_probe.FULL_HD))
        self.assertEqual((video["width"], video["height"], len(packets)), (1920, 1080, 180))
        self.assert_aac(audio)

    def test_full_hd_fallback_fits_large_sources_and_keeps_small_ones(self):
        for source_size, output_size in (("2560x1440", (1920, 1080)), ("640x360", (640, 360))):
            with self.subTest(source_size=source_size):
                source = self.folder / "short.mkv"
                self.record(source, size=source_size, level="5.0", seconds=1)
                self.clear(keep=source)
                video, _, _ = self.inspect(self.relay(source, copy_video=False, preset=relay_probe.FULL_HD))
                self.assertEqual((video["width"], video["height"]), output_size)

    def test_video_a_player_would_not_take_is_encoded(self):
        source = self.folder / "b-frames.mkv"
        self.record(source, extra=("-bf", "2"))
        _, _, input_packets = self.inspect(source)
        video, audio, packets = self.inspect(self.relay(source, copy_video=False))
        self.assertEqual((video["codec_name"], video["profile"]), ("h264", "Main"))
        self.assert_aac(audio)
        self.assertEqual(len(packets), 180)
        self.assertNotEqual(packets[0]["data_hash"], input_packets[0]["data_hash"])
        self.assertEqual([i for i, p in enumerate(packets) if "K" in p["flags"]], [0, 60, 120])
        self.assertEqual(relay.read_status(self.folder)["why"], "reordering")

    def test_another_codec_is_encoded(self):
        # Firefox records VP8: there is nothing to copy.
        source = self.folder / "firefox.webm"
        self.ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=4",
            "-f", "lavfi", "-i", "sine=sample_rate=48000:duration=4",
            "-c:v", "libvpx", "-deadline", "realtime", "-cpu-used", "8", "-b:v", "300k", "-g", "60",
            "-c:a", "libopus", "-live", "1", "-cluster_time_limit", "1000", str(source),
        )
        self.assertEqual(relay_probe.other_codec(source.read_bytes()[:500]), "vp8")
        self.post(source, 4)
        # Known from the first piece: the stream is not held back to find out.
        with mock.patch.object(relay_probe, "assess") as probe:
            pending, verdict = relay._startup_sample(self.folder, relay_probe.HD)
        probe.assert_not_called()
        self.assertEqual((len(pending), verdict), (1, Verdict(ENCODE, "codec:vp8")))
        self.clear(keep=source)
        video, audio, packets = self.inspect(self.relay(source, chunks=4, copy_video=False))
        self.assertEqual((video["codec_name"], video["profile"], len(packets)), ("h264", "Main", 120))
        self.assert_aac(audio)
        self.assertEqual(relay.read_status(self.folder)["why"], "codec:vp8")

    def test_probe_names_what_stands_in_the_way_of_a_copy(self):
        for options, why in (
            ({"extra": ("-bf", "2")}, "reordering"),
            ({"size": "1282x720"}, "size:1282x720"),
            ({"bitrate": "6000k", "seconds": 3}, "bitrate"),
            ({"gop": 300}, "keyframes"),
            ({"pix_fmt": "yuv422p", "profile": "high422"}, "profile:High 4:2:2"),
        ):
            with self.subTest(options=options):
                source = self.folder / "incompatible.mkv"
                self.record(source, **options)
                sample = source.read_bytes()
                self.assertEqual(relay_probe.assess(FFPROBE, sample), Verdict(ENCODE, why))
                self.assertFalse(relay_probe.can_copy(FFPROBE, sample))

    def test_length_prefixed_packets_are_not_taken_for_annex_b(self):
        # extract_extradata, meant for Chrome's packets, would lose these.
        self.assertEqual(relay_probe.assess(FFPROBE, self.source.read_bytes()), Verdict(COPY, "", annex_b=False))
        copy = relay.command("ffmpeg", "out.flv", copy_video=True)
        self.assertNotIn("-bsf:v", copy)
        self.assertIn("extract_extradata", relay.command("ffmpeg", "out.flv", copy_video=True, annex_b=True))
        self.assertNotIn("-bsf:v", relay.command("ffmpeg", "out.flv", annex_b=True))

    def test_short_recording_is_flushed_through_fallback(self):
        source = self.folder / "short.mkv"
        self.ffmpeg("-i", str(self.source), "-t", "1", "-c", "copy", str(source))
        _, audio, packets = self.inspect(self.relay(source, chunks=1, copy_video=False))
        self.assert_aac(audio)
        self.assertEqual(len(packets), 30)
        # One keyframe does not say whether more will come.
        self.assertEqual(relay.read_status(self.folder)["why"], "one-keyframe")

    def test_failed_probe_still_delivers_all_chunks(self):
        with mock.patch.object(relay_probe, "run_probe", side_effect=subprocess.TimeoutExpired(FFPROBE, 2)):
            output = self.relay(self.source, copy_video=False)
        _, audio, packets = self.inspect(output)
        self.assert_aac(audio)
        self.assertEqual(len(packets), 180)
        self.assertEqual(relay.read_status(self.folder)["why"], "probe-timeout")

    def test_fragmented_mp4_is_cut_after_its_last_whole_fragment(self):
        data = self.fragmented().read_bytes()
        # The whole file, but for the index FFmpeg leaves after the last fragment.
        whole = relay_probe.usable_prefix(data)
        self.assertTrue(data.startswith(whole))
        self.assertIn(data[len(whole) + 4:len(whole) + 8], (b"", b"mfra"))
        first = data.index(b"moof") - 4
        second = data.index(b"moof", first + 8) - 4
        # Up to the middle of the second fragment, only the first one counts.
        self.assertEqual(relay_probe.usable_prefix(data[:second + 5000]), data[:second])
        self.assertEqual(relay_probe.usable_prefix(data[:first + 100]), b"")
        self.assertEqual(relay_probe.assess(FFPROBE, data[:second]), Verdict(WAIT, "one-keyframe"))


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg and ffprobe are required")
class ChromeRecordingTests(RelayCase):
    """What Chrome's MediaRecorder sends, piece by piece as it posted it."""

    def pictures(self, path):
        """The coded pictures and the parameter sets of a file, whatever the
        container did to their framing."""
        stream = subprocess.run(
            [FFMPEG, "-v", "error", "-i", str(path), "-map", "0:v:0", "-c", "copy",
             "-bsf:v", "h264_mp4toannexb", "-f", "h264", "-"],
            check=True, capture_output=True, timeout=60,
        ).stdout
        units = [unit.rstrip(b"\x00") for unit in re.split(b"\x00\x00\x01", stream)]
        units = [unit for unit in units if unit]
        slices = [unit for unit in units if unit[0] & 0x1F in (1, 5)]
        parameter_sets = {unit for unit in units if unit[0] & 0x1F in (7, 8)}
        return slices, parameter_sets

    def headers(self, path):
        """(milliseconds, AVC configuration) of every video header in an FLV file."""
        data = Path(path).read_bytes()
        position, found = 13, []
        while position + 11 <= len(data):
            kind, size = data[position], int.from_bytes(data[position + 1:position + 4], "big")
            stamp = int.from_bytes(data[position + 4:position + 7], "big") | data[position + 7] << 24
            body = data[position + 11:position + 11 + size]
            if kind == 9 and body[:2] == b"\x17\x00":
                found.append((stamp, body[5:]))
            position += 11 + size + 4
        return found

    def sizes(self, path):
        frames = json.loads(subprocess.run(
            [FFPROBE, "-v", "error", "-select_streams", "v:0", "-show_entries", "frame=width,height",
             "-of", "json", str(path)],
            check=True, capture_output=True, timeout=60,
        ).stdout)["frames"]
        sizes = []
        for frame in frames:
            size = (frame["width"], frame["height"])
            if not sizes or sizes[-1] != size:
                sizes.append(size)
        return sizes

    def test_chrome_recordings_are_copied_untouched(self):
        for name, pieces in (CHROME_HARDWARE, CHROME_SOFTWARE):
            with self.subTest(recording=name):
                self.clear()
                source = TESTDATA / name
                output = self.relay(source, chunks=pieces, copy_video=True, annex_b=True)
                input_video, _, input_packets = self.inspect(source)
                video, audio, packets = self.inspect(output)
                self.assertEqual(
                    (video["codec_name"], video["profile"], video["width"], video["height"]),
                    (input_video["codec_name"], input_video["profile"], 640, 480),
                )
                self.assert_aac(audio)
                self.assert_same_timing(packets, input_packets)
                self.assertEqual(self.pictures(output), self.pictures(source))
                self.assertEqual(len(self.headers(output)), 1)

    def test_the_decision_comes_with_the_second_keyframe(self):
        # Two seconds in, not at the end of the wait: the live starts sooner.
        for (name, pieces), needed in ((CHROME_HARDWARE, 2), (CHROME_SOFTWARE, 3)):
            with self.subTest(recording=name):
                self.clear()
                posted = self.post(TESTDATA / name, pieces)
                started = time.monotonic()
                pending, verdict = relay._startup_sample(self.folder, relay_probe.HD)
                self.assertLess(time.monotonic() - started, relay.PROBE_WAIT_SECONDS)
                self.assertEqual(verdict, Verdict(COPY, "", annex_b=True))
                self.assertEqual(len(pending), needed)
                # Only looked at: the pieces stay where they were until they are sent.
                self.assertEqual(len(list(self.folder.glob("*.chunk"))), posted)

    def test_first_pieces_alone_do_not_decide(self):
        name, pieces = CHROME_SOFTWARE
        data = (TESTDATA / name).read_bytes()
        # Chrome's hardware encoder posts a single byte first.
        self.assertEqual(relay_probe.usable_prefix(data[:1]), b"")
        usable = relay_probe.usable_prefix(data[:sum(pieces[:2])])
        self.assertTrue(0 < len(usable) < sum(pieces[:2]))
        self.assertEqual(data[len(usable):len(usable) + 4], relay_probe.CLUSTER)
        self.assertEqual(relay_probe.assess(FFPROBE, usable), Verdict(WAIT, "one-keyframe"))
        # Cut where the piece happened to end, the demuxer reports damage.
        self.assertEqual(relay_probe.assess(FFPROBE, data[:sum(pieces[:3]) - 7]), Verdict(ENCODE, "unreadable"))

    def test_a_picture_that_changes_size_gets_a_new_header(self):
        name, pieces = CHROME_RESIZE
        source = TESTDATA / name
        self.assertEqual(self.sizes(source), [(640, 360), (480, 270)])
        output = self.relay(source, chunks=pieces, copy_video=True, annex_b=True)
        self.assertEqual(self.pictures(output), self.pictures(source))
        # The ingest server writes the header's parameter sets before every
        # keyframe, so the second size needs a header of its own, on time.
        first, second = self.headers(output)
        self.assertEqual(first[0], 0)
        self.assertAlmostEqual(second[0], 4000, delta=100)
        self.assertNotEqual(first[1], second[1])
        self.assertEqual(self.sizes(output), [(640, 360), (480, 270)])


class ProbeRuleTests(unittest.TestCase):
    """The rules on packets written by hand, without ffprobe."""

    STREAM = {
        "codec_name": "h264", "profile": "Baseline", "level": 31, "pix_fmt": "yuv420p",
        "width": 1280, "height": 720, "sample_aspect_ratio": "1:1", "has_b_frames": 0,
        "extradata_size": 21, "time_base": "1/1000",
    }

    def judge(self, times, keyframes=(0,), *, size=2000, preset=relay_probe.HD, dts=True, **stream):
        packets = []
        for index, pts in enumerate(times):
            packet = {"pts": pts, "size": str(size), "flags": "K__" if index in keyframes else "___"}
            if dts:
                packet["dts"] = pts
            packets.append(packet)
        info = {
            "format": {"format_name": "matroska,webm"},
            "streams": [{**self.STREAM, **stream}],
            "packets": packets,
        }
        return relay_probe._packets(info, preset)[:2]

    @staticmethod
    def steady(seconds, fps=30):
        return [round(index * 1000 / fps) for index in range(int(seconds * fps))]

    def test_chrome_cadence_is_copied(self):
        # A keyframe on the first frame 2000 ms after the last: 61 frames apart.
        self.assertEqual(self.judge(self.steady(5), (0, 61, 122)), (COPY, ""))

    def test_one_keyframe_does_not_say_enough(self):
        self.assertEqual(self.judge(self.steady(1.5)), (WAIT, "one-keyframe"))
        self.assertEqual(self.judge([]), (WAIT, "no-frames"))

    def test_a_pause_of_the_encoder_is_not_a_missing_keyframe(self):
        # Four frames, 4.7 s of nothing, and the keyframe due since the second
        # second: what Chrome's hardware encoder does as it starts.
        times = [0, 31, 62, 109, *range(4833, 6000, 33)]
        self.assertEqual(self.judge(times, (0, 4)), (COPY, ""))

    def test_keyframes_too_far_apart_are_refused(self):
        self.assertEqual(self.judge(self.steady(6), (0, 150)), (ENCODE, "keyframes"))
        # ...also when the second one has not come by the end of the sample.
        self.assertEqual(self.judge(self.steady(5)), (ENCODE, "keyframes"))

    def test_a_keyframe_every_hundred_frames_is_copied(self):
        # A browser that does not take the two-second request.
        self.assertEqual(self.judge(self.steady(7), (0, 100, 200)), (COPY, ""))

    def test_the_first_frame_must_be_a_keyframe(self):
        self.assertEqual(self.judge(self.steady(3), (5, 65)), (ENCODE, "no-leading-keyframe"))

    def test_reordered_frames_are_refused(self):
        self.assertEqual(self.judge(self.steady(3), (0, 61), has_b_frames=2), (ENCODE, "reordering"))
        times = self.steady(3)
        times[10], times[11] = times[11], times[10]
        self.assertEqual(self.judge(times, (0, 61)), (ENCODE, "timestamps"))

    def test_packets_without_dts_are_not_reordered(self):
        # ffprobe leaves it out of the packets it read while identifying the stream.
        self.assertEqual(self.judge(self.steady(3), (0, 61), dts=False), (COPY, ""))

    def test_stream_parameters(self):
        frames, keyframes = self.steady(3), (0, 61)
        for stream, why in (
            ({"codec_name": "vp8"}, "codec:vp8"),
            ({"profile": "High 10"}, "profile:High 10"),
            ({"pix_fmt": "yuv420p10le"}, "pixels:yuv420p10le"),
            ({"level": 51}, "level:51"),
            ({"width": 1920, "height": 1080}, "size:1920x1080"),
            ({"width": 1279}, "size:1279x720"),
            ({"sample_aspect_ratio": "4:3"}, "aspect"),
            ({"side_data_list": [{"side_data_type": "Display Matrix"}]}, "side-data"),
            ({"extradata_size": 0}, "no-parameter-sets"),
        ):
            with self.subTest(stream=stream):
                self.assertEqual(self.judge(frames, keyframes, **stream), (ENCODE, why))
        for stream in ({"profile": "Constrained Baseline", "level": 32}, {"profile": "High"}, {"pix_fmt": "yuvj420p"}):
            with self.subTest(stream=stream):
                self.assertEqual(self.judge(frames, keyframes, **stream), (COPY, ""))
        full_hd = {"width": 1920, "height": 1080, "level": 42}
        self.assertEqual(self.judge(frames, keyframes, preset=relay_probe.FULL_HD, **full_hd), (COPY, ""))

    def test_bit_rate_far_above_the_request_is_refused(self):
        # 30 frames a second of 25 kB each: 6 Mbit/s where 2.5 was asked for.
        self.assertEqual(self.judge(self.steady(5), (0, 61, 122), size=25000), (ENCODE, "bitrate"))
        self.assertEqual(self.judge(self.steady(5), (0, 61, 122), size=12000), (COPY, ""))

    def test_no_picture_yet(self):
        info = {"format": {"format_name": "matroska,webm"}, "streams": [], "packets": []}
        self.assertEqual(relay_probe._packets(info, relay_probe.HD)[:2], (WAIT, "no-video"))

    def test_another_codec_is_read_from_the_header(self):
        tracks = relay_probe.EBML + b"...\x86\x85V_VP8..."
        self.assertEqual(relay_probe.other_codec(tracks), "vp8")
        self.assertEqual(relay_probe.other_codec(tracks.replace(b"V_VP8", b"V_VP9")), "vp9")
        self.assertEqual(relay_probe.other_codec(b"\x00\x00\x00\x1cftypisom....moov....stsd....hvc1"), "hevc")
        self.assertEqual(relay_probe.other_codec(relay_probe.EBML + b"...V_MPEG4/ISO/AVC..."), "")
        # Only the header counts: the same bytes among the frames mean nothing.
        frames = relay_probe.EBML + b"V_MPEG4/ISO/AVC" + relay_probe.CLUSTER + b"...V_VP8...av01..."
        self.assertEqual(relay_probe.other_codec(frames), "")
        self.assertEqual(relay_probe.other_codec(b"....ftyp....moov..avc1..moof....mdat..vp09.."), "")
        for name, _ in (CHROME_HARDWARE, CHROME_SOFTWARE, CHROME_RESIZE):
            self.assertEqual(relay_probe.other_codec((TESTDATA / name).read_bytes()), "")
        self.assertEqual(relay_probe.other_codec(b""), "")

    def test_only_whole_clusters_are_looked_at(self):
        header = relay_probe.EBML + b"header"
        cluster = relay_probe.CLUSTER + b"frames"
        cut = header + cluster + cluster + cluster[:7]
        self.assertEqual(relay_probe.usable_prefix(cut), header + cluster + cluster)
        self.assertEqual(relay_probe.usable_prefix(header + cluster + cluster), header + cluster)
        self.assertEqual(relay_probe.usable_prefix(header + cluster), b"")
        self.assertEqual(relay_probe.usable_prefix(header), b"")
        self.assertEqual(relay_probe.usable_prefix(b"not a recording"), b"")
        self.assertEqual(relay_probe.usable_prefix(b""), b"")


class StartupSampleTests(unittest.TestCase):
    def sample(self, folder, preset=relay_probe.HD, *, usable, verdict=Verdict(WAIT, "one-keyframe")):
        with (
            mock.patch.object(relay.shutil, "which", return_value="ffprobe"),
            mock.patch.object(relay_probe, "usable_prefix", side_effect=usable),
            mock.patch.object(relay_probe, "assess", return_value=verdict) as probe,
        ):
            pending, answer = relay._startup_sample(folder, preset)
        return list(pending), answer, [call.args for call in probe.call_args_list]

    def test_sample_stops_at_byte_cap_without_consuming_following_chunks(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "00000000.chunk").write_bytes(b"abc")
            following = folder / "00000001.chunk"
            following.write_bytes(b"def")
            preset = replace(relay_probe.HD, sample_bytes=4)
            pending, answer, probed = self.sample(folder, preset, usable=lambda sample: sample)
            self.assertEqual(probed, [("ffprobe", b"abc", preset)])
            self.assertEqual(pending, [b"abc"])
            self.assertEqual(following.read_bytes(), b"def")
            # Nothing was decided, so the video is encoded, and the reason is kept.
            self.assertEqual(answer, Verdict(ENCODE, "one-keyframe"))

    def test_sample_is_not_probed_again_until_it_has_grown(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            for seq in range(3):
                (folder / f"{seq:08d}.chunk").write_bytes(b"x")
            (folder / "end").touch()
            usable = iter([b"", b"cluster", b"cluster"])
            pending, answer, probed = self.sample(folder, usable=lambda sample: next(usable))
            # Once for the first whole cluster, once for the recording that ended.
            self.assertEqual([args[1] for args in probed], [b"cluster", b"xxx"])
            self.assertEqual((len(pending), answer), (3, Verdict(ENCODE, "one-keyframe")))

    def test_the_first_answer_ends_the_wait(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            for seq in range(4):
                (folder / f"{seq:08d}.chunk").write_bytes(b"x")
            copy = Verdict(COPY, "", annex_b=True)
            pending, answer, probed = self.sample(folder, usable=lambda sample: sample, verdict=copy)
            self.assertEqual((pending, answer, len(probed)), ([b"x"], copy, 1))

    def test_a_lost_first_chunk_goes_straight_to_the_encoder(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "00000001.chunk").write_bytes(b"later")
            with mock.patch.object(relay.shutil, "which", return_value="ffprobe"):
                pending, answer = relay._startup_sample(folder, relay_probe.HD)
            self.assertEqual((list(pending), answer), ([], Verdict(ENCODE, "lost-chunk")))


class ChunkReadTests(unittest.TestCase):
    """Windows refuses to open a chunk the web process is renaming into place for a
    moment: the read waits for it instead of ending the stream."""

    def test_a_chunk_locked_for_a_moment_is_read_when_it_frees(self):
        folder = Path(tempfile.mkdtemp(prefix="akon-chunk-read-"))
        self.addCleanup(shutil.rmtree, folder, True)
        chunk = folder / "00000000.chunk"
        chunk.write_bytes(b"whole")
        real = Path.read_bytes
        calls = []

        def locked_twice(path):
            calls.append(path)
            if len(calls) <= 2:
                raise PermissionError(13, "in use")
            return real(path)

        with mock.patch.object(Path, "read_bytes", locked_twice), mock.patch.object(relay.os, "name", "nt"):
            self.assertEqual(relay._read_chunk(chunk), b"whole")
        self.assertEqual(len(calls), 3)

    def test_off_windows_a_refused_read_is_an_error_at_once(self):
        chunk = Path(tempfile.mkdtemp(prefix="akon-chunk-read-")) / "00000000.chunk"
        self.addCleanup(shutil.rmtree, chunk.parent, True)
        chunk.write_bytes(b"whole")
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError(13, "denied")) as read, \
                mock.patch.object(relay.os, "name", "posix"):
            with self.assertRaises(PermissionError):
                relay._read_chunk(chunk)
        self.assertEqual(read.call_count, 1)

    def test_a_chunk_that_stays_locked_is_still_an_error(self):
        chunk = Path(tempfile.mkdtemp(prefix="akon-chunk-read-")) / "00000000.chunk"
        self.addCleanup(shutil.rmtree, chunk.parent, True)
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError(13, "in use")):
            with self.assertRaises(PermissionError):
                relay._read_chunk(chunk)


class ProbeReadTests(unittest.TestCase):
    """A chunk that cannot be opened: transient on Windows only, unreadable elsewhere."""

    def folder_with_refused_chunk(self):
        folder = Path(tempfile.mkdtemp(prefix="akon-probe-"))
        self.addCleanup(shutil.rmtree, folder, True)
        (folder / "00000000.chunk").write_bytes(b"x" * 10)
        original = Path.open

        def denied(path, *args, **kwargs):
            if path.name == "00000000.chunk":
                raise PermissionError(13, "Permission denied")
            return original(path, *args, **kwargs)

        return folder, mock.patch.object(Path, "open", denied)

    def test_off_windows_a_refused_chunk_is_unreadable_at_once(self):
        folder, refused = self.folder_with_refused_chunk()
        started = time.monotonic()
        with refused, mock.patch.object(relay.shutil, "which", return_value="/usr/bin/ffprobe"), \
                mock.patch.object(relay.os, "name", "posix"):
            _pending, verdict = relay._startup_sample(folder)
        self.assertEqual(verdict.why, "unreadable")
        self.assertLess(time.monotonic() - started, 2)

    def test_on_windows_a_refused_chunk_is_waited_for(self):
        folder, refused = self.folder_with_refused_chunk()
        with refused, mock.patch.object(relay.shutil, "which", return_value="/usr/bin/ffprobe"), \
                mock.patch.object(relay.os, "name", "nt"), mock.patch.object(relay, "PROBE_WAIT_SECONDS", 0.3):
            _pending, verdict = relay._startup_sample(folder)
        self.assertNotEqual(verdict.why, "unreadable")


class AliveTests(unittest.TestCase):
    def test_a_recent_status_of_a_running_relay_is_alive(self):
        self.assertTrue(relay.is_alive({"state": "running", "at": 999}, now=1000))
        self.assertTrue(relay.is_alive({"state": "starting", "at": 999}, now=1000))

    def test_a_status_that_has_gone_quiet_is_dead(self):
        self.assertFalse(relay.is_alive({"state": "running", "at": 1000 - relay.STALE_SECONDS - 1}, now=1000))

    def test_a_stopped_or_failed_relay_is_not_alive(self):
        for state in ("stopped", "failed", ""):
            with self.subTest(state=state):
                self.assertFalse(relay.is_alive({"state": state, "at": 999}, now=1000))

    def test_a_status_without_a_time_is_dead(self):
        self.assertFalse(relay.is_alive({"state": "running"}, now=1000))
        self.assertFalse(relay.is_alive({"state": "running", "at": True}, now=1000))

    @unittest.skipIf(os.name == "nt", "the process is not checked on Windows: the age is all there is")
    def test_a_process_that_is_gone_is_dead(self):
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        self.assertFalse(relay.is_alive({"state": "running", "at": time.time(), "pid": child.pid}))
        self.assertTrue(relay.is_alive({"state": "running", "at": time.time(), "pid": os.getpid()}))


class RedactionTests(unittest.TestCase):
    """The stream key travels in the RTMP address: nothing written from the relay keeps it."""

    def test_an_rtmp_address_loses_its_key(self):
        self.assertNotIn("SEGREDO", relay.redact("to 'rtmp://live:1935/live/PB?key=SEGREDO' failed"))

    def test_a_status_error_is_written_without_the_key(self):
        folder = Path(tempfile.mkdtemp(prefix="akon-status-"))
        self.addCleanup(shutil.rmtree, folder, True)
        relay.write_status(folder, "failed", error="Error opening rtmp://live:1935/live/PB?key=SEGREDO")
        self.assertNotIn("SEGREDO", (folder / relay.STATUS).read_text(encoding="utf-8"))

    def test_ffmpeg_words_reach_the_log_without_the_key(self):
        source = io.BytesIO(b"Output #0 to 'rtmp://live:1935/live/PB?key=SEGREDO'\nframe=1\n")
        sink = io.BytesIO()
        relay._copy_redacted(source, sink)
        written = sink.getvalue().decode("utf-8")
        self.assertNotIn("SEGREDO", written)
        self.assertIn("frame=1", written)


class StartErrorTests(unittest.TestCase):
    def test_a_failed_start_names_no_command_and_so_no_key(self):
        folder = Path(tempfile.mkdtemp(prefix="akon-start-"))
        self.addCleanup(shutil.rmtree, folder, True)
        target = "rtmp://live:1935/live/PB?key=SEGREDO"
        error = subprocess.CalledProcessError(1, ["python", "-m", "apps.live.relay", "--target", target])
        with mock.patch.object(relay.subprocess, "run", side_effect=error):
            with self.assertRaises(relay.RelayStartError) as caught:
                relay.start(folder, target, cwd=folder)
        self.assertNotIn("SEGREDO", str(caught.exception))
        self.assertIsNone(caught.exception.__cause__)
        self.assertTrue(caught.exception.__suppress_context__)


class HeartbeatTests(unittest.TestCase):
    """A relay that takes a chunk every 14 seconds is alive all the while, and its
    status never grows older than the folga. The real ratios, scaled down: the
    folga of 60 s is 3 s here, the 14 s pace is 0.7 s, the 10 s heartbeat is 0.5 s."""

    class Pipe:
        def write(self, data):
            pass

        def flush(self):
            pass

        def close(self):
            pass

    class Err:
        def readline(self, *args):
            return b""

    class Proc:
        def __init__(self):
            self.stdin = HeartbeatTests.Pipe()
            self.stderr = HeartbeatTests.Err()
            self.pid = 1

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

        def kill(self):
            pass

    def test_a_live_relay_never_looks_dead_at_a_slow_pace(self):
        folder = Path(tempfile.mkdtemp(prefix="akon-heartbeat-"))
        self.addCleanup(shutil.rmtree, folder, True)
        pace, count = 0.7, 8

        def feed():
            for seq in range(count):
                time.sleep(pace)
                part = folder / f"{seq:08d}.part"
                part.write_bytes(b"x" * 1000)
                part.replace(folder / f"{seq:08d}.chunk")

        def which(name):
            return "ffmpeg" if name == "ffmpeg" else None

        worst, dead_while_running = 0.0, []
        with mock.patch.object(relay, "STALE_SECONDS", 3.0), mock.patch.object(relay, "HEARTBEAT_SECONDS", 0.5), \
                mock.patch.object(relay, "IDLE_SECONDS", 1.5), mock.patch.object(relay, "FIRST_CHUNK_SECONDS", 3.0), \
                mock.patch.object(relay.shutil, "which", side_effect=which), \
                mock.patch.object(relay.subprocess, "Popen", return_value=self.Proc()):
            runner = threading.Thread(target=relay.run, args=(folder, "rtmp://x/live/K"), daemon=True)
            runner.start()
            threading.Thread(target=feed, daemon=True).start()
            while runner.is_alive():
                status = relay.read_status(folder)
                if status.get("state") == "running" and status.get("at"):
                    age = time.time() - status["at"]
                    worst = max(worst, age)
                    if not relay.is_alive(status):
                        dead_while_running.append(round(age, 2))
                time.sleep(0.02)
            runner.join(5)
        self.assertEqual(dead_while_running, [], "a live relay was taken for dead")
        self.assertLess(worst, 3.0, "the status grew older than the folga")
