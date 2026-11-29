"""Relay tests using FFmpeg as both a browser input simulator and an FLV writer."""

import json
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from unittest import mock

from . import relay, relay_probe

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")


@unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg and ffprobe are required")
class RelayVideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.root = Path(root)
        cls.source = cls.root / "browser.mkv"
        cls.record(cls.source, size="1280x720")

    @staticmethod
    def ffmpeg(*args):
        subprocess.run([FFMPEG, "-v", "error", "-y", *args], check=True, capture_output=True, timeout=60)

    @classmethod
    def record(cls, target, *, size="640x360", fps=30, gop=60, profile="main", level="3.1", bitrate="2500k", seconds=6):
        cls.ffmpeg(
            "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration={seconds}",
            "-f", "lavfi", "-i", f"sine=sample_rate=48000:duration={seconds}",
            "-c:v", "libx264", "-threads:v", "2", "-preset", "veryfast", "-tune", "zerolatency",
            "-profile:v", profile, "-level:v", level, "-pix_fmt", "yuv420p",
            "-g", str(gop), "-keyint_min", str(gop), "-sc_threshold", "0",
            "-b:v", bitrate, "-minrate", bitrate, "-maxrate", bitrate, "-bufsize", "5000k",
            "-x264-params", "nal-hrd=cbr",
            "-c:a", "libopus", "-live", "1", "-cluster_time_limit", "1000", str(target),
        )

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.root)))

    def relay(self, source, *, chunks=6, copy_video, preset=relay_probe.HD):
        data = source.read_bytes()
        for seq in range(chunks):
            (self.folder / f"{seq:08d}.chunk").write_bytes(
                data[len(data) * seq // chunks:len(data) * (seq + 1) // chunks]
            )
        (self.folder / "end").touch()
        output = self.folder / "out.flv"
        with mock.patch.object(relay, "command", wraps=relay.command) as command:
            self.assertEqual(relay.run(self.folder, str(output), preset), 0)
        command.assert_called_once_with(FFMPEG, str(output), copy_video=copy_video, preset=preset)
        status = relay.read_status(self.folder)
        self.assertEqual((status["state"], status["fed"]), ("stopped", chunks))
        self.assertEqual(list(self.folder.glob("*.chunk")), [])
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
        video, audio = info["streams"]
        packets = [packet for packet in info["packets"] if packet["codec_type"] == "video"]
        return video, audio, packets

    def assert_aac(self, audio):
        self.assertEqual((audio["codec_name"], audio["sample_rate"], audio["channels"]), ("aac", "44100", 2))

    def assert_copy(self, source, output):
        input_video, _, input_packets = self.inspect(source)
        video, audio, packets = self.inspect(output)
        self.assertEqual(video, input_video)
        self.assert_aac(audio)
        self.assertEqual(len(packets), 180)
        self.assertEqual([p["data_hash"] for p in packets], [p["data_hash"] for p in input_packets])
        self.assertEqual([i for i, p in enumerate(packets) if "K" in p["flags"]], [0, 60, 120])
        for field in ("pts_time", "dts_time"):
            # FLV uses millisecond timestamps and may shift both tracks.
            start, input_start = Decimal(packets[0][field]), Decimal(input_packets[0][field])
            for pkt, input_pkt in zip(packets, input_packets):
                self.assertAlmostEqual(
                    Decimal(pkt[field]) - start,
                    Decimal(input_pkt[field]) - input_start,
                    delta=Decimal("0.001"),
                )

    def test_matroska_copy_preserves_every_packet_and_decoder_configuration(self):
        self.assert_copy(self.source, self.relay(self.source, copy_video=True))

    def test_fragmented_mp4_can_also_be_copied(self):
        source = self.folder / "browser.mp4"
        self.ffmpeg(
            "-i", str(self.source), "-c:v", "copy", "-c:a", "aac",
            "-movflags", "+frag_keyframe+delay_moov+default_base_moof", str(source),
        )
        self.assert_copy(source, self.relay(source, copy_video=True))

    def test_full_hd_copy_preserves_video(self):
        source = self.folder / "full-hd.mkv"
        self.record(source, size="1920x1080", level="4.1", bitrate="4500k")
        self.assert_copy(source, self.relay(source, copy_video=True, preset=relay_probe.FULL_HD))

    def test_full_hd_fallback_preserves_1080p(self):
        source = self.folder / "full-hd-25fps.mkv"
        self.record(source, size="1920x1080", level="4.0", fps=25)
        video, audio, packets = self.inspect(self.relay(source, copy_video=False, preset=relay_probe.FULL_HD))
        self.assertEqual((video["width"], video["height"], len(packets)), (1920, 1080, 180))
        self.assert_aac(audio)

    def test_full_hd_fallback_fits_large_sources_and_keeps_small_ones(self):
        for source_size, output_size in (("2560x1440", (1920, 1080)), ("640x360", (640, 360))):
            with self.subTest(source_size=source_size):
                source = self.folder / "short.mkv"
                self.record(source, size=source_size, level="5.0", seconds=1)
                video, _, _ = self.inspect(self.relay(source, copy_video=False, preset=relay_probe.FULL_HD))
                self.assertEqual((video["width"], video["height"]), output_size)

    def test_h264_with_wrong_cadence_is_reencoded(self):
        source = self.folder / "25fps.mkv"
        self.record(source, fps=25, gop=50)
        _, _, input_packets = self.inspect(source)
        video, audio, packets = self.inspect(self.relay(source, copy_video=False))
        self.assertEqual((video["codec_name"], video["profile"]), ("h264", "Main"))
        self.assert_aac(audio)
        self.assertEqual(len(input_packets), 150)
        self.assertEqual(len(packets), 180)
        self.assertNotEqual(packets[0]["data_hash"], input_packets[0]["data_hash"])
        self.assertEqual([i for i, p in enumerate(packets) if "K" in p["flags"]], [0, 60, 120])

    def test_nominal_30fps_does_not_hide_irregular_timestamps(self):
        source = self.folder / "irregular.mkv"
        # Shift a single frame by 10 ms while keeping the advertised 30 fps.
        self.ffmpeg(
            "-i", str(self.source), "-c", "copy", "-bsf:v",
            r"setts=pts=PTS+if(eq(N\,30)\,10\,0):dts=DTS+if(eq(N\,30)\,10\,0)",
            "-live", "1", str(source),
        )
        rates = subprocess.check_output(
            [FFPROBE, "-v", "error", "-select_streams", "v", "-show_entries", "stream=avg_frame_rate",
             "-of", "csv=p=0", str(source)],
            timeout=10,
        )
        self.assertEqual(rates.strip(), b"30/1")
        self.assertFalse(relay_probe.can_copy(FFPROBE, source.read_bytes()))

    def test_probe_rejects_incompatible_video_parameters(self):
        for options in (
            {"gop": 90}, {"profile": "high"}, {"bitrate": "4500k", "seconds": 3}, {"size": "1282x720"},
        ):
            with self.subTest(options=options):
                source = self.folder / "incompatible.mkv"
                self.record(source, **options)
                self.assertFalse(relay_probe.can_copy(FFPROBE, source.read_bytes()[:relay_probe.HD.sample_bytes]))

    def test_short_recording_is_flushed_through_fallback(self):
        source = self.folder / "short.mkv"
        self.ffmpeg("-i", str(self.source), "-t", "1", "-c", "copy", str(source))
        _, audio, packets = self.inspect(self.relay(source, chunks=1, copy_video=False))
        self.assert_aac(audio)
        self.assertEqual(len(packets), 30)

    def test_failed_probe_still_delivers_all_chunks(self):
        with mock.patch.object(relay_probe, "run_probe", side_effect=subprocess.TimeoutExpired(FFPROBE, 2)):
            output = self.relay(self.source, copy_video=False)
        _, audio, packets = self.inspect(output)
        self.assert_aac(audio)
        self.assertEqual(len(packets), 180)


class StartupSampleTests(unittest.TestCase):
    def test_sample_stops_at_byte_cap_without_consuming_following_chunks(self):
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            (folder / "00000000.chunk").write_bytes(b"abc")
            following = folder / "00000001.chunk"
            following.write_bytes(b"def")
            preset = replace(relay_probe.HD, sample_bytes=4)
            with (
                mock.patch.object(relay.shutil, "which", return_value="ffprobe"),
                mock.patch.object(relay_probe, "can_copy", return_value=False) as probe,
            ):
                pending, copy_video = relay._startup_sample(folder, preset)
            probe.assert_called_once_with("ffprobe", b"abc", preset)
            self.assertEqual(list(pending), [b"abc"])
            self.assertEqual(following.read_bytes(), b"def")
            self.assertFalse(copy_video)
