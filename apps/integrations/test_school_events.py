"""The school's content events (school_events.py, contract 1, section 4): the
envelope, the answers, the idempotency by event_id and by revision, what
courses, paths and trainings become on the platform, and what stays private."""
import json
import shutil
import tempfile
import uuid
from datetime import timedelta
from unittest import mock
from urllib.parse import urlencode

from django.conf import settings
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.live.models import Live
from apps.media.models import Media
from apps.media.tasks import process_media

from . import school_events, tokens
from .models import (
    ContentRef,
    Integration,
    SchoolCourseVersion,
    SchoolPath,
    SchoolReceipt,
    SchoolRevision,
)
from .tasks import rebuild_school_playlists
from .tests import IntegrationTestCase, make_user

MB = 1024 * 1024
WHEN = "2026-11-29T14:03:11.120Z"


def miss_once_then(real):
    """A lookup that answers None the first time (the other request has not written yet), then for real."""
    calls = []

    def lookup(*args, **kwargs):
        calls.append(1)
        return None if len(calls) == 1 else real(*args, **kwargs)

    return lookup


class SchoolTestCase(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        override = override_settings(MEDIA_ROOT=self.tmp, CELERY_TASK_ALWAYS_EAGER=False)
        override.enable()
        self.addCleanup(override.disable)

    # -- requests ---------------------------------------------------------

    def api_token(self, integration=None):
        now = int(timezone.now().timestamp())
        return tokens.sign({"scope": "api", "iat": now, "exp": now + 300}, integration or self.integration)

    def api(self, method, path, data=None, raw=None, integration=None, content_type="application/json"):
        headers = {"Authorization": f"Bearer {self.api_token(integration)}"}
        url = f"/api/integrations/v1/{path}"
        if method == "get":
            return self.client.get(url, headers=headers)
        if raw is not None:
            return getattr(self.client, method)(url, data=raw, content_type=content_type, headers=headers)
        body = json.dumps(data) if data is not None else ""
        return getattr(self.client, method)(url, data=body, content_type="application/json", headers=headers)

    def send(self, type_, data, *, revision=1, event_id=None, integration=None, **envelope):
        body = {
            "contract": 1,
            "event_id": event_id or str(uuid.uuid4()),
            "occurred_at": WHEN,
            "type": type_,
            "revision": revision,
            "data": data,
            **envelope,
        }
        return self.api("post", "school/events/", body, integration=integration)

    def upload_video(self, school_id, kind="video", filename="aula.mp4"):
        """Send a media item the way the school does: in two parts, then complete."""
        started = self.api("post", "media/uploads/", {
            "external_id": f"media:{school_id}", "kind": kind, "title": school_id,
            "filename": filename, "total_size": 2 * MB, "chunk_size": MB,
        })
        self.assertEqual(started.status_code, 201, started.content)
        upload_id = started.json()["upload_id"]
        head = b"%PDF-" if kind == "document" else b""  # a document must start like a PDF
        for index in (0, 1):
            part = head + b"a" * (MB - len(head)) if index == 0 else b"a" * MB
            sent = self.api("put", f"media/uploads/{upload_id}/chunk/?index={index}", raw=part,
                            content_type="application/octet-stream")
            self.assertEqual(sent.status_code, 200, sent.content)
        # The completion commits; then the queue runs the rebuild, here at once.
        with mock.patch.object(process_media, "delay"), \
                mock.patch.object(rebuild_school_playlists, "delay",
                                  side_effect=lambda *args: rebuild_school_playlists.apply(args=args)), \
                self.captureOnCommitCallbacks(execute=True):
            done = self.api("post", f"media/uploads/{upload_id}/complete/")
        self.assertEqual(done.status_code, 201, done.content)
        return done.json()["media"]

    # -- what the school sends --------------------------------------------

    def course(self, id_, family="a-ponte", version=1, status="published", lessons=(), title="Curso A"):
        return {
            "id": id_, "family_id": family, "version": version, "title": title, "description": "Descrição",
            "area": "Vendas", "status": status, "lessons": list(lessons),
        }

    def lesson(self, id_, kind, position, media=None, title="Lição"):
        return {"id": id_, "title": title, "kind": kind, "position": position, "media_id": media}

    def path(self, id_, stages, title="Trilha A"):
        return {
            "id": id_, "title": title, "description": "", "type": "funcao", "status": "published",
            "stages": stages,
        }

    def stage(self, id_, course_ids):
        return {"id": id_, "name": f"Etapa {id_}", "course_ids": course_ids}

    def training(self, id_, modality="online", status="agendado", title="Turma de outubro"):
        return {
            "id": id_, "title": title, "description": "Turma", "modality": modality,
            "starts_at": "2026-12-03T09:00:00-03:00", "ends_at": "2026-12-03T12:00:00-03:00", "status": status,
        }

    # -- what the platform holds ------------------------------------------

    def make_media(self, school_id, kind=Media.Kind.VIDEO, integration=None):
        integration = integration or self.integration
        media = Media.objects.create(
            owner=integration.owner, title=school_id, kind=kind, state=Media.State.READY,
            visibility=Media.Visibility.PRIVATE,
        )
        ContentRef.objects.create(
            integration=integration, kind=ContentRef.Kind.MEDIA, external_id=f"media:{school_id}", media=media,
        )
        return media

    def items(self, external, integration=None):
        """The titles of a playlist's media, in order (the titles are the school's ids)."""
        ref = ContentRef.objects.get(
            integration=integration or self.integration, kind=ContentRef.Kind.PLAYLIST, external_id=external,
        )
        return [entry.media.title for entry in ref.playlist.entries.select_related("media")]

    def playlist_ref(self, external, integration=None):
        return ContentRef.objects.filter(
            integration=integration or self.integration, kind=ContentRef.Kind.PLAYLIST, external_id=external,
        ).first()


class AboutTests(SchoolTestCase):
    def test_about_says_the_contract_and_the_site(self):
        response = self.api("get", "")
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["contract"], [1])
        self.assertEqual(body["name"], self.integration.name)
        self.assertEqual(body["key"], self.integration.key)
        self.assertEqual(body["sites"], self.integration.origin_list)
        # The WordPress plugin still reads the integration as it did.
        self.assertEqual(body["integration"]["key"], self.integration.key)

    def test_an_event_without_a_token_is_401(self):
        body = json.dumps({"contract": 1})
        response = self.client.post("/api/integrations/v1/school/events/", data=body,
                                    content_type="application/json")
        self.assertEqual(response.status_code, 401)

    def test_only_post_is_allowed(self):
        self.assertEqual(self.api("get", "school/events/").status_code, 405)


class EnvelopeTests(SchoolTestCase):
    def test_each_type_is_applied_and_answered(self):
        self.make_media("m1")
        answers = [
            self.send("media.deleted", {"id": "m-antigo"}).json(),
            self.send("path.upserted", self.path("t1", [self.stage("e1", ["a-ponte"])])).json(),
            self.send("course.upserted", self.course("a-ponte-v1", lessons=[self.lesson("l1", "video", 1, "m1")])).json(),
            self.send("event.upserted", self.training("ev-3f9a")).json(),
            self.send("event.cancelled", {"id": "ev-3f9a"}, revision=2).json(),
            self.send("path.deleted", {"id": "t1"}, revision=2).json(),
        ]
        self.assertEqual(answers[0], {"applied": True, "refs": {}})
        self.assertEqual(answers[1], {"applied": True, "refs": {}})
        self.assertEqual(answers[2], {"applied": True, "refs": {}})
        self.assertTrue(answers[3]["applied"])
        self.assertTrue(answers[3]["refs"]["live"]["id"])
        self.assertEqual(answers[4], {"applied": True, "refs": {}})
        self.assertEqual(answers[5], {"applied": True, "refs": {}})

    def test_another_contract_is_409_and_a_missing_one_too(self):
        refused = self.send("path.upserted", self.path("t1", []), contract=2)
        self.assertEqual((refused.status_code, refused.json()["code"]), (409, "contract_unsupported"))
        missing = self.api("post", "school/events/", {
            "event_id": str(uuid.uuid4()), "occurred_at": WHEN, "type": "media.deleted", "revision": 1,
            "data": {"id": "m1"},
        })
        self.assertEqual((missing.status_code, missing.json()["code"]), (409, "contract_unsupported"))

    def test_a_malformed_envelope_is_400_with_the_field(self):
        cases = [
            ({"event_id": "nao-e-uuid"}, "event_id"),
            ({"revision": 0}, "revision"),
            ({"revision": True}, "revision"),
            ({"occurred_at": "2026-11-29T14:03:11"}, "occurred_at"),
        ]
        for extra, field in cases:
            with self.subTest(extra=extra):
                response = self.send("media.deleted", {"id": "m1"}, **extra)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual((response.json()["code"], response.json()["field"]), ("invalid", field))

    def test_an_unknown_type_or_a_bad_data_field_names_the_field(self):
        response = self.send("course.deleted", {"id": "x"})
        self.assertEqual((response.status_code, response.json()["field"]), (400, "type"))
        response = self.send("path.upserted", {"title": "Sem id", "description": "", "type": "f",
                                               "status": "s", "stages": []})
        self.assertEqual((response.status_code, response.json()["field"]), (400, "data.id"))

    def test_a_lesson_kind_that_is_not_known_names_the_lesson(self):
        response = self.send("course.upserted", self.course("c1", lessons=[self.lesson("l1", "gabarito", 1)]))
        self.assertEqual((response.status_code, response.json()["field"]), (400, "data.lessons.0.kind"))

    def test_a_body_over_1_mb_is_413_and_a_body_that_is_not_json_is_400(self):
        too_big = self.api("post", "school/events/", raw=b"x" * (MB + 10))
        self.assertEqual((too_big.status_code, too_big.json()["code"]), (413, "too_large"))
        not_json = self.api("post", "school/events/", raw=b"{nao e json")
        self.assertEqual((not_json.status_code, not_json.json()["code"]), (400, "bad_json"))

    def test_a_nul_character_is_refused(self):
        response = self.send("path.upserted", self.path("t1", []) | {"title": "Tem\x00nulo"})
        self.assertEqual(response.status_code, 400)
        self.assertFalse(SchoolPath.objects.exists())

    def test_a_training_id_too_long_for_its_class_is_refused(self):
        response = self.send("event.upserted", self.training("e" * 58))
        self.assertEqual((response.status_code, response.json()["field"]), (400, "data.id"))


class IdempotencyTests(SchoolTestCase):
    def test_the_same_event_id_gets_the_same_answer_and_is_not_applied_again(self):
        event_id = str(uuid.uuid4())
        first = self.send("path.upserted", self.path("t1", []), event_id=event_id)
        again = self.send("path.upserted", self.path("t1", [], title="Outro título"), event_id=event_id)
        self.assertEqual(first.json(), again.json())
        self.assertEqual(SchoolPath.objects.get(school_id="t1").title, "Trilha A")

    def test_an_older_or_equal_revision_is_stale_and_changes_nothing(self):
        self.send("path.upserted", self.path("t1", [], title="Nova"), revision=3)
        for revision in (3, 2):
            with self.subTest(revision=revision):
                response = self.send("path.upserted", self.path("t1", [], title="Velha"), revision=revision)
                self.assertEqual(response.json(), {"applied": False, "reason": "stale"})
        self.assertEqual(SchoolPath.objects.get(school_id="t1").title, "Nova")
        self.assertEqual(SchoolRevision.objects.get(school_id="t1").revision, 3)

    def test_a_newer_revision_is_applied(self):
        self.send("path.upserted", self.path("t1", [], title="Primeira"), revision=1)
        self.send("path.upserted", self.path("t1", [], title="Segunda"), revision=2)
        self.assertEqual(SchoolPath.objects.get(school_id="t1").title, "Segunda")

    def test_a_repeat_racing_the_first_is_answered_once(self):
        event_id = str(uuid.uuid4())
        first = self.send("path.upserted", self.path("t1", []), event_id=event_id)
        with mock.patch.object(school_events, "_receipt", side_effect=miss_once_then(school_events._receipt)):
            again = self.send("path.upserted", self.path("t1", [], title="Outro"), event_id=event_id)
        self.assertEqual(again.json(), first.json())
        self.assertEqual(SchoolReceipt.objects.filter(event_id=event_id).count(), 1)
        self.assertEqual(SchoolPath.objects.get(school_id="t1").title, "Trilha A")

    def test_two_events_racing_for_one_thing_keep_the_newer(self):
        SchoolRevision.objects.create(integration=self.integration, entity="path", school_id="t1", revision=5)
        # The first attempt does not see revision 5 yet; the insert then fails, and the retry sees it.
        with mock.patch.object(school_events, "_last_revision",
                               side_effect=miss_once_then(school_events._last_revision)):
            response = self.send("path.upserted", self.path("t1", [], title="Antiga"), revision=3)
        self.assertEqual(response.json(), {"applied": False, "reason": "stale"})
        self.assertFalse(SchoolPath.objects.filter(school_id="t1").exists())
        self.assertEqual(SchoolRevision.objects.get(school_id="t1").revision, 5)

    def test_old_receipts_are_purged_and_an_old_event_sent_again_is_still_stale(self):
        old = str(uuid.uuid4())
        self.send("path.upserted", self.path("t1", [], title="Nova"), revision=4, event_id=old)
        fresh = str(uuid.uuid4())
        self.send("path.upserted", self.path("t2", []), event_id=fresh)
        SchoolReceipt.objects.filter(event_id=old).update(created_at=timezone.now() - timedelta(days=31))

        self.assertEqual(school_events.purge_receipts(), 1)
        self.assertTrue(SchoolReceipt.objects.filter(event_id=fresh).exists())
        again = self.send("path.upserted", self.path("t1", [], title="Velha"), revision=4, event_id=old)
        self.assertEqual(again.json(), {"applied": False, "reason": "stale"})


class CoursePlaylistTests(SchoolTestCase):
    def test_a_published_version_is_one_private_playlist_in_lesson_order(self):
        for school_id in ("m1", "m2", "m3"):
            self.make_media(school_id, Media.Kind.DOCUMENT if school_id == "m2" else Media.Kind.VIDEO)
        lessons = [
            self.lesson("l5", "audio", 5, "m3"),
            self.lesson("l1", "video", 1, "m1"),
            self.lesson("l3", "pdf", 3, "m2"),
            self.lesson("l2", "quiz", 2),
            self.lesson("l4", "video", 4, "m-nao-enviada"),
            self.lesson("l6", "text", 6),
        ]
        self.assertEqual(self.send("course.upserted", self.course("a-ponte-v1", lessons=lessons)).status_code, 200)
        self.assertEqual(self.items("course:a-ponte"), ["m1", "m2", "m3"])
        ref = self.playlist_ref("course:a-ponte")
        self.assertEqual((ref.playlist.title, ref.playlist.visibility), ("Curso: Curso A", "private"))

    def test_a_new_published_version_replaces_the_items(self):
        self.make_media("m1")
        self.make_media("m2")
        self.send("course.upserted", self.course("a-ponte-v1", lessons=[self.lesson("l1", "video", 1, "m1")]))
        self.send("course.upserted", self.course("a-ponte-v2", version=2,
                                                 lessons=[self.lesson("l1", "video", 1, "m2")]))
        self.assertEqual(self.items("course:a-ponte"), ["m2"])

    def test_without_a_published_version_the_playlist_is_empty_under_the_highest_title(self):
        self.make_media("m1")
        self.make_media("m2")
        self.send("course.upserted", self.course("f-v1", family="f", version=1, status="draft", title="Antigo",
                                                 lessons=[self.lesson("l1", "video", 1, "m1")]))
        self.send("course.upserted", self.course("f-v2", family="f", version=2, status="draft", title="Novo",
                                                 lessons=[self.lesson("l1", "video", 1, "m2")]))
        # Drafts are not played: the playlist is empty, under the highest version's title.
        self.assertEqual(self.items("course:f"), [])
        self.assertEqual(self.playlist_ref("course:f").playlist.title, "Curso: Novo")
        # A draft course does not put its media in a path either.
        self.send("path.upserted", self.path("t1", [self.stage("e1", ["f"])]))
        self.assertEqual(self.items("path:t1"), [])
        # A published version wins over a higher draft.
        self.send("course.upserted", self.course("f-v1", family="f", version=1, status="published", title="Antigo",
                                                 lessons=[self.lesson("l1", "video", 1, "m1")]), revision=2)
        self.assertEqual(self.items("course:f"), ["m1"])
        self.assertEqual(self.items("path:t1"), ["m1"])

    def test_a_media_item_that_arrives_later_joins_the_playlist(self):
        self.send("course.upserted", self.course("a-ponte-v1", lessons=[
            self.lesson("l1", "video", 1, "m1"), self.lesson("l2", "pdf", 2, "m2"),
        ]))
        self.assertEqual(self.items("course:a-ponte"), [])
        self.upload_video("m1")
        self.assertEqual(self.items("course:a-ponte"), ["m1"])
        self.upload_video("m2", kind="document", filename="guia.pdf")
        self.assertEqual(self.items("course:a-ponte"), ["m1", "m2"])

    def test_the_media_of_a_school_media_item_has_the_school_embed_address(self):
        self.upload_video("m9")
        response = self.api("get", "media/by-ref/media:m9/")
        self.assertEqual(response.json()["media"]["embed_url"],
                         settings.SITE_URL + reverse("core:embed", args=[response.json()["media"]["id"]])
                         + "?" + urlencode({"school": self.integration.key}))

    def test_the_answers_and_other_fields_are_never_stored(self):
        lesson = self.lesson("l1", "quiz", 1) | {"gabarito": "B", "perguntas": ["x"]}
        self.send("course.upserted", self.course("a-ponte-v1", lessons=[lesson]) | {"respostas": ["B"]})
        stored = SchoolCourseVersion.objects.get(school_id="a-ponte-v1")
        self.assertEqual(set(stored.lessons[0]), {"id", "title", "kind", "position", "media_id"})
        self.assertNotIn("respostas", json.dumps(stored.lessons))
        self.assertNotIn("gabarito", json.dumps(stored.lessons))


class PathAndMediaTests(SchoolTestCase):
    def test_a_path_follows_its_stages_and_each_media_item_once(self):
        for school_id in ("m1", "m2", "m3", "m4"):
            self.make_media(school_id)
        self.send("course.upserted", self.course("a-ponte-v1", family="a", lessons=[
            self.lesson("l1", "video", 1, "m1"), self.lesson("l2", "pdf", 2, "m2")]))
        self.send("course.upserted", self.course("b-v1", family="b", lessons=[self.lesson("l1", "video", 1, "m3")]))
        self.send("course.upserted", self.course("c-v1", family="c", lessons=[
            self.lesson("l1", "video", 1, "m3"), self.lesson("l2", "video", 2, "m4")]))
        self.send("path.upserted", self.path("t1", [
            self.stage("e1", ["a", "b"]),
            self.stage("e2", ["c", "a"]),
        ]))
        self.assertEqual(self.items("path:t1"), ["m1", "m2", "m3", "m4"])
        ref = self.playlist_ref("path:t1")
        self.assertEqual((ref.playlist.title, ref.playlist.visibility), ("Trilha: Trilha A", "private"))

    def test_a_path_that_is_not_published_has_an_empty_playlist(self):
        self.make_media("m1")
        self.send("course.upserted", self.course("a-v1", family="a", lessons=[self.lesson("l1", "video", 1, "m1")]))
        draft = self.path("t1", [self.stage("e1", ["a"])]) | {"status": "draft"}
        self.send("path.upserted", draft)
        self.assertEqual(self.items("path:t1"), [])
        self.assertEqual(self.playlist_ref("path:t1").playlist.title, "Trilha: Trilha A")
        # A course of the path changes: the draft's playlist stays empty.
        self.send("course.upserted", self.course("a-v2", family="a", version=2, lessons=[
            self.lesson("l1", "video", 1, "m1")]), revision=2)
        self.assertEqual(self.items("path:t1"), [])
        self.send("path.upserted", self.path("t1", [self.stage("e1", ["a"])]), revision=2)
        self.assertEqual(self.items("path:t1"), ["m1"])
        self.send("path.upserted", draft, revision=3)
        self.assertEqual(self.items("path:t1"), [])

    def test_a_deleted_path_loses_its_playlist_and_keeps_its_media(self):
        self.make_media("m1")
        self.send("course.upserted", self.course("a-v1", family="a", lessons=[self.lesson("l1", "video", 1, "m1")]))
        self.send("path.upserted", self.path("t1", [self.stage("e1", ["a"])]))
        self.assertEqual(self.send("path.deleted", {"id": "t1"}, revision=2).json(), {"applied": True, "refs": {}})
        self.assertIsNone(self.playlist_ref("path:t1"))
        self.assertFalse(SchoolPath.objects.filter(school_id="t1").exists())
        self.assertTrue(Media.objects.filter(title="m1").exists())

    def test_a_media_item_deleted_on_the_school_leaves_the_playlists(self):
        self.make_media("m1")
        self.make_media("m2")
        self.send("course.upserted", self.course("a-v1", family="a", lessons=[
            self.lesson("l1", "video", 1, "m1"), self.lesson("l2", "video", 2, "m2")]))
        self.send("path.upserted", self.path("t1", [self.stage("e1", ["a"])]))
        self.assertEqual(self.send("media.deleted", {"id": "m1"}).status_code, 200)
        self.assertFalse(Media.objects.filter(title="m1").exists())
        self.assertEqual(self.items("course:a"), ["m2"])
        self.assertEqual(self.items("path:t1"), ["m2"])


class TrainingTests(SchoolTestCase):
    def test_an_online_training_is_a_private_live_for_its_class(self):
        response = self.send("event.upserted", self.training("ev-3f9a"))
        self.assertEqual(response.status_code, 200, response.content)
        live = ContentRef.objects.get(integration=self.integration, external_id="event:ev-3f9a").live
        self.assertEqual(live.visibility, "private")
        self.assertEqual(live.group_list, ["ev-ev-3f9a"])
        self.assertEqual(live.scheduled_for, parse_datetime("2026-12-03T09:00:00-03:00"))
        self.assertEqual(live.title, "Turma de outubro")
        self.assertEqual(response.json()["refs"]["live"], {
            "id": live.uid,
            "embed_url": settings.SITE_URL + reverse("live:embed", args=[live.uid])
            + "?" + urlencode({"school": self.integration.key}),
        })

    def test_an_update_changes_the_same_live(self):
        before = Live.objects.count()
        first = self.send("event.upserted", self.training("ev-3f9a")).json()["refs"]["live"]["id"]
        second = self.send("event.upserted", self.training("ev-3f9a", title="Nova data"), revision=2).json()
        self.assertEqual(second["refs"]["live"]["id"], first)
        self.assertEqual(Live.objects.get(uid=first).title, "Nova data")
        self.assertEqual(Live.objects.count(), before + 1)

    def test_a_cancelled_training_that_never_aired_is_deleted(self):
        uid = self.send("event.upserted", self.training("ev-3f9a")).json()["refs"]["live"]["id"]
        self.assertEqual(self.send("event.cancelled", {"id": "ev-3f9a"}, revision=2).json(),
                         {"applied": True, "refs": {}})
        self.assertFalse(Live.objects.filter(uid=uid).exists())
        self.assertFalse(ContentRef.objects.filter(external_id="event:ev-3f9a").exists())

    def test_a_training_cancelled_by_status_is_deleted_too(self):
        uid = self.send("event.upserted", self.training("ev-3f9a")).json()["refs"]["live"]["id"]
        response = self.send("event.upserted", self.training("ev-3f9a", status="cancelado"), revision=2)
        self.assertEqual(response.json(), {"applied": True, "refs": {}})
        self.assertFalse(Live.objects.filter(uid=uid).exists())

    def test_a_cancelled_training_that_aired_is_ended_not_deleted(self):
        uid = self.send("event.upserted", self.training("ev-3f9a")).json()["refs"]["live"]["id"]
        Live.objects.filter(uid=uid).update(status=Live.Status.LIVE, started_at=timezone.now(), publishing=False)
        with mock.patch("apps.live.services.schedule_finalize"):
            self.send("event.cancelled", {"id": "ev-3f9a"}, revision=2)
        live = Live.objects.get(uid=uid)
        self.assertEqual(live.status, Live.Status.ENDED)

    def test_a_training_that_becomes_presential_loses_its_live(self):
        uid = self.send("event.upserted", self.training("ev-3f9a")).json()["refs"]["live"]["id"]
        response = self.send("event.upserted", self.training("ev-3f9a", modality="presencial"), revision=2)
        self.assertEqual((response.status_code, response.json()), (200, {"applied": True, "refs": {}}))
        self.assertFalse(Live.objects.filter(uid=uid).exists())
        self.assertFalse(ContentRef.objects.filter(external_id="event:ev-3f9a").exists())

    def test_a_training_that_becomes_presential_after_it_aired_is_ended(self):
        uid = self.send("event.upserted", self.training("ev-3f9a")).json()["refs"]["live"]["id"]
        Live.objects.filter(uid=uid).update(status=Live.Status.LIVE, started_at=timezone.now(), publishing=False)
        with mock.patch("apps.live.services.schedule_finalize"):
            response = self.send("event.upserted", self.training("ev-3f9a", modality="presencial"), revision=2)
        self.assertEqual(response.json(), {"applied": True, "refs": {}})
        self.assertEqual(Live.objects.get(uid=uid).status, Live.Status.ENDED)

    def test_a_presential_training_with_no_live_is_ignored(self):
        before = Live.objects.count()
        response = self.send("event.upserted", self.training("ev-p1", modality="presencial"))
        self.assertEqual((response.status_code, response.json()), (200, {"applied": True, "refs": {}}))
        self.assertEqual(Live.objects.count(), before)
        self.assertFalse(ContentRef.objects.filter(external_id="event:ev-p1").exists())


class IsolationTests(SchoolTestCase):
    def test_two_integrations_keep_the_same_school_ids_apart(self):
        other_owner = make_user("outra@example.com")
        other = Integration.objects.create(owner=other_owner, name="Outra escola", origins="https://outra.example.com")
        self.make_media("m1")
        self.send("course.upserted", self.course("a-v1", family="a", lessons=[self.lesson("l1", "video", 1, "m1")]))
        self.send("path.upserted", self.path("t1", [self.stage("e1", ["a"])]))

        # The other school has the same ids, and no media item "m1" of its own.
        same_event = str(uuid.uuid4())
        first = self.send("course.upserted", self.course("a-v1", family="a",
                                                         lessons=[self.lesson("l1", "video", 1, "m1")]),
                          integration=other, event_id=same_event)
        self.assertEqual(first.json(), {"applied": True, "refs": {}})
        self.assertEqual(self.items("course:a", integration=other), [])
        self.assertEqual(self.items("course:a"), ["m1"])
        # Its revisions are its own: revision 1 applies there even though this school is at 1.
        self.assertEqual(self.send("path.upserted", self.path("t1", [], title="Outra"), integration=other).json(),
                         {"applied": True, "refs": {}})
        self.assertEqual(SchoolPath.objects.get(integration=other, school_id="t1").title, "Outra")
        self.assertEqual(SchoolPath.objects.get(integration=self.integration, school_id="t1").title, "Trilha A")

        # Deleting "m1" on the other school does not touch this school's media.
        self.send("media.deleted", {"id": "m1"}, integration=other)
        self.assertTrue(Media.objects.filter(title="m1").exists())
        self.assertEqual(self.items("course:a"), ["m1"])

    def test_nothing_the_school_creates_is_public(self):
        self.make_media("m1")
        self.upload_video("m2")
        self.send("course.upserted", self.course("a-v1", family="a", lessons=[
            self.lesson("l1", "video", 1, "m1"), self.lesson("l2", "video", 2, "m2")]))
        self.send("path.upserted", self.path("t1", [self.stage("e1", ["a"])]))
        self.send("event.upserted", self.training("ev-3f9a"))
        refs = ContentRef.objects.filter(integration=self.integration)
        self.assertTrue(refs.exists())
        for ref in refs:
            with self.subTest(external=ref.external_id):
                self.assertEqual(ref.target.visibility, "private")


class ContractErrorTests(SchoolTestCase):
    """The contract's answers (docs/contrato-escola.md, section 4): every 400 is
    {code, message, field}; 401, 409 and 413 carry code and message too. The school
    shows the message, so a bare {"detail"} would leave it with nothing to say."""

    def assertCoded(self, response, status, code, *, field=None):
        self.assertEqual(response.status_code, status, response.content)
        body = response.json()
        self.assertEqual(body["code"], code, body)
        self.assertTrue(body.get("message"), f"the answer says why: {body}")
        if field is not None:
            self.assertEqual(body.get("field"), field, body)
        return body

    def test_401_without_a_token_names_the_code_and_the_message(self):
        response = self.client.post("/api/integrations/v1/school/events/", data="{}",
                                    content_type="application/json")
        self.assertCoded(response, 401, "unauthorized")

    def test_401_on_a_content_route_names_the_code_and_the_message(self):
        response = self.client.get("/api/integrations/v1/media/by-ref/media:x/")
        self.assertCoded(response, 401, "unauthorized")

    def test_400_of_an_event_names_its_field(self):
        response = self.send("path.upserted", {"id": "t1", "title": "T", "description": "", "type": "f",
                                               "status": "s", "stages": []}, event_id="nao-e-uuid")
        self.assertCoded(response, 400, "invalid", field="event_id")

    def test_400_of_a_body_that_is_not_an_object_names_the_body(self):
        response = self.api("post", "school/events/", raw=b"[1, 2]")
        self.assertCoded(response, 400, "bad_json", field="body")

    def test_400_of_text_that_cannot_be_stored_names_the_body(self):
        raw = json.dumps({"contract": 1, "event_id": str(uuid.uuid4()), "title": "\ud800"}).encode()
        response = self.api("post", "school/events/", raw=raw)
        self.assertCoded(response, 400, "invalid", field="body")

    def test_400_of_a_content_route_names_its_field(self):
        response = self.api("post", "media/uploads/", {"external_id": "media:a", "kind": "video", "title": "t",
                                                       "filename": "a.mp4", "total_size": 0, "chunk_size": MB})
        self.assertEqual(response.status_code, 400, response.content)
        self.assertTrue(response.json().get("message"), response.json())
        self.assertIn("field", response.json())

    def test_409_contract_unsupported_names_the_code_and_the_message(self):
        response = self.send("path.upserted", {"id": "t1", "title": "T", "description": "", "type": "f",
                                               "status": "s", "stages": []}, )
        self.assertEqual(response.status_code, 200, response.content)
        raw = json.dumps({"contract": 2, "event_id": str(uuid.uuid4()), "occurred_at": WHEN,
                          "type": "path.upserted", "revision": 1, "data": {}}).encode()
        self.assertCoded(self.api("post", "school/events/", raw=raw), 409, "contract_unsupported")

    def test_409_on_a_content_route_names_the_code_and_the_message(self):
        self.upload_video("dup")
        response = self.api("post", "media/uploads/", {
            "external_id": "media:dup", "kind": "video", "title": "dup", "filename": "dup.mp4",
            "total_size": 2 * MB, "chunk_size": MB,
        })
        self.assertCoded(response, 409, "exists")

    def test_413_of_an_event_names_the_code_and_the_message(self):
        raw = b'{"contract": 1, "title": "' + b"a" * (1024 * 1024 + 10) + b'"}'
        self.assertCoded(self.api("post", "school/events/", raw=raw), 413, "too_large")

    def test_413_of_a_content_route_names_the_code_and_the_message(self):
        response = self.api("post", "media/uploads/", {
            "external_id": "media:grande", "kind": "video", "title": "g", "filename": "g.mp4",
            "total_size": 5 * 1024 * 1024 * 1024, "chunk_size": MB,
        })
        self.assertCoded(response, 413, "too_large")
