from django.contrib import admin

from .models import ExternalIdentity, Integration, VideoProgress


class IdentityInline(admin.TabularInline):
    model = ExternalIdentity
    extra = 0
    fields = ["external_id", "name", "email", "is_moderator", "last_seen_at", "user"]
    readonly_fields = ["external_id", "name", "email", "is_moderator", "last_seen_at", "user"]
    can_delete = False
    show_change_link = True

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Integration)
class IntegrationAdmin(admin.ModelAdmin):
    list_display = ["name", "owner", "key", "is_active", "created_at", "last_used_at"]
    list_filter = ["is_active"]
    search_fields = ["name", "key", "owner__email"]
    # The secret is shown and replaced on the integration's page in the
    # studio, never here.
    fields = ["name", "owner", "key", "origins", "is_active", "created_at", "last_used_at"]
    readonly_fields = ["key", "created_at", "last_used_at"]
    raw_id_fields = ["owner"]
    inlines = [IdentityInline]


@admin.register(ExternalIdentity)
class ExternalIdentityAdmin(admin.ModelAdmin):
    list_display = ["name", "external_id", "integration", "is_moderator", "last_seen_at"]
    list_filter = ["integration", "is_moderator"]
    search_fields = ["name", "external_id", "email"]
    readonly_fields = ["integration", "external_id", "user", "name", "email", "picture_url",
                       "is_moderator", "created_at", "last_seen_at"]

    def has_add_permission(self, request):
        return False


@admin.register(VideoProgress)
class VideoProgressAdmin(admin.ModelAdmin):
    """What each person watched of each video: to look at, not to edit (the
    count is the server's, see progress.py)."""

    list_display = ["identity", "media", "context", "seconds", "duration", "completed_at", "last_seen"]
    list_filter = ["identity__integration", "context", ("completed_at", admin.EmptyFieldListFilter)]
    search_fields = ["identity__name", "identity__external_id", "media__title", "media__uid"]
    readonly_fields = ["identity", "media", "context", "ranges", "seconds", "position", "duration", "completed_at",
                       "first_seen", "last_seen", "paced_until"]

    def has_add_permission(self, request):
        return False
