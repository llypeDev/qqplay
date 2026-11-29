"""The school's content API (content_api.py): uploads in parts, media items,
playlists and lives, each found by the school's external id, and kept in step
however many times the school sends them."""
import io
import json
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.exceptions import SuspiciousFileOperation
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework.test import APIClient

from apps.live import tasks as live_tasks
from apps.live.models import Live
from apps.media.models import Media, Playlist, PlaylistItem, Subtitle, SubtitleCue
from apps.media.tasks import process_media
from apps.uploader.models import UploadSession
from apps.uploader import services
from apps.uploader.services import UploadRefused
from apps.uploader.tasks import purge

from . import content_api, tokens
from .models import ApiUpload, ContentRef, ExternalIdentity, Integration, WebhookDelivery
from .tests import SITE, IntegrationTestCase, make_user

MB = 1024 * 1024


class ContentApiTestCase(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        override = override_settings(MEDIA_ROOT=self.tmp, CELERY_TASK_ALWAYS_EAGER=False)
        override.enable()
        self.addCleanup(override.disable)

    def api_token(self, integration=None, **claims):
        now = int(timezone.now().timestamp())
        data = {"scope": "api", "iat": now, "exp": now + 300, **claims}
        return tokens.sign(data, integration or self.integration)

    def api(self, method, path, data=None, raw=None, token=None, content_type="application/json"):
        headers = {"Authorization": f"Bearer {token or self.api_token()}"}
        url = f"/api/integrations/v1/{path}"
        if method == "get":
            return self.client.get(url, headers=headers)
        if raw is not None:
            return getattr(self.client, method)(url, data=raw, content_type=content_type, headers=headers)
        body = json.dumps(data) if data is not None else ""
        return getattr(self.client, method)(url, data=body, content_type="application/json", headers=headers)

    def make_media(self, title="Aula", kind=Media.Kind.VIDEO, state=Media.State.READY, owner=None):
        media = Media.objects.create(
            owner=owner or self.owner, title=title, kind=kind, state=state,
            visibility=Media.Visibility.PUBLIC,
        )
        if owner in (None, self.owner):  # made through this integration, so it has its link
            ContentRef.objects.create(
                integration=self.integration, kind=ContentRef.Kind.MEDIA,
                external_id=f"media-{media.uid}", media=media,
            )
        return media

    def start(self, external="aula-1", kind="video", filename="aula.mp4", total=2 * MB, chunk=MB, **extra):
        body = {
            "external_id": external, "kind": kind, "title": "Aula 1", "filename": filename,
            "total_size": total, "chunk_size": chunk, **extra,
        }
        return self.api("post", "media/uploads/", body)

    def send(self, upload_id, index, payload):
        return self.api("put", f"media/uploads/{upload_id}/chunk/?index={index}", raw=payload,
                        content_type="application/octet-stream")

    def upload_all(self, external="aula-1", filename="aula.mp4", kind="video", fill=b"a"):
        started = self.start(external=external, filename=filename, kind=kind)
        self.assertEqual(started.status_code, 201, started.content)
        upload_id = started.json()["upload_id"]
        for index in (0, 1):
            self.assertEqual(self.send(upload_id, index, fill * MB).status_code, 200)
        return upload_id

    def complete(self, upload_id):
        return self.api("post", f"media/uploads/{upload_id}/complete/")


class UploadTests(ContentApiTestCase):
    def test_a_video_in_parts_reaches_ready(self):
        started = self.start(total=2 * MB)
        self.assertEqual(started.status_code, 201, started.content)
        self.assertEqual(set(started.json()), {"upload_id", "chunk_size", "next_index"})
        upload_id = started.json()["upload_id"]

        self.assertEqual(self.send(upload_id, 0, b"a" * MB).json(), {"next_index": 1})
        self.assertEqual(self.send(upload_id, 1, b"b" * MB).json(), {"next_index": 2})
        response = self.complete(upload_id)
        self.assertEqual(response.status_code, 201, response.content)

        item = response.json()["media"]
        self.assertEqual((item["external_id"], item["state"], item["visibility"]), ("aula-1", "pending", "private"))
        media = Media.objects.get(uid=item["id"])
        self.assertEqual((media.owner, media.kind, media.size_bytes), (self.owner, "video", 2 * MB))
        self.assertTrue(ContentRef.objects.filter(integration=self.integration, kind="media", media=media).exists())

        with mock.patch("apps.media.tasks._run"):  # the encoder, simulated
            self.assertEqual(process_media(str(media.pk)), "ready")
        ready = self.api("get", "media/by-ref/aula-1/").json()["media"]
        self.assertEqual(ready["state"], "ready")
        self.assertEqual(
            ready["embed_url"],
            settings.SITE_URL + reverse("core:embed", args=[media.uid]) + f"?school={self.integration.key}",
        )

    def test_a_dropped_connection_resumes_where_it_stopped(self):
        upload_id = self.start().json()["upload_id"]
        self.send(upload_id, 0, b"a" * MB)
        status = self.api("get", f"media/uploads/{upload_id}/").json()
        self.assertEqual(status, {"upload_id": upload_id, "received": MB, "next_index": 1, "total_size": 2 * MB, "refused": None})

    def test_a_part_out_of_order_is_refused(self):
        upload_id = self.start().json()["upload_id"]
        response = self.send(upload_id, 1, b"x" * MB)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json(), {
            "code": "out_of_order", "message": response.json()["message"], "expected_index": 0,
        })

    def test_complete_before_every_part_is_refused(self):
        upload_id = self.start().json()["upload_id"]
        response = self.complete(upload_id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "incomplete")
        self.assertEqual(response.json()["received_bytes"], 0)

    def test_a_document_is_a_pdf_and_reaches_ready_without_hls(self):
        upload_id = self.start(kind="document", filename="guia.pdf", total=MB, chunk=MB).json()["upload_id"]
        self.assertEqual(self.send(upload_id, 0, b"%PDF-1.4 " + b"x" * (MB - 9)).status_code, 200)
        response = self.complete(upload_id)
        self.assertEqual(response.status_code, 201, response.content)
        media = Media.objects.get(uid=response.json()["media"]["id"])
        self.assertEqual(media.kind, "document")
        self.assertEqual(process_media(str(media.pk)), "ready")
        media.refresh_from_db()
        self.assertEqual((media.state, media.hls_playlist), ("ready", ""))

        refused = self.start(external="aula-9", kind="document", filename="aula.mp4")
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.json()["field"], "kind")

    def test_a_media_item_under_an_id_refuses_a_second_upload_unless_failed(self):
        upload_id = self.upload_all()
        self.assertEqual(self.complete(upload_id).status_code, 201)
        response = self.start()
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "exists")
        self.assertEqual(response.json()["media"]["external_id"], "aula-1")

        Media.objects.filter(owner=self.owner).update(state=Media.State.FAILED, failure_reason="encoder")
        self.assertEqual(self.start().status_code, 201)

    def test_a_failed_item_is_replaced_in_place_and_keeps_its_playlists(self):
        first = self.complete(self.upload_all(fill=b"a")).json()["media"]["id"]
        playlist = self.api("put", "playlists/by-ref/curso/", {"title": "Curso", "items": [first]})
        self.assertEqual(playlist.status_code, 201)
        Media.objects.filter(uid=first).update(state=Media.State.FAILED, failure_reason="encoder")

        second_id = self.upload_all(fill=b"c")
        response = self.complete(second_id)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["media"]["id"], first)
        self.assertEqual(response.json()["media"]["state"], "pending")
        self.assertEqual(ContentRef.objects.filter(external_id="aula-1", kind="media").count(), 1)
        self.assertEqual(PlaylistItem.objects.filter(playlist__title="Curso", media__uid=first).count(), 1)
        media = Media.objects.get(uid=first)
        with media.file.open("rb") as handle:
            self.assertEqual(handle.read(1), b"c")
        self.assertEqual(media.failure_reason, "")

    def test_two_completions_racing_for_one_id_make_one_media_item(self):
        first_id = self.upload_all()
        second_id = self.upload_all()  # both started before either finished
        self.assertEqual(self.complete(first_id).status_code, 201)

        real = content_api._ref
        calls = []

        def blind_once(*args, **kwargs):  # the second request does not see the first yet
            calls.append(1)
            return None if len(calls) == 1 else real(*args, **kwargs)

        with mock.patch.object(content_api, "_ref", side_effect=blind_once):
            response = self.complete(second_id)
        self.assertEqual(response.status_code, 409, response.content)
        self.assertEqual(response.json()["code"], "exists")
        self.assertEqual(Media.objects.filter(title="Aula 1", owner=self.owner).count(), 1)

    def test_bad_upload_requests_are_refused_with_the_field(self):
        cases = [
            ({"external_id": "a b", "kind": "video", "title": "x", "filename": "a.mp4", "total_size": MB}, "external_id"),
            ({"external_id": "a", "kind": "image", "title": "x", "filename": "a.mp4", "total_size": MB}, "kind"),
            ({"external_id": "a", "kind": "video", "title": "  ", "filename": "a.mp4", "total_size": MB}, "title"),
            ({"external_id": "a", "kind": "video", "title": "x", "filename": "a.mp4", "total_size": 0}, "total_size"),
            ({"external_id": "a", "kind": "video", "title": "x", "filename": "a.mp4", "total_size": MB,
              "chunk_size": 512}, "chunk_size"),
        ]
        for body, field in cases:
            response = self.api("post", "media/uploads/", body)
            self.assertEqual(response.status_code, 400, body)
            self.assertEqual(response.json()["field"], field)

        too_big = self.start(total=4 * 1024 * MB + 1)
        self.assertEqual((too_big.status_code, too_big.json()["code"]), (413, "too_large"))

    def test_cancelling_removes_the_session_and_its_bytes(self):
        upload_id = self.start().json()["upload_id"]
        self.send(upload_id, 0, b"a" * MB)
        part_dir = UploadSession.objects.get(pk=upload_id).part_dir
        self.assertTrue(part_dir.exists())
        self.assertEqual(self.api("delete", f"media/uploads/{upload_id}/").status_code, 204)
        self.assertFalse(part_dir.exists())
        self.assertFalse(ApiUpload.objects.filter(session_id=upload_id).exists())

    def test_stale_uploads_are_purged_with_their_link(self):
        upload_id = self.start().json()["upload_id"]
        UploadSession.objects.filter(pk=upload_id).update(updated_at=timezone.now() - timedelta(hours=48))
        self.assertEqual(purge(24), 1)
        self.assertFalse(ApiUpload.objects.exists())

    def test_another_integration_cannot_see_or_finish_the_upload(self):
        upload_id = self.upload_all()
        other = Integration.objects.create(owner=make_user("outra@example.com"), name="Outra", origins=SITE)
        token = self.api_token(integration=other)
        self.assertEqual(self.api("get", f"media/uploads/{upload_id}/", token=token).status_code, 404)
        self.assertEqual(self.api("post", f"media/uploads/{upload_id}/complete/", token=token).status_code, 404)

    def test_the_browser_cannot_finish_a_schools_upload(self):
        upload_id = self.upload_all()
        browser = APIClient()
        browser.force_authenticate(self.owner)
        response = browser.post(f"/api/v1/uploads/{upload_id}/complete/", {"title": "por fora"}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(Media.objects.filter(title="por fora").exists())


class MediaItemTests(ContentApiTestCase):
    def test_patch_changes_the_title_and_the_description(self):
        media = self.make_media("Antigo")
        response = self.api("patch", f"media/{media.uid}/", {"title": "Novo", "description": "Sobre"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["media"]["title"], "Novo")
        media.refresh_from_db()
        self.assertEqual((media.title, media.description), ("Novo", "Sobre"))
        self.assertEqual(self.api("patch", f"media/{media.uid}/", {"title": "  "}).status_code, 400)

    def test_deleting_a_video_forgets_its_completion_news_only(self):
        media = self.make_media("Vídeo")
        other = self.make_media("Outro")
        student = ExternalIdentity.objects.create(
            integration=self.integration, external_id="42", user=make_user("aluna@example.com"), name="Ana",
        )
        WebhookDelivery.objects.create(
            integration=self.integration, event="video.completed", url=SITE,
            subject=f"{media.uid}:{student.pk}",
        )
        kept = WebhookDelivery.objects.create(
            integration=self.integration, event="video.completed", url=SITE, subject=f"{other.uid}:{student.pk}",
        )
        WebhookDelivery.objects.create(integration=self.integration, event="live.started", url=SITE, subject=media.uid)
        self.assertEqual(self.api("delete", f"media/{media.uid}/").status_code, 204)
        self.assertFalse(Media.objects.filter(uid=media.uid).exists())
        self.assertEqual(list(WebhookDelivery.objects.values_list("pk", flat=True).order_by("pk")),
                         [kept.pk, WebhookDelivery.objects.get(event="live.started").pk])

    def test_a_media_item_is_found_by_its_external_id_and_by_its_uid(self):
        upload_id = self.upload_all()
        uid = self.complete(upload_id).json()["media"]["id"]
        by_ref = self.api("get", "media/by-ref/aula-1/").json()["media"]
        by_uid = self.api("get", f"media/{uid}/").json()["media"]
        self.assertEqual(by_ref, by_uid)
        self.assertEqual(by_uid["external_id"], "aula-1")
        self.assertEqual(self.api("get", "media/by-ref/nao-existe/").status_code, 404)

    def test_an_unknown_uid_is_not_found(self):
        self.assertEqual(self.api("get", "media/nao-existe/").status_code, 404)
        self.assertEqual(self.api("delete", "media/nao-existe/").status_code, 404)

    def test_subtitles_are_replaced_and_removed(self):
        media = self.make_media()
        vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.500\nOlá\n\n00:00:03.000 --> 00:00:04.000\nSegunda\n"
        response = self.api("put", f"media/{media.uid}/subtitles/pt-BR/", raw=vtt.encode("utf-8"),
                            content_type="text/vtt")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {"lang": "pt-br", "cues": 2})
        self.assertEqual(SubtitleCue.objects.filter(subtitle__media=media).count(), 2)

        srt = "1\n00:00:01,000 --> 00:00:02,000\nSó uma\n"
        self.api("put", f"media/{media.uid}/subtitles/pt-br/", raw=srt.encode(), content_type="text/plain")
        self.assertEqual(Subtitle.objects.filter(media=media).count(), 1)
        self.assertEqual(SubtitleCue.objects.filter(subtitle__media=media).count(), 1)

        self.assertEqual(self.api("delete", f"media/{media.uid}/subtitles/pt-br/").status_code, 204)
        self.assertFalse(Subtitle.objects.filter(media=media).exists())

    def test_bad_subtitles_are_refused(self):
        media = self.make_media()
        url = f"media/{media.uid}/subtitles/pt-br/"
        self.assertEqual(self.api("put", url, raw=b"isto nao e legenda", content_type="text/vtt").status_code, 400)
        self.assertEqual(self.api("put", f"media/{media.uid}/subtitles/p/", raw=b"x").status_code, 400)
        too_big = self.api("put", url, raw=b"x" * (MB + 1), content_type="text/vtt")
        self.assertEqual((too_big.status_code, too_big.json()["code"]), (413, "too_large"))


class PlaylistTests(ContentApiTestCase):
    def put_playlist(self, items, external="curso-1", title="Curso 1", **extra):
        return self.api("put", f"playlists/by-ref/{external}/", {"title": title, "items": items, **extra})

    def test_a_playlist_takes_its_items_in_order_and_replaces_them(self):
        a, b, c = (self.make_media(name) for name in ("A", "B", "C"))
        created = self.put_playlist([a.uid, b.uid, c.uid], description="Módulo 1")
        self.assertEqual(created.status_code, 201, created.content)
        playlist = created.json()["playlist"]
        self.assertEqual([(i["id"], i["position"]) for i in playlist["items"]], [(a.uid, 0), (b.uid, 1), (c.uid, 2)])
        self.assertEqual((playlist["visibility"], playlist["external_id"]), ("private", "curso-1"))
        self.assertEqual(playlist["url"], settings.SITE_URL + reverse("core:playlist", args=[playlist["id"]]))

        replaced = self.put_playlist([c.uid, a.uid])
        self.assertEqual(replaced.status_code, 200)
        self.assertEqual([i["id"] for i in replaced.json()["playlist"]["items"]], [c.uid, a.uid])
        self.assertFalse(PlaylistItem.objects.filter(media=b).exists())
        self.assertTrue(Media.objects.filter(pk=b.pk).exists())

    def test_sending_the_same_playlist_again_changes_nothing(self):
        a, b = self.make_media("A"), self.make_media("B")
        self.put_playlist([a.uid, b.uid])
        before = list(PlaylistItem.objects.order_by("pk").values_list("pk", "media_id", "position"))
        again = self.put_playlist([a.uid, b.uid])
        self.assertEqual(again.status_code, 200)
        self.assertEqual(list(PlaylistItem.objects.order_by("pk").values_list("pk", "media_id", "position")), before)
        self.assertEqual(Playlist.objects.count(), 1)

    def test_items_of_any_kind_and_an_empty_list(self):
        audio = self.make_media("Áudio", kind=Media.Kind.AUDIO)
        pdf = self.make_media("Guia", kind=Media.Kind.DOCUMENT)
        response = self.put_playlist([audio.uid, pdf.uid])
        self.assertEqual([i["kind"] for i in response.json()["playlist"]["items"]], ["audio", "document"])
        empty = self.put_playlist([])
        self.assertEqual((empty.status_code, empty.json()["playlist"]["items"]), (200, []))

    def test_items_must_be_the_owners_media_and_appear_once(self):
        mine = self.make_media("Minha")
        theirs = self.make_media("Dela", owner=make_user("outra@example.com"))
        response = self.put_playlist([mine.uid, "nao-existe", theirs.uid])
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_items")
        self.assertEqual(sorted(response.json()["invalid"]), sorted(["nao-existe", theirs.uid]))
        repeated = self.put_playlist([mine.uid, mine.uid])
        self.assertEqual((repeated.status_code, repeated.json()["code"]), (400, "duplicate_items"))
        self.assertEqual(self.put_playlist("abc").status_code, 400)
        self.assertFalse(Playlist.objects.exists())

    def test_deleting_a_playlist_keeps_its_media(self):
        media = self.make_media()
        self.put_playlist([media.uid])
        self.assertEqual(self.api("delete", "playlists/by-ref/curso-1/").status_code, 204)
        self.assertFalse(Playlist.objects.exists())
        self.assertTrue(Media.objects.filter(pk=media.pk).exists())
        self.assertEqual(self.api("get", "playlists/by-ref/curso-1/").status_code, 404)

    def test_the_integrations_playlists_are_listed_200_at_a_time(self):
        self.put_playlist([], external="curso-1")
        self.put_playlist([], external="curso-2")
        listed = self.api("get", "playlists/").json()
        self.assertEqual((listed["total"], listed["page"]), (2, 1))
        self.assertEqual({p["external_id"] for p in listed["playlists"]}, {"curso-1", "curso-2"})


class LiveTests(ContentApiTestCase):
    def test_a_live_is_created_then_updated_by_its_external_id(self):
        created = self.api("put", "lives/by-ref/aula-ao-vivo/", {
            "title": "Revisão", "scheduled_for": "2026-11-20T19:00:00-03:00", "classes": ["turma-a"],
        })
        self.assertEqual(created.status_code, 201, created.content)
        live = created.json()["live"]
        self.assertEqual(live["visibility"], "private")
        self.assertEqual(live["classes"], ["turma-a"])
        self.assertEqual(live["stream"]["key"], Live.objects.get(uid=live["id"]).encoder_key)

        updated = self.api("put", "lives/by-ref/aula-ao-vivo/", {"title": "Revisão 2"})
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["live"]["id"], live["id"])
        self.assertEqual(updated.json()["live"]["title"], "Revisão 2")
        # PUT replaces: the fields left out go back to their defaults.
        self.assertIsNone(updated.json()["live"]["scheduled_for"])
        self.assertEqual(updated.json()["live"]["classes"], [])
        self.assertEqual(Live.objects.filter(owner=self.owner, title__startswith="Revis").count(), 1)

        self.assertEqual(self.api("get", "lives/by-ref/aula-ao-vivo/").json()["live"]["id"], live["id"])

    def test_sending_the_same_live_again_changes_nothing(self):
        body = {"title": "Mesma", "classes": ["turma-a"], "chat": False}
        first = self.api("put", "lives/by-ref/repetida/", body)
        before = Live.objects.count()
        again = self.api("put", "lives/by-ref/repetida/", body)
        self.assertEqual((first.status_code, again.status_code), (201, 200))
        self.assertEqual(again.json()["live"]["id"], first.json()["live"]["id"])
        self.assertEqual(Live.objects.count(), before)

    def test_bad_live_requests_are_refused(self):
        self.assertEqual(self.api("put", "lives/by-ref/x/", {}).status_code, 400)
        refused = self.api("put", "lives/by-ref/x/", {"title": "X", "visibility": "secreta"})
        self.assertEqual((refused.status_code, refused.json()["code"]), (400, "invalid"))
        self.assertFalse(ContentRef.objects.filter(external_id="x", kind="live").exists())

    def test_a_live_on_air_is_not_deleted(self):
        self.api("put", "lives/by-ref/ao-ar/", {"title": "No ar"})
        Live.objects.filter(title="No ar").update(status=Live.Status.LIVE)
        response = self.api("delete", "lives/by-ref/ao-ar/")
        self.assertEqual((response.status_code, response.json()["code"]), (409, "on_air"))
        Live.objects.filter(title="No ar").update(status=Live.Status.SCHEDULED)
        self.assertEqual(self.api("delete", "lives/by-ref/ao-ar/").status_code, 204)
        self.assertEqual(self.api("get", "lives/by-ref/ao-ar/").status_code, 404)

    def test_two_requests_racing_for_one_id_make_one_live(self):
        self.assertEqual(self.api("put", "lives/by-ref/dup/", {"title": "Primeira"}).status_code, 201)
        before = Live.objects.count()

        real = content_api._ref
        calls = []

        def blind_once(*args, **kwargs):
            calls.append(1)
            return None if len(calls) == 1 else real(*args, **kwargs)

        with mock.patch.object(content_api, "_ref", side_effect=blind_once):
            response = self.api("put", "lives/by-ref/dup/", {"title": "Segunda"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Live.objects.count(), before)
        self.assertEqual(ContentRef.objects.filter(external_id="dup", kind="live").count(), 1)
        self.assertEqual(Live.objects.get(uid=response.json()["live"]["id"]).title, "Segunda")


class IsolationTests(ContentApiTestCase):
    def test_each_integration_has_its_own_objects_under_the_same_ids(self):
        other = Integration.objects.create(owner=make_user("outra@example.com"), name="Outra", origins=SITE)
        other_token = self.api_token(integration=other)

        ours = self.api("put", "lives/by-ref/mesmo/", {"title": "Nossa"})
        theirs = self.api("put", "lives/by-ref/mesmo/", {"title": "Deles"}, token=other_token)
        self.assertEqual((ours.status_code, theirs.status_code), (201, 201))
        self.assertNotEqual(ours.json()["live"]["id"], theirs.json()["live"]["id"])

        self.api("delete", "lives/by-ref/mesmo/", token=other_token)
        self.assertEqual(self.api("get", "lives/by-ref/mesmo/").json()["live"]["title"], "Nossa")
        self.assertEqual(self.api("get", "lives/by-ref/mesmo/", token=other_token).status_code, 404)

    def test_an_id_of_another_integration_is_not_found_or_changed(self):
        other = Integration.objects.create(owner=make_user("outra@example.com"), name="Outra", origins=SITE)
        other_token = self.api_token(integration=other)
        upload_id = self.upload_all()
        media_id = self.complete(upload_id).json()["media"]["id"]
        playlist_media = self.make_media()
        self.assertEqual(self.api("put", "playlists/by-ref/p/", {"title": "P", "items": [playlist_media.uid]}).status_code, 201)
        self.assertEqual(self.api("get", "media/by-ref/aula-1/", token=other_token).status_code, 404)
        self.assertEqual(self.api("get", "playlists/by-ref/p/", token=other_token).status_code, 404)
        self.assertEqual(self.api("delete", "playlists/by-ref/p/", token=other_token).status_code, 404)
        self.assertTrue(Playlist.objects.filter(title="P").exists())
        self.assertEqual(self.api("patch", f"media/{media_id}/", {"title": "Roubo"}, token=other_token).status_code, 404)
        self.assertEqual(Media.objects.get(uid=media_id).title, "Aula 1")

    def test_an_owner_s_media_is_out_of_reach_of_another_owner(self):
        stranger = Integration.objects.create(owner=make_user("estranha@example.com"), name="E", origins=SITE)
        media = self.make_media("Só minha")
        token = self.api_token(integration=stranger)
        self.assertEqual(self.api("get", f"media/{media.uid}/", token=token).status_code, 404)
        self.assertEqual(self.api("delete", f"media/{media.uid}/", token=token).status_code, 404)
        self.assertTrue(Media.objects.filter(pk=media.pk).exists())


class RaceTests(ContentApiTestCase):
    def test_a_playlist_racing_for_one_id_is_updated_not_duplicated(self):
        media = self.make_media()
        self.assertEqual(self.api("put", "playlists/by-ref/p/", {"title": "Um", "items": []}).status_code, 201)
        real = content_api._ref
        calls = []

        def blind_once(*args, **kwargs):
            calls.append(1)
            return None if len(calls) == 1 else real(*args, **kwargs)

        with mock.patch.object(content_api, "_ref", side_effect=blind_once):
            response = self.api("put", "playlists/by-ref/p/", {"title": "Dois", "items": [media.uid]})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Playlist.objects.count(), 1)
        self.assertEqual(Playlist.objects.get().title, "Dois")
        self.assertEqual(ContentRef.objects.filter(kind="playlist", external_id="p").count(), 1)


class DefectTests(ContentApiTestCase):
    """What a second review found. Each test failed before its fix."""

    def test_a_live_from_the_school_is_always_private_and_so_is_its_recording(self):
        for visibility in ("public", "unlisted", "secret"):
            refused = self.api("put", "lives/by-ref/publica/", {"title": "Pública", "visibility": visibility})
            self.assertEqual((refused.status_code, refused.json()["field"]), (400, "visibility"), visibility)
        self.assertFalse(Live.objects.filter(title="Pública").exists())
        self.assertFalse(ContentRef.objects.filter(external_id="publica").exists())

        created = self.api("put", "lives/by-ref/aula/", {"title": "Aula", "visibility": "private"})
        self.assertEqual(created.status_code, 201, created.content)
        live = Live.objects.get(uid=created.json()["live"]["id"])
        self.assertEqual(live.visibility, Media.Visibility.PRIVATE)

        path = Path(self.tmp) / "gravacao.mkv"
        path.write_bytes(b"x")
        with mock.patch.object(live_tasks.pipeline, "probe", return_value=mock.Mock(duration=5.0)), \
                mock.patch.object(process_media, "apply_async"):
            recording = live_tasks._publish(live, path)
        self.assertEqual(recording.visibility, Media.Visibility.PRIVATE)

    def test_another_integration_of_the_same_owner_cannot_touch_a_media_item(self):
        media = self.make_media("Da A")
        other = Integration.objects.create(owner=self.owner, name="B", origins=SITE)
        token = self.api_token(integration=other)
        self.assertEqual(self.api("get", f"media/{media.uid}/", token=token).status_code, 404)
        self.assertEqual(self.api("patch", f"media/{media.uid}/", {"title": "Roubo"}, token=token).status_code, 404)
        vtt = b"WEBVTT\n\n00:00:01.000 --> 00:00:02.000\nx\n"
        self.assertEqual(
            self.api("put", f"media/{media.uid}/subtitles/pt-br/", raw=vtt, content_type="text/vtt", token=token)
            .status_code, 404,
        )
        self.assertEqual(self.api("delete", f"media/{media.uid}/", token=token).status_code, 404)
        refused = self.api("put", "playlists/by-ref/b/", {"title": "B", "items": [media.uid]}, token=token)
        self.assertEqual((refused.status_code, refused.json()["code"]), (400, "invalid_items"))
        media.refresh_from_db()
        self.assertEqual(media.title, "Da A")
        self.assertTrue(Media.objects.filter(pk=media.pk).exists())

    def test_a_name_that_is_not_a_file_is_refused(self):
        for name in ("", ".", "..", "pasta/..", "   "):
            response = self.start(filename=name)
            self.assertEqual((response.status_code, response.json()["field"]), (400, "filename"), repr(name))

    def test_a_failure_while_completing_comes_back_as_json(self):
        upload_id = self.upload_all()
        with mock.patch.object(content_api, "_store", side_effect=RuntimeError("disco cheio")):
            response = self.complete(upload_id)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["code"], "server_error")
        self.assertNotIn("disco cheio", response.content.decode())

    def test_an_unsafe_file_name_at_completion_is_a_json_400(self):
        upload_id = self.upload_all()
        with mock.patch("apps.uploader.services.attach", side_effect=SuspiciousFileOperation("nome")):
            response = self.complete(upload_id)
        self.assertEqual((response.status_code, response.json()["field"]), (400, "filename"))
        self.assertFalse(Media.objects.filter(title="Aula 1").exists())

    def test_a_document_that_is_not_a_pdf_is_refused_for_good(self):
        upload_id = self.start(kind="document", filename="guia.pdf", total=MB, chunk=MB).json()["upload_id"]
        self.send(upload_id, 0, b"isto nao e um pdf" + b"x" * (MB - 17))
        response = self.complete(upload_id)
        self.assertEqual((response.status_code, response.json()["field"]), (400, "kind"))
        self.assertIn("%PDF-", response.json()["message"])
        self.assertIsNotNone(self.api("get", f"media/uploads/{upload_id}/").json()["refused"])
        self.assertFalse(UploadSession.objects.get(pk=upload_id).part_dir.exists())
        self.assertEqual(self.send(upload_id, 1, b"x" * MB).json()["code"], "refused")
        self.assertEqual(self.complete(upload_id).json()["code"], "refused")
        self.assertFalse(Media.objects.filter(title="Aula 1").exists())

    def test_a_video_named_pdf_is_refused(self):
        response = self.start(kind="video", filename="aula.pdf")
        self.assertEqual((response.status_code, response.json()["field"]), (400, "kind"))

    def test_a_racing_request_for_the_same_part_cannot_append_twice(self):
        upload_id = self.start(total=2 * MB).json()["upload_id"]
        session = UploadSession.objects.get(pk=upload_id)

        class Racing(io.BytesIO):
            """The body is read while the other request for part 0 lands."""

            def __init__(self, data, rival):
                super().__init__(data)
                self.rival = rival

            def read(self, size=-1):
                if self.rival is not None:
                    rival, self.rival = self.rival, None
                    rival()
                return super().read(size)

        def rival():
            services.write_part(session, 0, io.BytesIO(b"B" * MB), 0)

        with self.assertRaises(UploadRefused) as caught:
            services.write_part(session, 0, Racing(b"A" * MB, rival), 0)
        self.assertEqual(caught.exception.code, "out_of_order")
        session.refresh_from_db()
        self.assertEqual((session.next_index, session.received_bytes), (1, MB))
        self.assertEqual(session.part_path.stat().st_size, MB)

    def test_a_part_bigger_than_chunk_size_is_refused(self):
        upload_id = self.start(total=2 * MB, chunk=MB).json()["upload_id"]
        response = self.send(upload_id, 0, b"x" * (2 * MB))
        self.assertEqual((response.status_code, response.json()["field"]), (400, "chunk"))
        self.assertEqual(self.api("get", f"media/uploads/{upload_id}/").json()["received"], 0)

    def test_a_short_part_before_the_last_is_refused_and_the_last_may_be_short(self):
        upload_id = self.start(total=int(1.5 * MB), chunk=MB).json()["upload_id"]
        short = self.send(upload_id, 0, b"x" * (MB // 2))
        self.assertEqual((short.status_code, short.json()["field"]), (400, "chunk"))
        self.assertEqual(self.send(upload_id, 0, b"x" * MB).status_code, 200)
        self.assertEqual(self.send(upload_id, 1, b"y" * (MB // 2)).status_code, 200)
        self.assertEqual(self.complete(upload_id).status_code, 201)

    def test_a_body_that_is_not_a_json_object_is_refused(self):
        media = self.make_media()
        headers = {"Authorization": f"Bearer {self.api_token()}"}
        url = f"/api/integrations/v1/media/{media.uid}/"
        broken = self.client.patch(url, data="{nao e json", content_type="application/json", headers=headers)
        self.assertEqual((broken.status_code, broken.json()["code"]), (400, "bad_json"))
        listed = self.client.patch(url, data="[1, 2]", content_type="application/json", headers=headers)
        self.assertEqual(listed.status_code, 400)
        self.assertEqual(Media.objects.get(pk=media.pk).title, "Aula")

        # The routes of api.py refuse the same way, in their own shape.
        old = self.client.patch(
            reverse("integrations:api_live", args=[self.live.uid]),
            data="{x", content_type="application/json", headers=headers,
        )
        self.assertEqual((old.status_code, old.json()["code"]), (400, "bad_json"))
        self.assertIn("detail", old.json())
        self.assertEqual(Live.objects.get(pk=self.live.pk).title, "Aula 1")

    def test_nul_characters_are_refused_before_they_reach_the_database(self):
        responses = [
            self.api("post", "media/uploads/", {"external_id": "a\x00", "kind": "video", "title": "x",
                                                "filename": "a.mp4", "total_size": MB}),
            self.api("post", "media/uploads/", {"external_id": "a", "kind": "video", "title": "x\x00",
                                                "filename": "a.mp4", "total_size": MB}),
            self.api("post", "media/uploads/", {"external_id": "a", "kind": "video", "title": "x",
                                                "description": "d\x00", "filename": "a.mp4", "total_size": MB}),
            self.api("post", "media/uploads/", {"external_id": "a", "kind": "video", "title": "x",
                                                "filename": "a\x00.mp4", "total_size": MB}),
            self.api("put", "playlists/by-ref/p/", {"title": "P", "items": ["a\x00"]}),
            self.api("put", "lives/by-ref/l/", {"title": "L\x00"}),
            self.api("get", "media/by-ref/a%00b/"),
        ]
        for response in responses:
            self.assertEqual(response.status_code, 400, response.content)
        media = self.make_media()
        self.assertEqual(self.api("patch", f"media/{media.uid}/", {"title": "a\x00"}).status_code, 400)
        vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.000\na\x00\n".encode()
        self.assertEqual(
            self.api("put", f"media/{media.uid}/subtitles/pt-br/", raw=vtt, content_type="text/vtt").status_code,
            400,
        )
        self.assertEqual(Media.objects.get(pk=media.pk).title, "Aula")
