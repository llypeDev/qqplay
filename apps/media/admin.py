from django import forms
from django.contrib import admin
from django.utils.html import format_html_join
from django.utils.translation import gettext_lazy as _

from .models import Category, Chapter, Comment, Media, Playlist, PlaylistItem, Subtitle


class MediaAdminForm(forms.ModelForm):
    class Meta:
        model = Media
        fields = "__all__"
        widgets = {
            # The default widget links the current file by its plain address, which
            # a private item does not serve. The signed links are shown read-only.
            "file": forms.FileInput,
            "poster": forms.FileInput,
        }


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "slug", "parent"]
    search_fields = ["name"]
    prepopulated_fields = {"slug": ("name",)}


class ChapterInline(admin.TabularInline):
    model = Chapter
    extra = 0


class SubtitleInline(admin.TabularInline):
    model = Subtitle
    extra = 0


@admin.register(Media)
class MediaAdmin(admin.ModelAdmin):
    form = MediaAdminForm
    list_display = ["title", "kind", "state", "visibility", "owner", "created_at"]
    list_filter = ["kind", "state", "visibility", "created_at"]
    search_fields = ["title", "uid", "owner__email"]
    readonly_fields = ["uid", "size_bytes", "duration_seconds", "width", "height", "views_count", "signed_links"]
    raw_id_fields = ["owner", "category"]
    inlines = [ChapterInline, SubtitleInline]
    date_hierarchy = "created_at"

    @admin.display(description=_("Links to the files"))
    def signed_links(self, obj):
        """Signed links, so an administrator can open a private item's files too."""
        if not obj.pk:
            return "-"
        links = [(label, url) for label, url in ((_("original"), obj.file_url), (_("poster"), obj.poster_url)) if url]
        if not links:
            return "-"
        return format_html_join(" · ", '<a href="{}" target="_blank" rel="noopener">{}</a>',
                                ((url, label) for label, url in links))


class PlaylistItemInline(admin.TabularInline):
    model = PlaylistItem
    extra = 0
    raw_id_fields = ["media"]


@admin.register(Playlist)
class PlaylistAdmin(admin.ModelAdmin):
    list_display = ["title", "owner", "visibility", "created_at"]
    search_fields = ["title", "owner__email"]
    raw_id_fields = ["owner"]
    inlines = [PlaylistItemInline]


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ["media", "author", "timestamp", "is_hidden", "created_at"]
    list_filter = ["is_hidden", "created_at"]
    search_fields = ["body", "author__email", "media__title"]
    raw_id_fields = ["media", "author", "parent"]
