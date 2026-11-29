"""Every page that lists or shows media gives a signed link only to someone who
may open that item (``access.can_view_media``), or to a school frame that was
granted it. Each test here is a place where that used to fail.
"""
from django.urls import reverse

from apps.live.models import Live
from apps.media import signing
from apps.media.models import Media, Playlist, PlaylistItem, Subtitle
from apps.users.models import User

from . import test_signed


class PlaylistEditTests(test_signed.SignedMediaTestCase):
    def setUp(self):
        super().setUp()
        self.playlist = Playlist.objects.create(title="Minha lista", owner=self.owner,
                                                visibility=Media.Visibility.PUBLIC)

    def test_an_entry_the_editor_cannot_open_gets_no_signed_link(self):
        stranger = User.objects.create_user(email="outro@example.com", password="x" * 20)
        hidden = self.make_item(Media.Visibility.PUBLIC, owner=stranger)
        PlaylistItem.objects.create(playlist=self.playlist, media=hidden, position=0)
        Media.objects.filter(pk=hidden.pk).update(visibility=Media.Visibility.PRIVATE, title="TITULO_OCULTO")
        self.client.force_login(self.owner)
        html = self.client.get(reverse("core:playlist_edit", args=[self.playlist.uid])).content.decode()
        self.assertNotIn(signing.token_for(hidden.uid), html)
        self.assertNotIn("TITULO_OCULTO", html)

    def test_the_owners_own_private_entry_keeps_its_thumbnail(self):
        own = self.make_item(Media.Visibility.PRIVATE)
        PlaylistItem.objects.create(playlist=self.playlist, media=own, position=0)
        self.client.force_login(self.owner)
        html = self.client.get(reverse("core:playlist_edit", args=[self.playlist.uid])).content.decode()
        self.assertIn(f"/media/s/{signing.token_for(own.uid)}/", html)


class LiveCardTests(test_signed.SignedMediaTestCase):
    def live_with(self, recording, status):
        return Live.objects.create(owner=self.owner, title="Aula ao vivo", status=status,
                                   visibility=Media.Visibility.PUBLIC, recording=recording)

    def test_a_public_live_with_a_private_recording_shows_no_signed_link_on_the_lives_page(self):
        recording = self.make_item(Media.Visibility.PRIVATE)
        self.live_with(recording, Live.Status.ENDED)
        html = self.client.get(reverse("live:lives")).content.decode()
        self.assertNotIn(signing.token_for(recording.uid), html)

    def test_a_public_live_with_a_private_recording_shows_no_signed_link_on_the_home(self):
        recording = self.make_item(Media.Visibility.PRIVATE)
        self.live_with(recording, Live.Status.LIVE)
        html = self.client.get(reverse("core:index")).content.decode()
        self.assertNotIn(signing.token_for(recording.uid), html)

    def test_the_owner_still_sees_the_recording_thumbnail(self):
        recording = self.make_item(Media.Visibility.PRIVATE)
        self.live_with(recording, Live.Status.ENDED)
        self.client.force_login(self.owner)
        html = self.client.get(reverse("live:lives")).content.decode()
        self.assertIn(signing.token_for(recording.uid), html)


class OwnerPagesTests(test_signed.SignedMediaTestCase):
    def test_the_edit_page_plays_with_signed_links(self):
        self.client.force_login(self.owner)
        html = self.client.get(reverse("core:media_edit", args=[self.private.uid])).content.decode()
        self.assertIn(f'data-src="/media/s/{signing.token_for(self.private.uid)}/', html)
        self.assertNotIn('data-src="/media/media/', html)

    def test_the_subtitles_page_plays_with_signed_links(self):
        Subtitle.objects.create(media=self.private, language="pt-br", file="")
        self.client.force_login(self.owner)
        url = reverse("core:subtitle_editor", args=[self.private.uid, "pt-br"])
        html = self.client.get(url).content.decode()
        self.assertIn(f'data-src="/media/s/{signing.token_for(self.private.uid)}/', html)
        self.assertNotIn('data-src="/media/media/', html)


class AdminLinkTests(test_signed.SignedMediaTestCase):
    def test_the_admin_offers_signed_links_and_no_plain_link_to_a_private_file(self):
        admin = User.objects.create_superuser(email="admin@example.com", password="x" * 20)
        self.client.force_login(admin)
        html = self.client.get(reverse("admin:media_media_change", args=[self.private.pk])).content.decode()
        self.assertIn(f"/media/s/{signing.token_for(self.private.uid)}/", html)
        self.assertNotIn(f'href="/media/media/2026/11/{self.private.uid}/clip.mp4"', html)
