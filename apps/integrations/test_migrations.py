"""The migrations that bring existing data along: a path that existed before its
status is published (0012), and reverting the lessons of video progress keeps
one record per person and video (0011). Each test moves the real schema back,
puts data in the state it had, and moves it forward again."""

import time
from datetime import timedelta

from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone

from apps.media.models import Media

from . import identities, tokens
from .models import Integration, SchoolPath, VideoProgress
from .tests import SITE, make_user

def historical(node):
    """The models as they were after the migration ``node``."""
    return MigrationExecutor(connection).loader.project_state([node]).apps

class SiteData(TransactionTestCase):
    def setUp(self):
        self.owner = make_user("prof@example.com")
        self.integration = Integration.objects.create(owner=self.owner, name="Escola Virtual", origins=SITE)
        now = int(time.time())
        token = tokens.sign({"sub": "42", "name": "Ana Lima", "iat": now, "exp": now + 600}, self.integration)
        self.ana = identities.sync(tokens.verify(token))
        self.media = Media.objects.create(
            owner=self.owner, title="Aula gravada", state=Media.State.READY, visibility=Media.Visibility.PRIVATE,
            file="media/x/aula.mp4", duration_seconds=100.0,
        )

class PathStatusMigrationTests(SiteData):
    def test_a_path_from_before_the_status_is_published(self):
        call_command("migrate", "integrations", "0011_video_progress_context", verbosity=0)
        try:
            OldPath = historical(("integrations", "0011_video_progress_context")).get_model("integrations", "SchoolPath")
            OldPath.objects.create(integration_id=self.integration.pk, school_id="t1", title="Trilha A",
                                   description="", stages=[])
        finally:
            call_command("migrate", "integrations", verbosity=0)
        self.assertEqual(SchoolPath.objects.get(school_id="t1").status, "published")


class VideoProgressMigrationTests(SiteData):
    def record(self, media, context, seconds, minutes):
        return VideoProgress.objects.create(
            identity=self.ana, media=media, context=context, seconds=seconds, duration=100.0,
            last_seen=timezone.now() + timedelta(minutes=minutes), first_seen=timezone.now(),
        )

    def test_reverting_the_lessons_keeps_one_record_per_person_and_video(self):
        other = Media.objects.create(
            owner=self.owner, title="Outra", state=Media.State.READY, visibility=Media.Visibility.PRIVATE,
            file="media/x/outra.mp4", duration_seconds=100.0,
        )
        # Same video in three lessons: the most seconds wins; on a tie, the latest.
        self.record(self.media, "aula.A", 50, 1)
        tie_later = self.record(self.media, "aula.B", 50, 2)
        self.record(self.media, "aula.C", 30, 3)
        # Another video: the most seconds wins even when it was seen first.
        most = self.record(other, "aula.D", 40, 0)
        self.record(other, "aula.E", 10, 5)
        keep = {tie_later.pk, most.pk}
        call_command("migrate", "integrations", "0010_school_rebuild", verbosity=0)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT id FROM integrations_videoprogress")
                left = {row[0] for row in cursor.fetchall()}
            self.assertEqual(left, keep)
        finally:
            call_command("migrate", "integrations", verbosity=0)
        found = list(VideoProgress.objects.values_list("pk", "context"))
        self.assertEqual(sorted(pk for pk, _context in found), sorted(keep))
        self.assertEqual({context for _pk, context in found}, {""})  # the lesson is what reverting loses

    def test_reverting_without_several_lessons_keeps_every_record(self):
        other = Media.objects.create(
            owner=self.owner, title="Outra", state=Media.State.READY, visibility=Media.Visibility.PRIVATE,
            file="media/x/outra.mp4", duration_seconds=100.0,
        )
        kept = {self.record(self.media, "aula.A", 50, 1).pk, self.record(other, "", 20, 2).pk}
        call_command("migrate", "integrations", "0010_school_rebuild", verbosity=0)
        call_command("migrate", "integrations", verbosity=0)
        self.assertEqual(set(VideoProgress.objects.values_list("pk", flat=True)), kept)
