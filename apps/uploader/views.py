"""Chunked upload endpoints.

    POST   /api/v1/uploads/                 start a session
    GET    /api/v1/uploads/<id>/            where did we get to? (used to resume)
    DELETE /api/v1/uploads/<id>/            abandon the session and its bytes
    PUT    /api/v1/uploads/<id>/chunk/?index=N
    POST   /api/v1/uploads/<id>/complete/   turn the bytes into a media item

The steps themselves live in services.py, shared with the school's server
(apps/integrations/content_api.py).
"""
from django.db import transaction
from django.http import Http404
from django.utils.translation import gettext as _
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.media.api import kind_for
from apps.media.models import Category, Media

from . import services
from .models import UploadSession
from .services import UploadRefused


class UploadSessionSerializer(serializers.ModelSerializer):
    expected_chunks = serializers.IntegerField(read_only=True)
    progress = serializers.FloatField(read_only=True)

    class Meta:
        model = UploadSession
        fields = [
            "id", "filename", "content_type", "total_size", "chunk_size",
            "next_index", "received_bytes", "expected_chunks", "progress",
            "completed", "media_uid", "created_at",
        ]
        read_only_fields = fields


class StartUploadSerializer(serializers.Serializer):
    filename = serializers.CharField(max_length=255)
    total_size = serializers.IntegerField(min_value=1)
    chunk_size = serializers.IntegerField(required=False, default=services.DEFAULT_CHUNK)
    content_type = serializers.CharField(required=False, allow_blank=True, default="")


def _refused(error: UploadRefused) -> Response:
    return Response({"detail": error.message, **error.extra}, status=error.status)


class StartUploadView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        payload = StartUploadSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        try:
            session = services.start(
                request.user,
                filename=data["filename"],
                total_size=data["total_size"],
                chunk_size=data["chunk_size"],
                content_type=data["content_type"],
            )
        except UploadRefused as error:
            return _refused(error)
        return Response(UploadSessionSerializer(session).data, status=status.HTTP_201_CREATED)


class UploadSessionView(APIView):
    """Report a session so a browser can resume it, or abandon it."""

    permission_classes = [IsAuthenticated]

    def get(self, request, session_id):
        session = _session_for(request, session_id)
        # The part file is the truth: if bytes were lost, start that chunk again.
        on_disk = session.bytes_on_disk()
        if not session.completed and on_disk != session.received_bytes:
            session.realign(on_disk)
        return Response(UploadSessionSerializer(session).data)

    def delete(self, request, session_id):
        session = _session_for(request, session_id)
        if session.completed:
            return Response({"detail": _("This upload was already completed.")}, status=400)
        session.discard_part()
        session.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ChunkUploadView(APIView):
    permission_classes = [IsAuthenticated]

    def put(self, request, session_id):
        session = _session_for(request, session_id)
        try:
            index = int(request.query_params.get("index", ""))
        except (TypeError, ValueError):
            if session.completed:
                return _refused(UploadRefused(_("This upload was already completed.")))
            return Response({"detail": _("The index query parameter is required.")}, status=400)

        try:
            declared = int(request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            declared = 0
        try:
            services.write_part(session, index, request._request, declared)
        except UploadRefused as error:
            return _refused(error)

        return Response(UploadSessionSerializer(session).data)


class CompleteUploadView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, session_id):
        session = _session_for(request, session_id)
        try:
            services.ensure_complete(session)
        except UploadRefused as error:
            return _refused(error)

        title = (request.data.get("title") or "").strip() or session.filename.rsplit(".", 1)[0]
        visibility = request.data.get("visibility", Media.Visibility.PUBLIC)
        if visibility not in Media.Visibility.values:
            return Response({"detail": _("Invalid visibility.")}, status=400)

        category = None
        category_id = request.data.get("category")
        if category_id not in (None, ""):
            category = Category.objects.filter(pk=category_id).first()
            if category is None:
                return Response({"detail": _("Unknown category.")}, status=400)

        with transaction.atomic():
            media = Media(
                title=title[:255],
                description=(request.data.get("description") or "")[:10000],
                owner=request.user,
                original_name=session.filename,
                size_bytes=session.total_size,
                kind=kind_for(session.filename, session.content_type),
                visibility=visibility,
                category=category,
            )
            services.attach(session, media)
            # Queued once the completion commits. A queue that refuses the job marks the
            # item failed at once. A queue that accepts it and then loses the message
            # leaves the item pending: uploader.requeue_stuck_media queues it once more
            # after STUCK_AFTER, and fails it if it still does not start (uploader/tasks.py).
            transaction.on_commit(lambda: services.queue_processing(media.pk))

        services.discard(session)
        media.refresh_from_db(fields=["state"])

        return Response(
            {"media_uid": media.uid, "state": media.state, "url": f"/view/{media.uid}/"},
            status=status.HTTP_201_CREATED,
        )


def _session_for(request, session_id) -> UploadSession:
    # Sessions the school's server opened (apps.integrations) are finished by
    # that server, under its external id, and never from the browser.
    session = UploadSession.objects.filter(
        pk=session_id, owner=request.user, api_upload__isnull=True,
    ).first()
    if session is None:
        raise Http404("upload session not found")
    return session
