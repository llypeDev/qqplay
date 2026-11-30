"""The review's corrections to the content API and to the school's events: every
400 names its field, a body that cannot be stored or walked is refused as a 400
(a 413 when it is too large), archived versions do not stand for a course, a
training back online gets a live of its own, the status is read without case,
and a queue that refuses a job leaves the item failed, not pending."""
import json
import shutil
import tempfile
import time
import uuid
from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from apps.live.models import Live
from apps.media.models import Media
from apps.media.tasks import process_media

from . import tokens
from .models import ContentRef, ExternalIdentity, SchoolRebuild
from .tasks import rebuild_school_playlists, sweep_school_rebuilds
from .tests import IntegrationTestCase

MB = 1024 * 1024
WHEN = "2026-11-29T14:03:11.120Z"


class ReviewTestCase(IntegrationTestCase):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        override = override_settings(MEDIA_ROOT=self.tmp, CELERY_TASK_ALWAYS_EAGER=False)
        override.enable()
        self.addCleanup(override.disable)

    def api_token(self):
        now = int(time.time())
        return tokens.sign({"scope": "api", "iat": now, "exp": now + 300}, self.integration)

    def api(self, method, path, data=None, raw=None, content_type="application/json"):
        headers = {"Authorization": f"Bearer {self.api_token()}"}
        url = f"/api/integrations/v1/{path}"
        if method == "get":
            return self.client.get(url, headers=headers)
        if raw is not None:
            return getattr(self.client, method)(url, data=raw, content_type=content_type, headers=headers)
        body = json.dumps(data) if data is not None else ""
        return getattr(self.client, method)(url, data=body, content_type="application/json", headers=headers)

    def send(self, type_, data, *, revision=1, **envelope):
        body = {
            "contract": 1, "event_id": str(uuid.uuid4()), "occurred_at": WHEN,
            "type": type_, "revision": revision, "data": data, **envelope,
        }
        return self.api("post", "school/events/", body)

    def make_media(self, school_id, kind=Media.Kind.VIDEO):
        media = Media.objects.create(
            owner=self.owner, title=school_id, kind=kind, state=Media.State.READY,
            visibility=Media.Visibility.PRIVATE,
        )
        ContentRef.objects.create(
            integration=self.integration, kind=ContentRef.Kind.MEDIA, external_id=f"media:{school_id}", media=media,
        )
        return media

    def course(self, id_, family, version, status, lessons, title="Curso"):
        return {
            "id": id_, "family_id": family, "version": version, "title": title, "description": "",
            "area": "Vendas", "status": status, "lessons": lessons,
        }

    def lesson(self, id_, position, media):
        return {"id": id_, "title": "Lição", "kind": "video", "position": position, "media_id": media}

    def training(self, id_, status="agendado", modality="online"):
        return {
            "id": id_, "title": "Turma", "description": "", "modality": modality,
            "starts_at": "2026-12-03T09:00:00-03:00", "ends_at": "2026-12-03T12:00:00-03:00", "status": status,
        }

    def items(self, external):
        ref = ContentRef.objects.get(integration=self.integration, kind="playlist", external_id=external)
        return [entry.media.title for entry in ref.playlist.entries.select_related("media")]

    def upload(self, external_id, filename="aula.mp4", kind="video"):
        started = self.api("post", "media/uploads/", {
            "external_id": external_id, "kind": kind, "title": external_id, "filename": filename,
            "total_size": 2 * MB, "chunk_size": MB,
        })
        return started

    def finish_upload(self, external_id):
        started = self.upload(external_id)
        self.assertEqual(started.status_code, 201, started.content)
        upload_id = started.json()["upload_id"]
        for index in (0, 1):
            part = b"a" * MB
            sent = self.api("put", f"media/uploads/{upload_id}/chunk/?index={index}", raw=part,
                            content_type="application/octet-stream")
            self.assertEqual(sent.status_code, 200, sent.content)
        return self.api("post", f"media/uploads/{upload_id}/complete/")


class BodyTests(ReviewTestCase):
    def test_a_nul_character_in_the_body_names_the_body(self):
        raw = json.dumps({"external_id": "x", "kind": "video", "title": "a\x00b", "filename": "a.mp4",
                          "total_size": 5, "chunk_size": 5}).encode()
        response = self.api("post", "media/uploads/", raw=raw)
        self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))

    def test_a_body_that_is_not_json_or_not_an_object_names_the_body(self):
        for raw in (b"{nao e json", b"[1, 2]", b""):
            with self.subTest(raw=raw):
                response = self.api("post", "media/uploads/", raw=raw)
                self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))

    def test_the_school_events_refuse_the_same_bodies_with_the_body_field(self):
        cases = [
            json.dumps({"contract": 1, "title": "a\x00b"}).encode(),
            b"{nao e json",
            b"[1, 2]",
        ]
        for raw in cases:
            with self.subTest(raw=raw):
                response = self.api("post", "school/events/", raw=raw)
                self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))

    def test_a_body_nested_too_deeply_is_a_400_not_a_500(self):
        deep = b'{"a":' + b"[" * 200 + b"]" * 200 + b"}"
        response = self.api("post", "media/uploads/", raw=deep)
        self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))
        response = self.api("post", "school/events/", raw=deep)
        self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))

    def test_a_body_nested_past_python_recursion_is_a_400_not_a_500(self):
        very_deep = b'{"a":' + b"[" * 5000 + b"]" * 5000 + b"}"
        response = self.api("post", "media/uploads/", raw=very_deep)
        self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))

    def test_a_lone_surrogate_is_refused_with_the_body_field(self):
        raw = json.dumps({"external_id": "x", "kind": "video", "title": "\ud800", "filename": "a.mp4",
                          "total_size": 5, "chunk_size": 5}).encode()
        response = self.api("post", "media/uploads/", raw=raw)
        self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))
        event = self.send("path.upserted", {"id": "t1", "title": "\ud800", "description": "", "type": "f",
                                            "status": "s", "stages": []})
        self.assertEqual((event.status_code, event.json()["field"]), (400, "body"))


class OldRouteBodyTests(ReviewTestCase):
    """The live routes of api.py (the old ones) refuse what cannot be stored, as the
    content routes do: a 400 that names the body, and nothing is changed."""

    def make_live(self):
        created = self.api("put", "lives/by-ref/aula-antiga/", {"title": "Aula"})
        self.assertEqual(created.status_code, 201, created.content)
        return created.json()["live"]["id"]

    def test_a_nul_in_a_patch_of_an_old_live_route_is_refused_and_nothing_changes(self):
        uid = self.make_live()
        response = self.api("patch", f"lives/{uid}/", raw=json.dumps({"title": "a\x00b"}).encode())
        self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))
        self.assertEqual(Live.objects.get(uid=uid).title, "Aula")

    def test_a_lone_surrogate_in_a_post_of_an_old_live_route_is_a_400(self):
        response = self.api("post", "lives/", raw=json.dumps({"title": "\ud800"}).encode())
        self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))

    def test_a_lone_surrogate_in_a_patch_of_an_old_live_route_is_a_400(self):
        uid = self.make_live()
        response = self.api("patch", f"lives/{uid}/", raw=json.dumps({"description": "\ud800"}).encode())
        self.assertEqual((response.status_code, response.json()["field"]), (400, "body"))

    def test_a_body_over_the_django_limit_is_413(self):
        # DATA_UPLOAD_MAX_MEMORY_SIZE is 10 MB in the settings: one byte more than that.
        over = b"x" * (10 * MB + 1)
        response = self.api("post", "media/uploads/", raw=over)
        self.assertEqual((response.status_code, response.json()["code"]), (413, "too_large"))
        response = self.api("post", "lives/", raw=over)
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["code"], "too_large")


class FileNameTests(ReviewTestCase):
    def test_a_name_ending_in_a_dot_is_checked_by_its_real_extension(self):
        response = self.upload("media:a", filename="aula.pdf.", kind="video")
        self.assertEqual((response.status_code, response.json()["field"]), (400, "kind"))
        response = self.upload("media:b", filename="Guia.PDF ", kind="video")
        self.assertEqual((response.status_code, response.json()["field"]), (400, "kind"))

    def test_a_video_with_a_trailing_dot_is_still_a_video(self):
        response = self.upload("media:c", filename="aula.mp4.", kind="video")
        self.assertEqual(response.status_code, 201, response.content)


class ArchivedTests(ReviewTestCase):
    def test_an_archived_version_never_stands_for_a_course(self):
        self.make_media("m1")
        self.make_media("m2")
        self.send("course.upserted", self.course("f-v1", "f", 1, "published", [self.lesson("l1", 1, "m1")]))
        self.send("course.upserted", self.course("f-v2", "f", 2, "archived", [self.lesson("l1", 1, "m2")]),
                  revision=1)
        self.assertEqual(self.items("course:f"), ["m1"])

    def test_a_course_with_only_archived_versions_is_empty_and_out_of_its_paths(self):
        self.make_media("m3")
        self.send("course.upserted", self.course("g-v1", "g", 1, "archived", [self.lesson("l1", 1, "m3")],
                                                 title="Antigo"))
        self.assertEqual(self.items("course:g"), [])
        playlist = ContentRef.objects.get(integration=self.integration, external_id="course:g").playlist
        self.assertEqual((playlist.title, playlist.visibility), ("Curso: Antigo", "private"))
        self.send("path.upserted", {"id": "t1", "title": "Trilha", "description": "", "type": "f",
                                    "status": "s", "stages": [{"id": "e1", "name": "E", "course_ids": ["g"]}]})
        self.assertEqual(self.items("path:t1"), [])

    def test_a_draft_is_not_played_even_over_an_archived_higher_version(self):
        # Only a published version is played: with none, the playlist is empty.
        self.make_media("m1")
        self.make_media("m2")
        self.send("course.upserted", self.course("h-v1", "h", 1, "draft", [self.lesson("l1", 1, "m1")]))
        self.send("course.upserted", self.course("h-v2", "h", 2, "archived", [self.lesson("l1", 1, "m2")]))
        self.assertEqual(self.items("course:h"), [])


class TrainingTests(ReviewTestCase):
    def live_of(self, school_id):
        ref = ContentRef.objects.get(integration=self.integration, external_id=f"event:{school_id}")
        return ref.live

    def test_a_training_back_online_after_its_live_aired_gets_a_new_live(self):
        first = self.send("event.upserted", self.training("ev-3f9a")).json()["refs"]["live"]["id"]
        Live.objects.filter(uid=first).update(status=Live.Status.LIVE, started_at=timezone.now(), publishing=False)
        with mock.patch("apps.live.services.schedule_finalize"):
            self.send("event.upserted", self.training("ev-3f9a", modality="presencial"), revision=2)
        self.assertEqual(Live.objects.get(uid=first).status, Live.Status.ENDED)

        second = self.send("event.upserted", self.training("ev-3f9a"), revision=3).json()["refs"]["live"]["id"]
        self.assertNotEqual(second, first)
        self.assertTrue(Live.objects.filter(uid=first).exists(), "the old live keeps its recording")
        self.assertEqual(self.live_of("ev-3f9a").uid, second)
        kept = ContentRef.objects.get(integration=self.integration, external_id=f"event:ev-3f9a#{first}")
        self.assertEqual(kept.live.uid, first)

    def test_a_training_resynced_puts_its_live_back_private(self):
        uid = self.send("event.upserted", self.training("ev-3f9a")).json()["refs"]["live"]["id"]
        Live.objects.filter(uid=uid).update(visibility=Media.Visibility.PUBLIC)
        self.send("event.upserted", self.training("ev-3f9a", status="realizado"), revision=2)
        self.assertEqual(Live.objects.get(uid=uid).visibility, Media.Visibility.PRIVATE)

    def test_the_status_is_read_without_case_and_only_cancelado_cancels(self):
        uid = self.send("event.upserted", self.training("ev-3f9a", status="Realizado")).json()["refs"]["live"]["id"]
        self.assertTrue(Live.objects.filter(uid=uid).exists(), "realizado does not cancel")
        again = self.send("event.upserted", self.training("ev-3f9a", status="AGENDADO"), revision=2)
        self.assertEqual(again.json()["refs"]["live"]["id"], uid)
        self.assertTrue(Live.objects.filter(uid=uid).exists(), "agendado does not cancel")
        cancelled = self.send("event.upserted", self.training("ev-3f9a", status="Cancelado"), revision=3)
        self.assertEqual(cancelled.json(), {"applied": True, "refs": {}})
        self.assertFalse(Live.objects.filter(uid=uid).exists(), "a cancelled training that never aired is deleted")
        made = self.send("event.upserted", self.training("ev-4b2c", status="agendado")).json()["refs"]["live"]["id"]
        upper = self.send("event.upserted", self.training("ev-4b2c", status="CANCELADO"), revision=2)
        self.assertEqual(upper.json(), {"applied": True, "refs": {}})
        self.assertFalse(Live.objects.filter(uid=made).exists(), "CANCELADO cancels as Cancelado does")

    def test_a_status_outside_the_contract_is_refused_with_its_field(self):
        response = self.send("event.upserted", self.training("ev-3f9a", status="adiado"))
        self.assertEqual((response.status_code, response.json()["field"]), (400, "data.status"))

    def test_the_cancelled_id_has_the_same_limit_as_the_training_id(self):
        response = self.send("event.cancelled", {"id": "e" * 58})
        self.assertEqual((response.status_code, response.json()["field"]), (400, "data.id"))


class ProcessingTests(ReviewTestCase):
    def test_a_queue_that_refuses_the_job_marks_the_item_failed(self):
        with mock.patch.object(process_media, "delay", side_effect=ConnectionError("broker down")), \
                self.captureOnCommitCallbacks(execute=True):
            response = self.finish_upload("media:queda")
        self.assertEqual(response.status_code, 201, response.content)
        media = Media.objects.get(uid=response.json()["media"]["id"])
        self.assertEqual(media.state, Media.State.FAILED)
        self.assertTrue(media.failure_reason, "the item says why it failed")

    def test_a_queued_item_is_handed_to_the_encoder_once_the_completion_commits(self):
        with mock.patch.object(process_media, "delay") as delay, \
                mock.patch.object(rebuild_school_playlists, "delay"):
            with self.captureOnCommitCallbacks(execute=False) as commits:
                response = self.finish_upload("media:fila")
            self.assertEqual(response.status_code, 201, response.content)
            delay.assert_not_called()  # nothing is queued before the transaction commits
            self.assertTrue(commits, "the queueing waits for the commit")
            for callback in commits:
                callback()
        media = Media.objects.get(uid=response.json()["media"]["id"])
        self.assertEqual(media.state, Media.State.PENDING)
        delay.assert_called_once_with(str(media.pk))

    def test_the_rebuild_waits_for_the_commit_and_then_runs_as_a_task(self):
        """A school media item that arrives joins its playlists in a task that runs once
        the completion commits: the upload's answer does not wait for the rebuild, and
        a rebuild that runs twice leaves the playlists as they were."""
        self.send("course.upserted", self.course("f-v1", "f", 1, "published", [self.lesson("l1", 1, "rede")]))
        self.assertEqual(self.items("course:f"), [])
        with mock.patch.object(process_media, "delay"), \
                mock.patch.object(rebuild_school_playlists, "delay") as rebuild:
            with self.captureOnCommitCallbacks(execute=False) as commits:
                response = self.finish_upload("media:rede")
            self.assertEqual(response.status_code, 201, response.content)
            rebuild.assert_not_called()  # the answer does not wait for the playlists
            self.assertEqual(self.items("course:f"), [])
            for callback in commits:
                callback()
        rebuild.assert_called_once_with(self.integration.pk, "media:rede")
        self.assertEqual(rebuild_school_playlists(self.integration.pk, "media:rede"), "rebuilt")
        self.assertEqual(self.items("course:f"), ["media:rede"])
        rebuild_school_playlists(self.integration.pk, "media:rede")  # again: the same playlist
        self.assertEqual(self.items("course:f"), ["media:rede"])

    def test_a_queue_that_refuses_the_rebuild_runs_it_here(self):
        self.send("course.upserted", self.course("f-v1", "f", 1, "published", [self.lesson("l1", 1, "rede2")]))
        with mock.patch.object(process_media, "delay"), \
                mock.patch.object(rebuild_school_playlists, "delay", side_effect=ConnectionError("broker down")), \
                self.captureOnCommitCallbacks(execute=True):
            response = self.finish_upload("media:rede2")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.items("course:f"), ["media:rede2"])


class OldRouteInputTests(ReviewTestCase):
    """The old routes of api.py refuse text PostgreSQL cannot store (a NUL character,
    a lone surrogate) before any query runs: an identifier in the path answers 404,
    a query value answers 400 with its field. Checked here with the query itself
    forbidden, because the test database (SQLite) would accept the NUL."""

    def refuse_query(self):
        return mock.patch.object(Live.objects, "filter", side_effect=AssertionError("a query ran"))

    def test_a_nul_in_an_identifier_of_an_old_route_is_a_404_before_any_query(self):
        with self.refuse_query():
            response = self.api("get", "lives/a%00b/")
        self.assertEqual((response.status_code, response.json()["code"]), (404, "not_found"))

    def test_a_nul_in_a_student_identifier_is_a_404_before_any_query(self):
        with mock.patch.object(ExternalIdentity.objects, "filter", side_effect=AssertionError("a query ran")):
            response = self.api("get", "students/aluno%00x/")
        self.assertEqual((response.status_code, response.json()["code"]), (404, "not_found"))

    def test_a_nul_in_a_query_value_is_a_400_naming_the_field_before_any_query(self):
        with self.refuse_query():
            response = self.api("get", "lives/?status=a%00b")
        self.assertEqual((response.status_code, response.json()["field"]), (400, "status"))

    def test_a_nul_in_the_page_query_is_a_400_before_any_query(self):
        with self.refuse_query():
            response = self.api("get", "lives/?page=%00")
        self.assertEqual((response.status_code, response.json()["field"]), (400, "page"))

    def test_values_that_can_be_stored_still_reach_the_view(self):
        response = self.api("get", "lives/?status=agendado")
        self.assertEqual(response.status_code, 200, response.content)


class RebuildDurabilityTests(ReviewTestCase):
    """What a school media item owes its playlists is kept until a rebuild succeeds:
    the mark is written with the arrival, a failing task keeps it and is retried with
    backoff, the periodic sweep rebuilds what is still owed, and a rebuild run twice
    changes nothing."""

    def arrive(self, external_id):
        """The school's course uses the item, which arrives with its completion."""
        self.send("course.upserted", self.course("f-v1", "f", 1, "published", [self.lesson("l1", 1, "dura")]))
        with mock.patch.object(process_media, "delay"), \
                mock.patch.object(rebuild_school_playlists, "delay") as rebuild:
            with self.captureOnCommitCallbacks(execute=False) as commits:
                response = self.finish_upload(external_id)
            self.assertEqual(response.status_code, 201, response.content)
            self.assertTrue(SchoolRebuild.objects.filter(integration=self.integration,
                                                         external_id=external_id).exists(),
                            "the mark is written with the arrival, before the queue runs")
            for callback in commits:
                callback()
        self.assertEqual(rebuild.call_count, 1)

    def mark(self, external_id):
        return SchoolRebuild.objects.filter(integration=self.integration, external_id=external_id)

    def test_a_failing_rebuild_keeps_its_mark_and_the_playlist_is_untouched(self):
        self.arrive("media:dura")
        with mock.patch("apps.integrations.school_events.rebuild_for_media", side_effect=RuntimeError("down")):
            with self.assertRaises(RuntimeError):
                rebuild_school_playlists(self.integration.pk, "media:dura")
        self.assertTrue(self.mark("media:dura").exists(), "a failed rebuild owes the playlists still")
        self.assertEqual(self.items("course:f"), [])

    def test_a_failing_rebuild_is_retried_with_backoff_then_left_for_the_sweep(self):
        self.assertEqual((rebuild_school_playlists.max_retries, rebuild_school_playlists.retry_backoff,
                          rebuild_school_playlists.retry_backoff_max), (6, 30, 30 * 60))
        self.arrive("media:dura")
        with mock.patch("apps.integrations.school_events.rebuild_for_media", side_effect=RuntimeError("down")) as run:
            result = rebuild_school_playlists.apply(args=(self.integration.pk, "media:dura"))
        self.assertEqual(run.call_count, 7, "the first try and six retries")
        self.assertEqual(result.state, "FAILURE")
        self.assertTrue(self.mark("media:dura").exists())

    def test_the_sweep_rebuilds_what_is_owed_and_clears_the_mark(self):
        self.arrive("media:dura")
        self.assertEqual(self.items("course:f"), [], "the queue has not run the rebuild yet")
        self.mark("media:dura").update(requested_at=timezone.now() - timedelta(minutes=10))
        self.assertEqual(sweep_school_rebuilds(), 1)
        self.assertEqual(self.items("course:f"), ["media:dura"])
        self.assertFalse(self.mark("media:dura").exists())

    def test_a_rebuild_run_twice_changes_nothing(self):
        self.arrive("media:dura")
        self.assertEqual(rebuild_school_playlists(self.integration.pk, "media:dura"), "rebuilt")
        before = self.items("course:f")
        self.assertEqual(rebuild_school_playlists(self.integration.pk, "media:dura"), "nothing owed")
        self.assertEqual(sweep_school_rebuilds(), 0)
        self.assertEqual(self.items("course:f"), before)
        self.assertEqual(before, ["media:dura"])

    def test_a_recent_mark_is_left_for_the_queue(self):
        self.arrive("media:dura")
        self.assertEqual(sweep_school_rebuilds(), 0)
        self.assertTrue(self.mark("media:dura").exists())
        self.assertEqual(self.items("course:f"), [])


    def test_a_mark_renewed_while_the_rebuild_runs_survives_the_older_rebuild(self):
        """A newer arrival of the same item re-marks it while an older rebuild runs.
        The older rebuild must not clear that newer mark: it is owed still."""
        self.arrive("media:dura")

        def renewed_meanwhile(integration, external_id):
            SchoolRebuild.objects.filter(integration=integration, external_id=external_id).update(
                requested_at=timezone.now() + timedelta(minutes=1),
            )

        with mock.patch("apps.integrations.school_events.rebuild_for_media", side_effect=renewed_meanwhile):
            self.assertEqual(rebuild_school_playlists(self.integration.pk, "media:dura"), "rebuilt")
        self.assertTrue(self.mark("media:dura").exists(), "a newer arrival's mark is not cleared by an older rebuild")


class RenewedItemTests(ReviewTestCase):
    def test_a_failed_item_renewed_by_a_new_file_starts_a_new_window_in_the_sweep(self):
        from types import SimpleNamespace

        from . import content_api

        media = self.make_media("renovada")
        Media.objects.filter(pk=media.pk).update(
            state=Media.State.FAILED, redispatched_at=timezone.now() - timedelta(hours=2),
        )
        media.refresh_from_db()
        upload = SimpleNamespace(
            title="Nova", description="", kind=Media.Kind.VIDEO,
            session=SimpleNamespace(filename="nova.mp4", total_size=2 * MB),
        )
        content_api._renew(media, upload)
        media.refresh_from_db()
        self.assertEqual((media.state, media.redispatched_at), (Media.State.PENDING, None))
