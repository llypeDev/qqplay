"""Two schools of one owner (the same owner, two integrations): what one makes is
that school's alone in every route and every grant of the frame, and what the
studio does to it does not make it public."""
import json
import shutil
import tempfile
import time

from django.test import override_settings
from django.urls import reverse

from apps.live.models import Live
from apps.media.models import Media, Playlist
from apps.media.serializers import MediaUpdateSerializer

from . import tokens, webhooks
from .models import ContentRef, Integration, WebhookDelivery
from .tests import SITE, IntegrationTestCase

OTHER_SITE = "https://outra.example.com"


class TwoSchoolsTestCase(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        override = override_settings(MEDIA_ROOT=self.tmp, CELERY_TASK_ALWAYS_EAGER=False)
        override.enable()
        self.addCleanup(override.disable)

        self.school_a = self.integration  # origins: SITE
        self.school_b = Integration.objects.create(owner=self.owner, name="Outra escola", origins=OTHER_SITE)

        created = self.api("put", "lives/by-ref/aula-a/", self.school_a, {"title": "Aula da escola A"})
        self.assertEqual(created.status_code, 201, created.content)
        self.a_live_uid = created.json()["live"]["id"]

        self.a_media = Media.objects.create(
            owner=self.owner, title="Vídeo A", kind=Media.Kind.VIDEO, state=Media.State.READY,
            visibility=Media.Visibility.PRIVATE,
        )
        ContentRef.objects.create(
            integration=self.school_a, kind=ContentRef.Kind.MEDIA, external_id="media-a", media=self.a_media,
        )
        made = self.api("put", "playlists/by-ref/pl-a/", self.school_a, {"title": "Lista A", "items": [self.a_media.uid]})
        self.assertEqual(made.status_code, 201, made.content)
        self.a_playlist = Playlist.objects.get(uid=made.json()["playlist"]["id"])

    def api(self, method, path, school, data=None, raw=None, content_type="application/json"):
        now = int(time.time())
        token = tokens.sign({"scope": "api", "iat": now, "exp": now + 300}, school)
        headers = {"Authorization": f"Bearer {token}"}
        url = f"/api/integrations/v1/{path}"
        if method == "get":
            return self.client.get(url, headers=headers)
        if raw is not None:
            return getattr(self.client, method)(url, data=raw, content_type=content_type, headers=headers)
        body = json.dumps(data) if data is not None else ""
        return getattr(self.client, method)(url, data=body, content_type="application/json", headers=headers)


class RouteIsolationTests(TwoSchoolsTestCase):
    def test_the_lists_show_a_schools_content_only_to_that_school(self):
        lives_b = self.api("get", "lives/", self.school_b).json()["lives"]
        self.assertNotIn(self.a_live_uid, [live["id"] for live in lives_b])
        lives_a = self.api("get", "lives/", self.school_a).json()["lives"]
        self.assertIn(self.a_live_uid, [live["id"] for live in lives_a])

        videos_b = self.api("get", "videos/", self.school_b).json()["videos"]
        self.assertNotIn(self.a_media.uid, [video["id"] for video in videos_b])
        videos_a = self.api("get", "videos/", self.school_a).json()["videos"]
        self.assertIn(self.a_media.uid, [video["id"] for video in videos_a])

    def test_b_cannot_read_the_encoder_key_of_a_live(self):
        response = self.api("get", f"lives/{self.a_live_uid}/", self.school_b)
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("key", response.content.decode())

    def test_b_cannot_change_end_delete_or_read_attendance_of_a_live(self):
        url_path = f"lives/{self.a_live_uid}/"
        self.assertEqual(self.api("patch", url_path, self.school_b, {"title": "Roubada"}).status_code, 404)
        self.assertEqual(self.api("post", f"{url_path}end/", self.school_b).status_code, 404)
        self.assertEqual(self.api("get", f"{url_path}attendance/", self.school_b).status_code, 404)
        self.assertEqual(self.api("delete", url_path, self.school_b).status_code, 404)
        self.assertEqual(Live.objects.get(uid=self.a_live_uid).title, "Aula da escola A")

    def test_b_cannot_see_the_progress_of_a_videos_of_a(self):
        self.assertEqual(self.api("get", f"videos/{self.a_media.uid}/progress/", self.school_b).status_code, 404)
        self.assertEqual(self.api("get", f"videos/{self.a_media.uid}/progress/", self.school_a).status_code, 200)

    def test_b_cannot_reach_a_schools_media_item_by_its_uid(self):
        self.assertEqual(self.api("get", f"media/{self.a_media.uid}/", self.school_b).status_code, 404)
        self.assertEqual(self.api("get", "media/by-ref/media-a/", self.school_b).status_code, 404)

    def test_the_owners_own_live_is_still_shared_by_its_integrations(self):
        response = self.api("get", f"lives/{self.live.uid}/", self.school_b)
        self.assertEqual(response.status_code, 200)


class PlaylistIsolationTests(TwoSchoolsTestCase):
    def test_playlist_items_stay_with_their_school(self):
        self.assertEqual(self.api("get", "playlists/by-ref/pl-a/", self.school_b).status_code, 404)
        listed_b = self.api("get", "playlists/", self.school_b).json()["playlists"]
        self.assertNotIn("pl-a", [row["external_id"] for row in listed_b])
        # B cannot put A's media item in a playlist of its own.
        refused = self.api("put", "playlists/by-ref/pl-b/", self.school_b,
                           {"title": "Minha", "items": [self.a_media.uid]})
        self.assertEqual((refused.status_code, refused.json()["code"]), (400, "invalid_items"))
        self.assertEqual(self.api("get", "playlists/by-ref/pl-a/", self.school_a).status_code, 200)


class GrantsTests(TwoSchoolsTestCase):
    def test_the_frame_grants_a_schools_live_and_video_to_that_school_only(self):
        a_live = Live.objects.get(uid=self.a_live_uid)
        self.assertTrue(self.school_a.grants_live(a_live))
        self.assertFalse(self.school_b.grants_live(a_live))
        self.assertTrue(self.school_a.grants_media(self.a_media))
        self.assertFalse(self.school_b.grants_media(self.a_media))

    def test_the_owners_own_objects_are_still_granted_to_both(self):
        self.assertTrue(self.school_a.grants_live(self.live))
        self.assertTrue(self.school_b.grants_live(self.live))

    def test_a_student_of_b_does_not_open_a_live_of_a_in_the_frame(self):
        session_b = self.sign_in_student(self.school_b, OTHER_SITE)
        response = self.client.get(
            reverse("integrations:live_state", args=[self.a_live_uid]),
            headers={"Authorization": f"Bearer {session_b}"},
        )
        self.assertEqual(response.status_code, 404)

    def test_a_student_of_a_opens_the_live_of_a_in_the_frame(self):
        session_a = self.sign_in_student(self.school_a, SITE)
        response = self.client.get(
            reverse("integrations:live_state", args=[self.a_live_uid]),
            headers={"Authorization": f"Bearer {session_a}"},
        )
        self.assertEqual(response.status_code, 200)

    def test_a_student_of_b_does_not_open_a_video_of_a_in_the_frame(self):
        response = self.client.get(reverse("core:embed", args=[self.a_media.uid]), {"school": self.school_b.key})
        self.assertNotEqual(response.status_code, 200)

    def test_news_of_a_live_of_a_goes_to_a_only(self):
        self.school_a.webhook_url = f"{SITE}/hook"
        self.school_a.save(update_fields=["webhook_url"])
        self.school_b.webhook_url = f"{OTHER_SITE}/hook"
        self.school_b.save(update_fields=["webhook_url"])
        webhooks.notify(Live.objects.get(uid=self.a_live_uid), "live.started")
        self.assertEqual(set(WebhookDelivery.objects.values_list("integration_id", flat=True)), {self.school_a.pk})

    def sign_in_student(self, school, origin):
        claims = {"sub": "7", "name": "Aluna"}
        response = self.client.post(
            reverse("integrations:session"),
            json.dumps({"token": self.token(integration=school, **claims), "origin": origin}),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["session"]


class OldRouteFieldTests(TwoSchoolsTestCase):
    def test_a_school_live_stays_private_and_in_its_classes_through_the_old_route(self):
        url_path = f"lives/{self.a_live_uid}/"
        public = self.api("patch", url_path, self.school_a, {"visibility": "public"})
        self.assertEqual((public.status_code, public.json()["field"]), (400, "visibility"))
        classes = self.api("patch", url_path, self.school_a, {"classes": ["Turma X"]})
        self.assertEqual((classes.status_code, classes.json()["field"]), (400, "classes"))
        same = self.api("patch", url_path, self.school_a, {"visibility": "private", "classes": [], "title": "Nova"})
        self.assertEqual(same.status_code, 200, same.content)
        self.assertEqual(Live.objects.get(uid=self.a_live_uid).visibility, Media.Visibility.PRIVATE)

    def test_the_owners_own_live_can_still_be_made_public_through_the_old_route(self):
        response = self.api("patch", f"lives/{self.live.uid}/", self.school_a, {"visibility": "public"})
        self.assertEqual(response.status_code, 200, response.content)


class StudioTests(TwoSchoolsTestCase):
    def test_the_studio_cannot_make_a_school_video_public(self):
        self.client.force_login(self.owner)
        response = self.client.post(reverse("core:media_edit", args=[self.a_media.uid]), {
            "action": "details", "title": "Vídeo A editado", "description": "", "category": "",
            "visibility": "public",
        })
        self.assertEqual(response.status_code, 302)
        self.a_media.refresh_from_db()
        self.assertEqual((self.a_media.title, self.a_media.visibility), ("Vídeo A editado", "private"))

    def test_the_studio_cannot_make_a_school_playlist_public(self):
        self.client.force_login(self.owner)
        self.client.post(reverse("core:playlist_edit", args=[self.a_playlist.uid]), {
            "action": "rename", "title": "Lista A", "description": "", "visibility": "public",
        })
        self.a_playlist.refresh_from_db()
        self.assertEqual(self.a_playlist.visibility, Media.Visibility.PRIVATE)

    def test_the_studio_cannot_change_a_school_live(self):
        classed = self.api("put", "lives/by-ref/aula-a/", self.school_a,
                           {"title": "Aula da escola A", "classes": ["Turma A"]})
        self.assertEqual(classed.status_code, 200, classed.content)
        self.client.force_login(self.owner)
        response = self.client.post(reverse("live:edit", args=[self.a_live_uid]), {
            "title": "Aula editada", "description": "", "visibility": "public", "category": "",
            "scheduled_for_iso": "", "record": "on", "chat_enabled": "on", "groups": "Turma X",
        })
        self.assertEqual(response.status_code, 302, "the form was accepted, so the check below means something")
        live = Live.objects.get(uid=self.a_live_uid)
        self.assertEqual(live.visibility, Media.Visibility.PRIVATE)
        self.assertEqual(live.group_list, ["turma a"], "the classes stay the school's (stored in lower case)")

    def test_the_api_refuses_a_visibility_change_of_a_school_video(self):
        serializer = MediaUpdateSerializer(instance=self.a_media, data={"visibility": "public"}, partial=True)
        self.assertFalse(serializer.is_valid())
        self.assertIn("visibility", serializer.errors)

    def test_the_owners_own_video_can_still_change_its_visibility(self):
        mine = Media.objects.create(owner=self.owner, title="Meu", kind=Media.Kind.VIDEO, state=Media.State.READY)
        serializer = MediaUpdateSerializer(instance=mine, data={"visibility": "public"}, partial=True)
        self.assertTrue(serializer.is_valid(), serializer.errors)


class ResyncStaysPrivateTests(TwoSchoolsTestCase):
    def test_a_resync_puts_a_made_public_playlist_and_its_videos_back_private(self):
        Playlist.objects.filter(pk=self.a_playlist.pk).update(visibility=Media.Visibility.PUBLIC)
        Media.objects.filter(pk=self.a_media.pk).update(visibility=Media.Visibility.PUBLIC)
        response = self.api("put", "playlists/by-ref/pl-a/", self.school_a,
                            {"title": "Lista A", "items": [self.a_media.uid]})
        self.assertEqual(response.status_code, 200, response.content)
        self.a_playlist.refresh_from_db()
        self.a_media.refresh_from_db()
        self.assertEqual((self.a_playlist.visibility, self.a_media.visibility), ("private", "private"))

    def test_a_resync_puts_a_made_public_live_back_private(self):
        Live.objects.filter(uid=self.a_live_uid).update(visibility=Media.Visibility.PUBLIC)
        response = self.api("put", "lives/by-ref/aula-a/", self.school_a, {"title": "Aula da escola A"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Live.objects.get(uid=self.a_live_uid).visibility, "private")
