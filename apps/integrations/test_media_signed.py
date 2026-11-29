"""The frame of a school plays a private video without any cookie.

The frame signs the person in with a header, and its player fetches the video,
the playlists and the segments without credentials. The links that
``play_info`` hands it carry the token of apps/media/signing.py, so they work
from a client that holds nothing but the URL.
"""
import shutil
import uuid
from pathlib import Path
from urllib.parse import urljoin

from django.conf import settings
from django.test import Client, override_settings
from django.urls import reverse

from apps.media import signing
from apps.media.models import Media

from .tests import IntegrationTestCase

CLIP = bytes(range(256)) * 4
SEGMENT = b"\x47" * 188 * 3


@override_settings(MEDIA_ACCEL_REDIRECT="")
class FrameFetchesSignedLinksTests(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.root = Path(settings.BASE_DIR) / ".test-media" / uuid.uuid4().hex
        override = override_settings(MEDIA_ROOT=str(self.root), DEBUG=False)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(shutil.rmtree, self.root, True)

        self.video = Media(owner=self.owner, title="Aula gravada", kind=Media.Kind.VIDEO,
                           state=Media.State.READY, visibility=Media.Visibility.PRIVATE,
                           width=1280, height=720, duration_seconds=60)
        base = f"media/2026/11/{self.video.uid}"
        self.video.file = f"{base}/clip.mp4"
        self.video.poster = f"{base}/poster.jpg"
        self.video.hls_playlist = f"{base}/hls/master.m3u8"
        self.video.save()
        self.write(f"{base}/clip.mp4", CLIP)
        self.write(f"{base}/poster.jpg", b"poster")
        self.write(f"{base}/hls/master.m3u8", b"#EXTM3U\n720p/index.m3u8\n")
        self.write(f"{base}/hls/720p/index.m3u8", b"#EXTM3U\n#EXTINF:2,\nseg_00000.ts\n#EXT-X-ENDLIST\n")
        self.write(f"{base}/hls/720p/seg_00000.ts", SEGMENT)

    def write(self, relative, data):
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def play_info(self, session):
        response = self.client.get(reverse("integrations:media_info", args=[self.video.uid]),
                                   headers={"Authorization": f"Bearer {session}"})
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def test_the_links_in_play_info_work_without_a_cookie(self):
        info = self.play_info(self.session())
        token = signing.token_for(self.video.uid)
        self.assertTrue(info["src"].startswith(f"/media/s/{token}/"))
        self.assertTrue(info["hls"].startswith(f"/media/s/{token}/"))
        self.assertTrue(info["poster"].startswith(f"/media/s/{token}/"))

        frame = Client()  # the player's own requests: no session, no header
        self.assertEqual(frame.get(info["src"], headers={"Range": "bytes=0-9"}).status_code, 206)
        self.assertEqual(frame.get(info["poster"]).status_code, 200)
        master = frame.get(info["hls"])
        self.assertEqual(master.status_code, 200)
        variant_url = urljoin(info["hls"], "720p/index.m3u8")
        self.assertEqual(frame.get(variant_url).status_code, 200)
        self.assertEqual(frame.get(urljoin(variant_url, "seg_00000.ts")).status_code, 200)

    def test_the_same_files_without_the_token_are_404(self):
        info = self.play_info(self.session())
        token = signing.token_for(self.video.uid)
        plain = Client()
        for signed in (info["src"], info["hls"], info["poster"]):
            self.assertEqual(plain.get(signed.replace(f"/s/{token}", "")).status_code, 404, signed)

    def test_someone_without_a_session_gets_no_links_at_all(self):
        response = self.client.get(reverse("integrations:media_info", args=[self.video.uid]))
        self.assertEqual(response.status_code, 404)
        self.assertNotIn(self.video.file.name, response.content.decode())
