"""Private media is served only to links that carry a valid token.

Before this, the files of a private item (the original, the HLS ladder with its
playlists and segments, the poster, the storyboard, a subtitle file) answered
to anyone who had the URL, because ``/media/`` never asked the database. Each
test here pins one of the ways that could still be reached.
"""
import importlib
import io
import logging
import shutil
import sys
import types
import uuid
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urljoin

from django.conf import settings
from django.test import TestCase, override_settings

from apps.users.models import User

from . import signing
from .models import Media, Subtitle

CLIP = bytes(range(256)) * 4
#: gunicorn's default access log format.
GUNICORN_ACCESS_FORMAT = '%(h)s %(l)s %(u)s %(t)s "%(r)s" %(s)s %(b)s "%(f)s" "%(a)s"'
SEGMENT = b"\x47" * 188 * 3


def body(response) -> str:
    """The text of a served file (playlists are small; FileResponse streams)."""
    return b"".join(response.streaming_content).decode() if response.streaming else response.content.decode()


class SignedMediaTestCase(TestCase):
    #: The server that sends the bytes in production; empty: Django streams them.
    accel = ""

    def setUp(self):
        self.root = Path(settings.BASE_DIR) / ".test-media" / uuid.uuid4().hex
        self.root.mkdir(parents=True, exist_ok=True)
        override = override_settings(MEDIA_ROOT=str(self.root), DEBUG=False, MEDIA_ACCEL_REDIRECT=self.accel)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(shutil.rmtree, self.root, True)

        # Every test runs in the middle of one window, so the clock is ours.
        self.window = 300_000
        self.mid = self.window * signing.window_seconds() + signing.window_seconds() // 2
        clock = mock.patch.object(signing, "_now", return_value=self.mid)
        self.now = clock.start()
        self.addCleanup(clock.stop)

        self.owner = User.objects.create_user(email="dona@example.com", password="x" * 20)
        self.private = self.make_item(Media.Visibility.PRIVATE)

    def at(self, moment):
        self.now.return_value = moment

    def write(self, relative, data):
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def make_item(self, visibility, owner=None):
        media = Media(
            owner=owner or self.owner, title=f"Aula {visibility}", kind=Media.Kind.VIDEO,
            state=Media.State.READY, visibility=visibility, width=1280, height=720, duration_seconds=60,
            storyboard_meta={"interval": 5, "cols": 10, "rows": 1, "width": 160, "height": 90, "count": 2},
        )
        base = f"media/2026/11/{media.uid}"
        media.file = f"{base}/clip.mp4"
        media.poster = f"{base}/poster.jpg"
        media.hls_playlist = f"{base}/hls/master.m3u8"
        media.storyboard = f"{base}/storyboard.jpg"
        media.save()
        self.write(f"{base}/clip.mp4", CLIP)
        self.write(f"{base}/poster.jpg", b"poster")
        self.write(f"{base}/storyboard.jpg", b"storyboard")
        self.write(f"{base}/hls/master.m3u8", b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\n720p/index.m3u8\n")
        self.write(f"{base}/hls/720p/index.m3u8", b"#EXTM3U\n#EXTINF:2,\nseg_00000.ts\n#EXT-X-ENDLIST\n")
        self.write(f"{base}/hls/720p/seg_00000.ts", SEGMENT)
        return media

    def make_track(self, media):
        track = Subtitle.objects.create(media=media, language="pt-br", file=f"subtitles/2026/11/{media.uid}.vtt")
        self.write(f"subtitles/2026/11/{media.uid}.vtt", b"WEBVTT\n\n00:00.000 --> 00:01.000\nOi\n")
        return track

    def folder(self, media):
        return f"media/2026/11/{media.uid}"

    def plain(self, media, relative):
        return f"/media/{relative}"

    def signed(self, media, relative, token=None):
        # ``is None``, not ``or``: an empty token is a token to test, not a missing one.
        token = signing.token_for(media.uid) if token is None else token
        return f"/media/s/{token}/{relative}"


class PrivateWithoutTokenTests(SignedMediaTestCase):
    """A link without a token gets nothing from a private item, whatever the file."""

    def test_original_with_and_without_a_range_is_404(self):
        url = self.plain(self.private, self.folder(self.private) + "/clip.mp4")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(url, headers={"Range": "bytes=0-9"}).status_code, 404)

    def test_hls_master_variant_and_segment_are_404(self):
        base = self.folder(self.private) + "/hls"
        for relative in (f"{base}/master.m3u8", f"{base}/720p/index.m3u8", f"{base}/720p/seg_00000.ts"):
            self.assertEqual(self.client.get(self.plain(self.private, relative)).status_code, 404, relative)

    def test_poster_storyboard_and_subtitle_are_404(self):
        self.make_track(self.private)
        for relative in (
            self.folder(self.private) + "/poster.jpg",
            self.folder(self.private) + "/storyboard.jpg",
            f"subtitles/2026/11/{self.private.uid}.vtt",
        ):
            self.assertEqual(self.client.get(self.plain(self.private, relative)).status_code, 404, relative)

    def test_signed_in_owner_gets_404_without_a_token_too(self):
        # A cookie is not a token: the owner gets the signed links from the page.
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(self.plain(self.private, self.folder(self.private) + "/clip.mp4")).status_code,
                         404)


class PrivateWithTokenTests(SignedMediaTestCase):
    def test_every_file_of_the_item_is_served_with_its_token(self):
        self.make_track(self.private)
        base = self.folder(self.private)
        for relative in (f"{base}/clip.mp4", f"{base}/poster.jpg", f"{base}/storyboard.jpg",
                         f"{base}/hls/master.m3u8", f"subtitles/2026/11/{self.private.uid}.vtt"):
            self.assertEqual(self.client.get(self.signed(self.private, relative)).status_code, 200, relative)

    def test_original_range_is_206(self):
        response = self.client.get(self.signed(self.private, self.folder(self.private) + "/clip.mp4"),
                                   headers={"Range": "bytes=0-99"})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(b"".join(response.streaming_content), CLIP[:100])

    def test_relative_paths_inside_the_master_inherit_the_token(self):
        """What a player does: resolve each path of the playlist against its URL."""
        master_url = self.private.hls_url
        self.assertTrue(master_url.startswith(f"/media/s/{signing.token_for(self.private.uid)}/"))
        master = self.client.get(master_url)
        self.assertEqual(master.status_code, 200)
        variant_path = [line for line in body(master).splitlines() if line.endswith(".m3u8")][0]
        variant_url = urljoin(master_url, variant_path)
        variant = self.client.get(variant_url)
        self.assertEqual(variant.status_code, 200)
        segment_path = [line for line in body(variant).splitlines() if line.endswith(".ts")][0]
        segment = self.client.get(urljoin(variant_url, segment_path))
        self.assertEqual(segment.status_code, 200)
        self.assertEqual(b"".join(segment.streaming_content), SEGMENT)

    def test_subtitle_is_signed_with_the_owners_uid(self):
        track = self.make_track(self.private)
        url = self.signed(self.private, track.file.name)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.get(self.plain(self.private, track.file.name)).status_code, 404)

    def test_answer_is_private_and_cached_until_the_token_expires(self):
        response = self.client.get(self.private.hls_url)
        window_seconds = signing.window_seconds()
        # Made in the middle of a window: valid through the next one, 1.5 windows from now.
        self.assertEqual(response["Cache-Control"], f"private, max-age={int(1.5 * window_seconds)}")


class TokenRulesTests(SignedMediaTestCase):
    def test_token_of_another_video_opens_nothing_here(self):
        other = self.make_item(Media.Visibility.PRIVATE)
        url = self.signed(self.private, self.folder(self.private) + "/clip.mp4",
                          token=signing.token_for(other.uid))
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_tampered_token_is_404(self):
        token = signing.token_for(self.private.uid)
        window, signature = token.split(".")
        flipped = ("0" if signature[0] != "0" else "1") + signature[1:]
        url = self.signed(self.private, self.folder(self.private) + "/clip.mp4", token=f"{window}.{flipped}")
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_token_signed_with_another_secret_is_404(self):
        with override_settings(SECRET_KEY="outra-chave-do-teste"):
            foreign = signing.token_for(self.private.uid)
        url = self.signed(self.private, self.folder(self.private) + "/clip.mp4", token=foreign)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_malformed_tokens_are_404(self):
        for token in ("", "nothex", "1.2", "zz." + "0" * 64, "1" * 80 + ".ab"):
            url = self.signed(self.private, self.folder(self.private) + "/clip.mp4", token=token)
            self.assertEqual(self.client.get(url).status_code, 404, token)

    def test_token_lasts_its_own_window_and_the_next_one(self):
        url = self.private.file_url                  # made in the middle of window N
        self.at(self.mid + signing.window_seconds())  # window N+1: still valid
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_token_is_refused_from_the_window_after_the_next(self):
        url = self.private.file_url
        self.at(self.mid + 2 * signing.window_seconds())
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_a_viewer_who_started_just_before_the_turn_keeps_a_full_window(self):
        """Link made at the very end of a window: still good for a whole window more."""
        window_seconds = signing.window_seconds()
        end_of_window = (self.window + 1) * window_seconds - 1
        with mock.patch.object(signing, "_now", return_value=end_of_window):
            url = self.private.hls_url
        self.at(end_of_window + window_seconds)     # one full window after it was made
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_links_are_the_same_inside_a_window_and_change_across_windows(self):
        first = self.private.hls_url
        self.at(self.mid + 1)
        self.assertEqual(self.private.hls_url, first)
        self.at(self.mid + signing.window_seconds())
        self.assertNotEqual(self.private.hls_url, first)

    def test_paths_outside_the_items_folder_are_404(self):
        other = self.make_item(Media.Visibility.PRIVATE)
        token = signing.token_for(self.private.uid)
        escapes = [
            f"{self.folder(self.private)}/../{self.folder(other)[len('media/'):]}/clip.mp4",
            f"{self.folder(self.private)}/../../2026/11/{other.uid}/clip.mp4",
            f"{self.folder(other)}/clip.mp4",
            "../../manage.py",
            "media/../../manage.py",
        ]
        for relative in escapes:
            self.assertEqual(self.client.get(f"/media/s/{token}/{relative}").status_code, 404, relative)

    def test_double_slashes_and_dot_segments_do_not_reach_a_private_file(self):
        folder = self.folder(self.private)
        for relative in (f"media//2026/11/{self.private.uid}/clip.mp4",
                         f"media/./2026/11/{self.private.uid}/clip.mp4",
                         f"media/2026/11/{self.private.uid}/../{self.private.uid}/clip.mp4",
                         f"{folder}//clip.mp4"):
            self.assertEqual(self.client.get(f"/media/{relative}").status_code, 404, relative)


class PublicAndUnlistedTests(SignedMediaTestCase):
    def test_public_and_unlisted_keep_plain_urls_and_stay_open(self):
        for visibility in (Media.Visibility.PUBLIC, Media.Visibility.UNLISTED):
            media = self.make_item(visibility)
            self.assertNotIn("/s/", media.hls_url)
            self.assertNotIn("/s/", media.file_url)
            self.assertEqual(self.client.get(media.file_url).status_code, 200, visibility)
            self.assertEqual(self.client.get(media.hls_url).status_code, 200, visibility)
            self.assertEqual(self.client.get(self.plain(media, self.folder(media) + "/hls/720p/seg_00000.ts"))
                             .status_code, 200, visibility)

    def test_a_public_item_that_became_private_answers_its_old_url_with_404(self):
        media = self.make_item(Media.Visibility.PUBLIC)
        old_url = media.file_url
        self.assertEqual(self.client.get(old_url).status_code, 200)
        Media.objects.filter(pk=media.pk).update(visibility=Media.Visibility.PRIVATE)
        self.assertEqual(self.client.get(old_url).status_code, 404)
        media.refresh_from_db()
        self.assertTrue(media.file_url.startswith("/media/s/"))

    def test_files_that_belong_to_no_item_are_served_as_before(self):
        # Avatars, and a folder whose item row does not exist: no item owns them,
        # so the gate has nothing to check and they go out as they always did.
        self.write("avatars/rosto.png", b"png")
        self.write("media/2026/11/ghostitem/clip.mp4", CLIP)
        self.assertEqual(self.client.get("/media/avatars/rosto.png").status_code, 200)
        self.assertEqual(self.client.get("/media/media/2026/11/ghostitem/clip.mp4").status_code, 200)


class LinksTests(SignedMediaTestCase):
    def test_private_item_links_carry_the_token_for_the_whole_folder(self):
        token = signing.token_for(self.private.uid)
        folder = self.folder(self.private)
        self.assertEqual(self.private.file_url, f"/media/s/{token}/{folder}/clip.mp4")
        self.assertEqual(self.private.poster_url, f"/media/s/{token}/{folder}/poster.jpg")
        self.assertEqual(self.private.storyboard_url, f"/media/s/{token}/{folder}/storyboard.jpg")
        self.assertEqual(self.private.hls_url, f"/media/s/{token}/{folder}/hls/master.m3u8")
        self.assertEqual(self.private.thumbnail_url, f"/media/s/{token}/{folder}/poster.jpg")

    def test_owner_page_shows_signed_links_and_the_public_page_does_not(self):
        self.client.force_login(self.owner)
        html = self.client.get(f"/view/{self.private.uid}/").content.decode()
        self.assertIn(f"/media/s/{signing.token_for(self.private.uid)}/", html)
        public = self.make_item(Media.Visibility.PUBLIC)
        self.client.logout()
        self.assertNotIn("/media/s/", self.client.get(f"/view/{public.uid}/").content.decode())


class AcceleratedSignedTests(SignedMediaTestCase):
    accel = "/_media/"

    def test_the_server_is_told_the_plain_path_and_the_answer_stays_private(self):
        url = self.private.file_url
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["X-Accel-Redirect"], f"/_media/{self.folder(self.private)}/clip.mp4")
        self.assertNotIn(signing.token_for(self.private.uid), response["X-Accel-Redirect"])
        self.assertTrue(response["Cache-Control"].startswith("private, max-age="))

    def test_without_a_token_nothing_is_handed_over(self):
        response = self.client.get(f"/media/{self.folder(self.private)}/clip.mp4")
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("X-Accel-Redirect", response)

    def test_public_items_are_handed_over_without_a_token(self):
        public = self.make_item(Media.Visibility.PUBLIC)
        response = self.client.get(public.file_url)
        self.assertEqual(response["X-Accel-Redirect"], f"/_media/{self.folder(public)}/clip.mp4")
        self.assertNotIn("Cache-Control", response)


class SigningFunctionTests(TestCase):
    def setUp(self):
        clock = mock.patch.object(signing, "_now", return_value=1_800_000_000)
        clock.start()
        self.addCleanup(clock.stop)

    def test_check_accepts_only_the_right_uid(self):
        token = signing.token_for("abc123")
        self.assertIsNotNone(signing.check(token, "abc123"))
        self.assertIsNone(signing.check(token, "abc124"))

    def test_protect_builds_the_signed_relative_path(self):
        self.assertEqual(signing.protect("abc123", "media/x.mp4"), f"s/{signing.token_for('abc123')}/media/x.mp4")


class WorkFolderTests(SignedMediaTestCase):
    """Upload parts still arriving are never sent, not even with a valid token."""

    def setUp(self):
        super().setUp()
        from apps.uploader.models import UploadSession

        # The same path the uploader writes to, for a session still in progress.
        session = UploadSession(filename="aula.mp4", total_size=len(CLIP))
        self.part = session.part_path
        self.part.write_bytes(CLIP)
        self.relative = self.part.relative_to(self.root).as_posix()

    def test_an_upload_in_progress_is_404_on_a_plain_link(self):
        self.assertEqual(self.client.get(f"/media/{self.relative}").status_code, 404)
        self.assertEqual(self.client.get(f"/media/{self.relative}", headers={"Range": "bytes=0-9"}).status_code, 404)

    def test_an_upload_in_progress_is_404_even_with_a_token(self):
        for token in (signing.token_for(self.private.uid), signing.token_for("anything1")):
            self.assertEqual(self.client.get(f"/media/s/{token}/{self.relative}").status_code, 404)

    def test_other_spellings_of_the_folder_are_refused_too(self):
        for path in (f"Uploads/{self.part.parent.name}/part.bin",
                     f"UPLOADS/{self.part.parent.name}/part.bin",
                     f"uploads./{self.part.parent.name}/part.bin",
                     f"uploads/{self.part.parent.name}/../{self.part.parent.name}/part.bin",
                     f"media/../uploads/{self.part.parent.name}/part.bin"):
            self.assertEqual(self.client.get(f"/media/{path}").status_code, 404, path)

    def test_avatars_are_still_served(self):
        self.write("avatars/rosto.png", b"png")
        self.assertEqual(self.client.get("/media/avatars/rosto.png").status_code, 200)


class SpellingTests(SignedMediaTestCase):
    """A folder can be named in another spelling that Windows reads as the same
    folder (case, trailing dots or spaces). Linux does not, so each of these
    creates the real folder with that name: before the fix the bytes went out."""

    def test_other_spellings_of_a_private_item_folder_are_404(self):
        uid = self.private.uid
        for folder in (f"MEDIA/2026/11/{uid}", f"Media/2026/11/{uid}",
                       f"media/2026/11/{uid.upper()}", f"media/2026/11/{uid}.",
                       f"media/2026/11/{uid} ", f"media./2026/11/{uid}"):
            try:
                self.write(f"{folder}/clip.mp4", CLIP)
            except OSError:
                # Windows cannot create a name ending in a space: the test then
                # only checks the 404, which is what the gate must answer anyway.
                pass
            for url in (f"/media/{folder}/clip.mp4", f"/media/s/{signing.token_for(uid)}/{folder}/clip.mp4"):
                self.assertEqual(self.client.get(url).status_code, 404, url)

    def test_a_trailing_dot_on_the_last_segment_is_refused_too(self):
        uid = self.private.uid
        self.write(f"media/2026/11/{uid}/clip.mp4.", CLIP)
        self.assertEqual(self.client.get(f"/media/media/2026/11/{uid}/clip.mp4.").status_code, 404)


class RangeOverflowTests(SignedMediaTestCase):
    """A Range with thousands of digits must answer 416, not crash with 500."""

    def test_huge_range_on_a_signed_link_is_416(self):
        url = self.signed(self.private, self.folder(self.private) + "/clip.mp4")
        response = self.client.get(url, headers={"Range": "bytes=" + "9" * 5000 + "-"})
        self.assertEqual(response.status_code, 416)

    def test_huge_range_on_a_public_link_is_416(self):
        public = self.make_item(Media.Visibility.PUBLIC)
        response = self.client.get(public.file_url, headers={"Range": "bytes=0-" + "9" * 5000})
        self.assertEqual(response.status_code, 416)


class TokenNewlineTests(SignedMediaTestCase):
    def test_a_token_with_a_trailing_newline_is_refused(self):
        token = signing.token_for(self.private.uid)
        self.assertIsNone(signing.check(token + "\n", self.private.uid))
        url = f"/media/s/{token}%0A/{self.folder(self.private)}/clip.mp4"
        self.assertEqual(self.client.get(url).status_code, 404)


class ShortNameTests(SignedMediaTestCase):
    """Windows gives a folder a short 8.3 name (``GL4AY9~1``) that names the same
    folder. The folder is created here under that very name, so the test bites on
    Linux too: before the fix these answered 200."""

    def test_a_short_name_of_an_item_folder_is_404_even_with_a_token(self):
        short = self.private.uid[:6].upper() + "~1"
        self.write(f"media/2026/11/{short}/clip.mp4", CLIP)
        self.assertEqual(self.client.get(f"/media/media/2026/11/{short}/clip.mp4").status_code, 404)
        token = signing.token_for(self.private.uid)
        self.assertEqual(self.client.get(f"/media/s/{token}/media/2026/11/{short}/clip.mp4").status_code, 404)

    def test_a_short_name_in_subtitles_is_404(self):
        self.write("subtitles/2026/11/SUBTIT~1.VTT", b"WEBVTT\n")
        self.assertEqual(self.client.get("/media/subtitles/2026/11/SUBTIT~1.VTT").status_code, 404)

    def test_canonical_paths_and_other_files_are_unaffected(self):
        public = self.make_item(Media.Visibility.PUBLIC)
        self.assertEqual(self.client.get(public.file_url).status_code, 200)
        self.assertEqual(self.client.get(public.hls_url).status_code, 200)
        self.write("avatars/rosto.png", b"png")
        self.assertEqual(self.client.get("/media/avatars/rosto.png").status_code, 200)
        self.write("media/2026/11/ghostitem/clip.mp4", CLIP)
        self.assertEqual(self.client.get("/media/media/2026/11/ghostitem/clip.mp4").status_code, 200)
        token = signing.token_for(self.private.uid)
        self.assertEqual(self.client.get(f"/media/s/{token}/{self.folder(self.private)}/clip.mp4").status_code, 200)


def _gunicorn_logger():
    """gunicorn's logger, for these tests. gunicorn's utilities import modules
    that only Unix has (fcntl, pwd, grp, resource): where they are missing, as on
    Windows, a stand-in is put in for the import. The logger does not call them
    here, so the stand-ins are never used."""
    for name in ("fcntl", "pwd", "grp", "resource"):
        if name not in sys.modules:
            try:
                importlib.import_module(name)
            except ImportError:
                sys.modules[name] = types.ModuleType(name)
    from config.gunicorn_log import Logger

    return Logger


class TokenLogTests(TestCase):
    """A signed link's token opens its file for as long as it lasts, so no
    log keeps it: not the server's access log, nor the messages of the 404s."""

    def setUp(self):
        self.uid = "abcd1234efgh"
        self.token = signing.token_for(self.uid)
        self.path = f"/media/s/{self.token}/media/2026/11/{self.uid}/clip.mp4"

    def test_the_redaction_takes_the_token_and_nothing_else(self):
        from config.logredact import redact

        self.assertEqual(
            redact(f"GET {self.path} HTTP/1.1"),
            f"GET /media/s/[redigido]/media/2026/11/{self.uid}/clip.mp4 HTTP/1.1",
        )
        self.assertEqual(redact("Not Found: /studio/videos/abc/"), "Not Found: /studio/videos/abc/")

    def test_the_access_log_keeps_the_token_out(self):
        Logger = _gunicorn_logger()

        class Keep(logging.Handler):
            def __init__(self):
                super().__init__()
                self.lines = []

            def emit(self, record):
                self.lines.append(record.getMessage())

        keep = Keep()
        access = logging.getLogger(f"test.gunicorn.access.{self.uid}")
        access.addHandler(keep)
        access.setLevel(logging.INFO)
        self.addCleanup(access.removeHandler, keep)
        logger = Logger.__new__(Logger)  # what gunicorn builds from its settings; only what access() reads
        logger.cfg = SimpleNamespace(
            accesslog="-", logconfig=None, logconfig_dict=None, logconfig_json=None, syslog=False,
            disable_redirect_access_to_syslog=False, access_log_format=GUNICORN_ACCESS_FORMAT,
        )
        logger.access_log = access
        environ = {
            "REQUEST_METHOD": "GET", "RAW_URI": self.path, "PATH_INFO": self.path, "QUERY_STRING": "",
            "SERVER_PROTOCOL": "HTTP/1.1", "REMOTE_ADDR": "203.0.113.7",
            "HTTP_REFERER": f"https://escola.example.com/aula?video={self.path}", "HTTP_USER_AGENT": "teste",
        }
        logger.access(SimpleNamespace(status="200 OK", sent=10, headers=[]), [], environ, timedelta(milliseconds=3))
        text = "\n".join(keep.lines)
        self.assertIn(f"/media/s/[redigido]/media/2026/11/{self.uid}/clip.mp4", text)
        self.assertNotIn(self.token, text)

    def test_the_error_log_keeps_the_token_out(self):
        # gunicorn's worker writes "Error handling request <uri>" on a failed request
        # (gunicorn/workers/base.py): every level of the error log is redacted.
        Logger = _gunicorn_logger()

        class Keep(logging.Handler):
            def __init__(self):
                super().__init__()
                self.lines = []

            def emit(self, record):
                self.lines.append(record.getMessage())

        keep = Keep()
        errors = logging.getLogger(f"test.gunicorn.error.{self.uid}")
        errors.addHandler(keep)
        errors.setLevel(logging.DEBUG)
        self.addCleanup(errors.removeHandler, keep)
        logger = Logger.__new__(Logger)
        logger.error_log = errors
        logger.error("Error handling request %s", self.path)
        logger.warning("Bad request %s", self.path)
        logger.info("Request %s", self.path)
        logger.debug("Request %s", self.path)
        logger.critical("Request %s", self.path)
        logger.log(logging.ERROR, "Request %s", self.path)
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            logger.exception("Error handling request %s", self.path)
        text = "\n".join(keep.lines)
        self.assertEqual(len(keep.lines), 7)
        self.assertIn(f"/media/s/[redigido]/media/2026/11/{self.uid}/clip.mp4", text)
        self.assertNotIn(self.token, text)

    def test_a_token_in_a_query_string_is_redacted(self):
        # The frames' scripts read ?token= from the address (the sign-in), so the
        # page's own request carries it; access_token= is the same thing by another name.
        from config.logredact import redact

        self.assertEqual(
            redact("GET /embed/api/live/x/state/?token=eyJhbGci.SEGREDO&after=3 HTTP/1.1"),
            "GET /embed/api/live/x/state/?token=[redigido]&after=3 HTTP/1.1",
        )
        self.assertEqual(redact("/x/?a=1&access_token=SEGREDO"), "/x/?a=1&access_token=[redigido]")
        self.assertEqual(redact("token=SEGREDO&b=2"), "token=[redigido]&b=2")  # a bare query string
        self.assertEqual(redact("/x/?mytoken=1&token_type=bearer"), "/x/?mytoken=1&token_type=bearer")

    def test_the_access_and_error_logs_keep_a_query_token_out(self):
        Logger = _gunicorn_logger()

        class Keep(logging.Handler):
            def __init__(self):
                super().__init__()
                self.lines = []

            def emit(self, record):
                self.lines.append(record.getMessage())

        keep = Keep()
        names = (f"test.gunicorn.access.q.{self.uid}", f"test.gunicorn.error.q.{self.uid}")
        loggers = [logging.getLogger(name) for name in names]
        for each in loggers:
            each.addHandler(keep)
            each.setLevel(logging.DEBUG)
            self.addCleanup(each.removeHandler, keep)
        logger = Logger.__new__(Logger)
        logger.cfg = SimpleNamespace(
            accesslog="-", logconfig=None, logconfig_dict=None, logconfig_json=None, syslog=False,
            disable_redirect_access_to_syslog=False, access_log_format=GUNICORN_ACCESS_FORMAT,
        )
        logger.access_log, logger.error_log = loggers
        secret = "eyJhbGciOiJIUzI1NiJ9.SEGREDO-DA-QUERY.assinatura"
        uri = f"/embed/api/live/x/state/?token={secret}&after=3"
        environ = {
            "REQUEST_METHOD": "GET", "RAW_URI": uri, "PATH_INFO": "/embed/api/live/x/state/",
            "QUERY_STRING": f"token={secret}&after=3", "SERVER_PROTOCOL": "HTTP/1.1",
            "REMOTE_ADDR": "203.0.113.7", "HTTP_REFERER": f"https://escola.example.com/aula?token={secret}",
            "HTTP_USER_AGENT": "teste",
        }
        logger.access(SimpleNamespace(status="200 OK", sent=10, headers=[]), [], environ, timedelta(milliseconds=3))
        logger.error("Error handling request %s", uri)
        text = chr(10).join(keep.lines)
        self.assertIn("token=[redigido]", text)
        self.assertNotIn("SEGREDO-DA-QUERY", text)

    def test_the_console_filter_redacts_a_query_token(self):
        from config.logredact import TokenRedactionFilter

        record = logging.LogRecord("django.request", logging.WARNING, __file__, 1, "Not Found: %s",
                                   ("/x/?token=SEGREDO-DA-QUERY",), None)
        TokenRedactionFilter().filter(record)
        self.assertNotIn("SEGREDO-DA-QUERY", record.getMessage())
        self.assertIn("token=[redigido]", record.getMessage())

    def test_secret_path_segments_are_redacted(self):
        # The live's hook address carries the shared secret in the path, and the LTI
        # registration address carries its token; the segment goes, the rest stays.
        from config.logredact import redact

        self.assertEqual(
            redact("POST /live/hooks/SEGREDO-DO-HOOK/publish/ HTTP/1.1"),
            "POST /live/hooks/[redigido]/publish/ HTTP/1.1",
        )
        self.assertEqual(
            redact("GET /lti/register/eyJzaWduZWQ.SEGREDO-DO-REGISTRO/?openid_configuration=https://lms.example/x HTTP/1.1"),
            "GET /lti/register/[redigido]/?openid_configuration=https://lms.example/x HTTP/1.1",
        )
        self.assertEqual(redact("GET /live/hooks"), "GET /live/hooks")

    def test_the_lti_registration_token_in_a_query_is_redacted(self):
        from config.logredact import redact

        self.assertEqual(
            redact("GET /lti/register/x/?registration_token=SEGREDO-DO-LMS&openid_configuration=a HTTP/1.1"),
            "GET /lti/register/[redigido]/?registration_token=[redigido]&openid_configuration=a HTTP/1.1",
        )

    def test_the_events_ticket_is_redacted_and_other_t_parameters_are_not(self):
        # ?t= is the ticket of the live's events (apps/live/stream.py) and only there:
        # a video's time, or a t of any other address, stays as it is.
        from config.logredact import redact

        self.assertEqual(
            redact("GET /live/abcd/events/?t=TICKET-SEGREDO HTTP/1.1"),
            "GET /live/abcd/events/?t=[redigido] HTTP/1.1",
        )
        self.assertEqual(
            redact("GET /live/abcd/events/?after=3&t=TICKET-SEGREDO HTTP/1.1"),
            "GET /live/abcd/events/?after=3&t=[redigido] HTTP/1.1",
        )
        self.assertEqual(redact("GET /view/abcd/?t=95 HTTP/1.1"), "GET /view/abcd/?t=95 HTTP/1.1")
        self.assertEqual(redact("GET /embed/abcd/?start=12&t=95 HTTP/1.1"), "GET /embed/abcd/?start=12&t=95 HTTP/1.1")

    def test_the_gunicorn_logs_keep_the_hook_secret_the_ticket_and_the_registration_token_out(self):
        Logger = _gunicorn_logger()

        class Keep(logging.Handler):
            def __init__(self):
                super().__init__()
                self.lines = []

            def emit(self, record):
                self.lines.append(record.getMessage())

        keep = Keep()
        names = (f"test.gunicorn.access.s.{self.uid}", f"test.gunicorn.error.s.{self.uid}")
        loggers = [logging.getLogger(name) for name in names]
        for each in loggers:
            each.addHandler(keep)
            each.setLevel(logging.DEBUG)
            self.addCleanup(each.removeHandler, keep)
        logger = Logger.__new__(Logger)
        logger.cfg = SimpleNamespace(
            accesslog="-", logconfig=None, logconfig_dict=None, logconfig_json=None, syslog=False,
            disable_redirect_access_to_syslog=False, access_log_format=GUNICORN_ACCESS_FORMAT,
        )
        logger.access_log, logger.error_log = loggers
        uri = "/live/abcd/events/?t=TICKET-DO-EVENTO&x=1"
        hook = "/live/hooks/SEGREDO-DO-HOOK/publish/"
        registration = "/lti/register/SEGREDO-DO-REGISTRO/?registration_token=SEGREDO-DO-LMS"
        for path in (uri, hook, registration):
            environ = {
                "REQUEST_METHOD": "POST", "RAW_URI": path, "PATH_INFO": path.split("?")[0],
                "QUERY_STRING": path.partition("?")[2], "SERVER_PROTOCOL": "HTTP/1.1",
                "REMOTE_ADDR": "203.0.113.7", "HTTP_REFERER": "", "HTTP_USER_AGENT": "teste",
            }
            logger.access(SimpleNamespace(status="200 OK", sent=0, headers=[]), [], environ, timedelta(milliseconds=1))
            logger.error("Error handling request %s", path)
        text = chr(10).join(keep.lines)
        for secret in ("TICKET-DO-EVENTO", "SEGREDO-DO-HOOK", "SEGREDO-DO-REGISTRO", "SEGREDO-DO-LMS"):
            self.assertNotIn(secret, text)
        self.assertIn("/live/hooks/[redigido]/publish/", text)
        self.assertIn("?t=[redigido]&x=1", text)

    def test_the_uvicorn_access_log_keeps_the_ticket_out(self):
        # The events route is served by uvicorn in production (docker-compose.prod.yml),
        # whose access log does not pass through the Django console handler.
        import config.asgi  # noqa: F401 - attaches the redactor to uvicorn's loggers

        class Keep(logging.Handler):
            def __init__(self):
                super().__init__()
                self.lines = []

            def emit(self, record):
                self.lines.append(record.getMessage())

        keep = Keep()
        access = logging.getLogger("uvicorn.access")
        access.addHandler(keep)
        self.addCleanup(access.removeHandler, keep)
        record = access.makeRecord(
            "uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
            ("203.0.113.7:5000", "GET", "/live/abcd/events/?t=TICKET-DO-UVICORN", "1.1", 200), None,
        )
        access.handle(record)
        text = chr(10).join(keep.lines)
        self.assertNotIn("TICKET-DO-UVICORN", text)
        self.assertIn("?t=[redigido]", text)

    def test_the_purchase_hook_secret_is_redacted_and_its_key_is_not(self):
        # /api/integrations/hooks/<key>/<secret>/ (apps/integrations/urls.py): the
        # secret authenticates the sales platform's webhook; the key names the integration.
        from config.logredact import redact

        self.assertEqual(
            redact("POST /api/integrations/hooks/KEYPUBLICA/SEGREDO-DO-HOOK/ HTTP/1.1"),
            "POST /api/integrations/hooks/KEYPUBLICA/[redigido]/ HTTP/1.1",
        )

    def test_the_allauth_keys_of_e_mail_confirmation_and_password_reset_are_redacted(self):
        from config.logredact import redact

        self.assertEqual(
            redact("GET /accounts/confirm-email/CHAVE-DO-EMAIL/ HTTP/1.1"),
            "GET /accounts/confirm-email/[redigido]/ HTTP/1.1",
        )
        self.assertEqual(
            redact("GET /accounts/password/reset/key/MTIz-CHAVE-DO-RESET/ HTTP/1.1"),
            "GET /accounts/password/reset/key/MTIz-[redigido]/ HTTP/1.1",
        )
        # The page without a key is not a secret: it stays as it is.
        self.assertEqual(
            redact("GET /accounts/password/reset/key/done/ HTTP/1.1"),
            "GET /accounts/password/reset/key/done/ HTTP/1.1",
        )

    def test_the_purchase_signature_and_the_lti_hint_in_a_query_are_redacted(self):
        from config.logredact import redact

        self.assertEqual(
            redact("POST /api/integrations/hooks/K/S/?signature=ABC123&x=1 HTTP/1.1"),
            "POST /api/integrations/hooks/K/[redigido]/?signature=[redigido]&x=1 HTTP/1.1",
        )
        self.assertEqual(
            redact("GET /lti/login/?iss=https://lms&lti_message_hint=DICA-SECRETA&login_hint=u1 HTTP/1.1"),
            "GET /lti/login/?iss=https://lms&lti_message_hint=[redigido]&login_hint=u1 HTTP/1.1",
        )

    def test_the_console_keeps_the_token_out_of_a_refused_link(self):
        consoles = [handler for handler in logging.getLogger().handlers if isinstance(handler, logging.StreamHandler)]
        self.assertEqual(len(consoles), 1)
        stream = io.StringIO()
        self.addCleanup(consoles[0].setStream, consoles[0].setStream(stream))
        response = self.client.get(self.path)  # the token is not this item's: refused
        self.assertEqual(response.status_code, 404)
        logged = stream.getvalue()
        self.assertIn("Not Found: /media/s/[redigido]/", logged)
        self.assertNotIn(self.token, logged)
