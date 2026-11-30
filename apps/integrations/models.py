"""Integrations: another site that shows lives and their chat to its own people.

A school's site signs a short token for the student who is signed in there
(see ``tokens.py``); QQplay checks it with the integration's secret and lets
that student into the live's chat under the name and picture the school gave,
with no QQplay account to create and no password to remember.

``Integration``
    One site. Its ``key`` names it in tokens and embed codes and is public;
    its ``secret`` signs the tokens and never leaves the two servers. It
    belongs to a creator: it opens that creator's private lives to the site's
    people, and lets the site's teachers moderate their chat.
``ExternalIdentity``
    A person of that site, by the id the site gave them, and the QQplay
    account their messages and reactions are kept under. That account has no
    password: the only way in is through the site.
``VideoProgress``
    What one of those people watched of a video of the library: the stretches
    really played, and whether that was enough to call it completed (see
    ``progress.py``).
"""
import hashlib
import re
import secrets
import uuid
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


#: Among a person's classes: every class there is. A site gives it to its
#: teachers and staff, who open the lives of all of them.
EVERY_CLASS = "*"


def class_names(groups) -> list[str]:
    """A person's classes as a page shows them."""
    return [str(_("every class")) if name == EVERY_CLASS else name for name in groups or []]


def new_key() -> str:
    return "sch_" + secrets.token_hex(8)


def new_secret() -> str:
    return secrets.token_urlsafe(32)


def new_hook_secret() -> str:
    return secrets.token_urlsafe(24)


WEB_SCHEMES = ("http", "https")
#: Mobile apps made with Capacitor or Ionic serve their pages from these
#: (capacitor://localhost on iOS), so a school can list its app as a site.
APP_SCHEMES = ("capacitor", "ionic")


def normalize_origin(value: str) -> str:
    """'https://Escola.com.br/aulas' -> 'https://escola.com.br'; '' if not an origin."""
    value = (value or "").strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value if "://" in value else f"https://{value}")
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme not in WEB_SCHEMES + APP_SCHEMES or not parts.hostname:
        return ""
    # Only what a host name is made of: the origins go into the frames'
    # Content-Security-Policy as they are.
    if not re.fullmatch(r"(\*\.)?[a-z0-9-]+(\.[a-z0-9-]+)*|[0-9a-f.]*:[0-9a-f:.]*", parts.hostname.lower()):
        return ""
    port = f":{port}" if port and port not in (80, 443) else ""
    host = parts.hostname.lower()
    if ":" in host:  # IPv6
        host = f"[{host}]"
    return f"{parts.scheme}://{host}{port}"


class Integration(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="integrations",
        verbose_name=_("owner"),
    )
    name = models.CharField(max_length=120, verbose_name=_("name"))
    key = models.CharField(max_length=40, unique=True, default=new_key, editable=False, verbose_name=_("key"))
    secret = models.CharField(max_length=80, default=new_secret, editable=False, verbose_name=_("secret"))
    #: The secret before the last change, still accepted until a moment, so a
    #: new one can reach the site's server without signing everyone out.
    previous_secret = models.CharField(max_length=80, blank=True, editable=False, verbose_name=_("previous secret"))
    previous_secret_until = models.DateTimeField(null=True, blank=True, verbose_name=_("previous secret valid until"))
    #: One origin per line (https://escola.com.br). Embeds only sign people in
    #: on pages from these sites.
    origins = models.TextField(blank=True, verbose_name=_("allowed sites"))
    is_active = models.BooleanField(default=True, verbose_name=_("active"))
    #: Where QQplay posts its news (live started, ended, recording ready,
    #: video completed), signed with the secret (see webhooks.py).
    webhook_url = models.URLField(max_length=500, blank=True, verbose_name=_("webhook address"))
    # How the frames look on the site.
    accent_color = models.CharField(max_length=7, blank=True, verbose_name=_("accent colour"))
    chat_title = models.CharField(max_length=60, blank=True, verbose_name=_("chat title"))
    staff_label = models.CharField(max_length=30, blank=True, verbose_name=_("badge of the host and moderators"))
    hide_branding = models.BooleanField(default=False, verbose_name=_("hide the portal's name"))
    #: A frame's address opened by itself, outside a page of the listed sites:
    #: the school's mobile app (a WebView) or a link sent to the students.
    allow_direct = models.BooleanField(default=False, verbose_name=_("open directly (apps and links)"))
    #: Sessions made before this moment are over: set when it is turned off.
    sessions_since = models.DateTimeField(null=True, blank=True, editable=False, verbose_name=_("sessions valid since"))
    # Schools with no server of their own to sign tokens (a members area, a
    # course platform): the people enrolled are listed here (Enrolment) and...
    #: ...sign in with a code sent to their e-mail, in the frame or on the
    #: class page, or...
    email_login = models.BooleanField(default=False, verbose_name=_("sign in with a code by e-mail"))
    #: ...are taken at the platform's word: the e-mail its page writes into
    #: the embed code (a merge tag), accepted for enrolled students only.
    declared_login = models.BooleanField(default=False, verbose_name=_("trust the e-mail the platform's page gives"))
    #: In the address the sales platforms post their purchases to (hooks.py).
    hook_secret = models.CharField(
        max_length=48, default=new_hook_secret, editable=False, verbose_name=_("secret of the purchases address")
    )
    #: The platform's own token or signing key for those posts, when it has one.
    hook_token = models.CharField(max_length=200, blank=True, verbose_name=_("the platform's webhook token"))
    created_at = models.DateTimeField(default=timezone.now, verbose_name=_("created at"))
    last_used_at = models.DateTimeField(null=True, blank=True, verbose_name=_("last used at"))

    class Meta:
        verbose_name = _("integration")
        verbose_name_plural = _("integrations")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.name

    @property
    def origin_list(self) -> list[str]:
        seen = []
        for line in self.origins.splitlines():
            origin = normalize_origin(line)
            if origin and origin not in seen:
                seen.append(origin)
        return seen

    def clean(self):
        bad = [line.strip() for line in self.origins.splitlines() if line.strip() and not normalize_origin(line)]
        if bad:
            raise ValidationError({"origins": _("Not a site address: %(value)s") % {"value": bad[0]}})
        self.origins = "\n".join(self.origin_list)
        if self.accent_color and not re.fullmatch(r"#[0-9a-fA-F]{6}", self.accent_color):
            raise ValidationError({"accent_color": _("A colour like #22d3ee.")})
        if self.webhook_url and urlsplit(self.webhook_url).scheme != "https":
            raise ValidationError({"webhook_url": _("The webhook address must start with https://.")})

    def frame_ancestors(self) -> str:
        """The Content-Security-Policy that lets only the listed sites (and
        the portal itself, for the studio's preview) show its frames. Empty
        with no sites listed: no policy at all, so the frames also show in
        pages no source could name (sandboxed wrappers, HTML given to an app).
        """
        sites = self.origin_list
        return "frame-ancestors 'self' " + " ".join(sites) if sites else ""

    @property
    def accent_ink(self) -> str:
        """Black or white, whichever reads better on the accent colour."""
        if not self.accent_color:
            return ""
        r, g, b = (int(self.accent_color[i:i + 2], 16) for i in (1, 3, 5))
        return "#05070c" if (0.299 * r + 0.587 * g + 0.114 * b) > 150 else "#ffffff"

    def allows_origin(self, origin: str) -> bool:
        """Listed as it is, or under a listed wildcard: https://*.escola.com.br
        takes every subdomain and not escola.com.br itself, as browsers read
        it in the frames' policy."""
        origin = normalize_origin(origin)
        if not origin:
            return False
        scheme, _sep, host = origin.partition("://")
        for site in self.origin_list:
            if site == origin:
                return True
            site_scheme, _sep, site_host = site.partition("://")
            if site_host.startswith("*.") and site_scheme == scheme and host.endswith(site_host[1:]):
                return True
        return False

    @staticmethod
    def version_of(secret: str) -> str:
        return hashlib.sha256(secret.encode()).hexdigest()[:10]

    @property
    def secret_version(self) -> str:
        """Changes when the secret is replaced, which ends the sessions made
        with the old one once it stops being accepted."""
        return self.version_of(self.secret)

    def secrets_in_force(self, now=None) -> list[str]:
        now = now or timezone.now()
        found = [self.secret]
        if self.previous_secret and self.previous_secret_until and self.previous_secret_until > now:
            found.append(self.previous_secret)
        return found

    def rotate_secret(self, grace_hours: int = 0) -> None:
        """A new secret. The old one keeps working ``grace_hours`` more, or
        stops at once (everyone signed in through the site is signed out)."""
        if grace_hours > 0:
            self.previous_secret = self.secret
            self.previous_secret_until = timezone.now() + timedelta(hours=grace_hours)
        else:
            self.previous_secret = ""
            self.previous_secret_until = None
        self.secret = new_secret()
        self.save(update_fields=["secret", "previous_secret", "previous_secret_until"])

    def grants_live(self, live) -> bool:
        """The site's people may see this live even when it is private. A live
        another school made (content_api) is that school's alone."""
        return self.is_active and live.owner_id == self.owner_id and not self.made_elsewhere(live=live)

    def grants_media(self, media) -> bool:
        """...and this video of the library, the live's recording included, unless
        another school made it."""
        return self.is_active and media.owner_id == self.owner_id and not self.made_elsewhere(media=media)

    def made_elsewhere(self, **link) -> bool:
        """True when a school other than this integration made the object: its
        ContentRef (link is media=, live= or playlist=) names that school."""
        return ContentRef.objects.filter(**link).exclude(integration=self).exists()


class ExternalIdentity(models.Model):
    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="identities",
        verbose_name=_("integration"),
    )
    #: The person's id on the site, as the site's tokens give it.
    external_id = models.CharField(max_length=200, verbose_name=_("id on the site"))
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="external_identity",
        verbose_name=_("account"),
    )
    name = models.CharField(max_length=120, blank=True, verbose_name=_("name"))
    email = models.EmailField(blank=True, verbose_name=_("email address"))
    picture_url = models.URLField(max_length=1000, blank=True, verbose_name=_("picture address"))
    is_moderator = models.BooleanField(default=False, verbose_name=_("moderator"))
    #: The person's classes on the site, as its tokens give them (lower case).
    groups = models.JSONField(default=list, blank=True, verbose_name=_("classes"))
    #: Blocked by the creator: may not sign in through the site any more.
    is_blocked = models.BooleanField(default=False, verbose_name=_("blocked"))
    #: Sessions made before this moment are over: set when they are blocked.
    sessions_since = models.DateTimeField(null=True, blank=True, editable=False, verbose_name=_("sessions valid since"))
    created_at = models.DateTimeField(default=timezone.now, verbose_name=_("created at"))
    last_seen_at = models.DateTimeField(null=True, blank=True, verbose_name=_("last seen at"))

    class Meta:
        verbose_name = _("person from an integration")
        verbose_name_plural = _("people from integrations")
        constraints = [
            models.UniqueConstraint(fields=["integration", "external_id"], name="one_account_per_person_per_site")
        ]

    def __str__(self) -> str:
        return f"{self.name or self.external_id} ({self.integration})"

    @property
    def class_names(self) -> list[str]:
        return class_names(self.groups)

    def in_groups(self, groups) -> bool:
        """Belongs to one of these classes. No classes: any person does. And
        someone the site puts in every class ("*", for teachers and staff)
        always does."""
        mine = set(self.groups or [])
        return not groups or EVERY_CLASS in mine or bool(set(groups) & mine)


class VideoProgress(models.Model):
    """How much of a video a person of a site really watched (progress.py)."""

    # Neither has an index of its own: the constraint below starts with the
    # person, and both indexes with the video.
    identity = models.ForeignKey(
        ExternalIdentity, on_delete=models.CASCADE, related_name="video_progress", db_index=False,
        verbose_name=_("person"),
    )
    media = models.ForeignKey(
        "media.Media", on_delete=models.CASCADE, related_name="progress", db_index=False,
        verbose_name=_("media item"),
    )
    #: The lesson the person watched it in (the ``ctx`` of their token, see
    #: tokens.py); "" for the video itself, with no lesson around it.
    context = models.CharField(max_length=64, blank=True, default="", verbose_name=_("lesson context"))
    #: The stretches played, as [start, end] pairs in seconds, in order and
    #: never overlapping: watching the same minute twice counts once.
    ranges = models.JSONField(default=list, blank=True, verbose_name=_("stretches watched"))
    #: Their total length.
    seconds = models.FloatField(default=0, verbose_name=_("seconds watched"))
    position = models.FloatField(default=0, verbose_name=_("last position"))
    #: The video's length when the last notice came: what the share is of.
    duration = models.FloatField(default=0, verbose_name=_("duration in seconds"))
    #: Set once, when what was watched first reached the share that completes.
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name=_("completed at"))
    first_seen = models.DateTimeField(default=timezone.now, verbose_name=_("started at"))
    #: When the player last said something.
    last_seen = models.DateTimeField(default=timezone.now, verbose_name=_("last seen at"))
    #: The moment on the server's clock up to which what was counted is paid
    #: for: a new stretch is worth what the clock has run past it, and moves
    #: it forward (progress.py). It is what keeps many notices in a hurry
    #: from being worth more than one.
    paced_until = models.DateTimeField(null=True, blank=True, editable=False, verbose_name=_("paced until"))

    class Meta:
        verbose_name = _("video progress")
        verbose_name_plural = _("video progress")
        ordering = ["-seconds"]
        constraints = [
            models.UniqueConstraint(
                fields=["identity", "media", "context"], name="one_progress_per_person_video_context",
            )
        ]
        indexes = [
            models.Index(fields=["media", "-seconds"], name="progress_by_video"),
            models.Index(fields=["media", "completed_at"], name="progress_completed"),
        ]

    def __str__(self) -> str:
        return f"{self.identity} ({self.media}): {self.seconds:.0f}s"

    @property
    def percent(self) -> float:
        """The share of the video watched, 0 to 100."""
        if self.duration <= 0:
            return 0.0
        return round(min(100.0, self.seconds / self.duration * 100), 1)

    @property
    def completed(self) -> bool:
        return self.completed_at is not None


class WebhookDelivery(models.Model):
    """One news item posted to a site's webhook, kept to show what was sent."""

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="deliveries", verbose_name=_("integration"),
    )
    event = models.CharField(max_length=40, verbose_name=_("event"))
    #: What the news is about (a live's id), so the same news goes out once.
    subject = models.CharField(max_length=64, blank=True, verbose_name=_("subject"))
    url = models.URLField(max_length=500, verbose_name=_("address"))
    payload = models.JSONField(default=dict, verbose_name=_("content"))
    attempts = models.PositiveSmallIntegerField(default=0, verbose_name=_("attempts"))
    status_code = models.PositiveSmallIntegerField(null=True, blank=True, verbose_name=_("answer code"))
    ok = models.BooleanField(default=False, verbose_name=_("delivered"))
    error = models.CharField(max_length=300, blank=True, verbose_name=_("error"))
    created_at = models.DateTimeField(default=timezone.now, verbose_name=_("created at"))
    delivered_at = models.DateTimeField(null=True, blank=True, verbose_name=_("delivered at"))

    class Meta:
        verbose_name = _("webhook delivery")
        verbose_name_plural = _("webhook deliveries")
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["integration", "event", "subject"])]
        constraints = [
            # A live's news goes out once, however many processes see it happen.
            models.UniqueConstraint(
                fields=["integration", "event", "subject"], condition=~models.Q(event="test"),
                name="one_delivery_per_event",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event} → {self.url}"


class Enrolment(models.Model):
    """Someone enrolled at a school that has no server to sign tokens: who
    they are is their e-mail, and the list is kept here: by hand, from a
    spreadsheet, by the API, or by the sales platform's webhooks."""

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="enrolments", verbose_name=_("integration"),
    )
    email = models.EmailField(verbose_name=_("email address"))
    name = models.CharField(max_length=120, blank=True, verbose_name=_("name"))
    #: Their id on the site, when the school has one: the same person then
    #: whether they come with a token of the site or with their e-mail.
    external_id = models.CharField(max_length=200, blank=True, verbose_name=_("id on the site"))
    groups = models.JSONField(default=list, blank=True, verbose_name=_("classes"))
    is_moderator = models.BooleanField(default=False, verbose_name=_("moderator"))
    #: Off when the access ended (a refund, a cancelled plan): they stay on
    #: the list, and get in again if the access comes back.
    is_active = models.BooleanField(default=True, verbose_name=_("active"))
    #: Where the enrolment came from: manual, csv, api, or a platform's name.
    source = models.CharField(max_length=40, blank=True, verbose_name=_("source"))
    identity = models.OneToOneField(
        ExternalIdentity, null=True, blank=True, on_delete=models.SET_NULL, related_name="enrolment",
        verbose_name=_("account"),
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name=_("created at"))
    updated_at = models.DateTimeField(auto_now=True, verbose_name=_("updated at"))

    class Meta:
        verbose_name = _("enrolment")
        verbose_name_plural = _("enrolments")
        ordering = ["email"]
        constraints = [
            models.UniqueConstraint(fields=["integration", "email"], name="one_enrolment_per_email_per_site")
        ]

    @property
    def class_names(self) -> list[str]:
        return class_names(self.groups)

    def __str__(self) -> str:
        return f"{self.email} @ {self.integration}"


class LtiKey(models.Model):
    """The key pair this portal signs with as an LTI tool (its public half is
    what /lti/jwks/ shows). One is made the first time it is needed."""

    kid = models.CharField(max_length=40, unique=True, verbose_name=_("key id"))
    private_pem = models.TextField(verbose_name=_("private key"))
    created_at = models.DateTimeField(default=timezone.now, verbose_name=_("created at"))

    class Meta:
        verbose_name = _("LTI key")
        verbose_name_plural = _("LTI keys")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.kid


class LtiPlatform(models.Model):
    """An LMS (Moodle, Canvas, Blackboard, Brightspace…) that launches this
    portal as an LTI 1.3 tool. Its people arrive already signed in by the
    LMS, into the integration it was registered under: a teacher there is a
    moderator here, and the course is the class."""

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="lti_platforms", verbose_name=_("integration"),
    )
    name = models.CharField(max_length=120, blank=True, verbose_name=_("name"))
    #: The LMS as it names itself in its tokens (iss) and this tool there.
    issuer = models.CharField(max_length=500, verbose_name=_("issuer"))
    client_id = models.CharField(max_length=200, verbose_name=_("client id"))
    #: Deployments of the tool this registration takes; empty: any.
    deployment_ids = models.JSONField(default=list, blank=True, verbose_name=_("deployment ids"))
    auth_login_url = models.CharField(max_length=500, verbose_name=_("authentication request address"))
    auth_token_url = models.CharField(max_length=500, blank=True, verbose_name=_("access token address"))
    jwks_url = models.CharField(max_length=500, verbose_name=_("public keys address"))
    is_active = models.BooleanField(default=True, verbose_name=_("active"))
    created_at = models.DateTimeField(default=timezone.now, verbose_name=_("created at"))
    last_launch_at = models.DateTimeField(null=True, blank=True, verbose_name=_("last launch at"))

    class Meta:
        verbose_name = _("LMS (LTI)")
        verbose_name_plural = _("LMSs (LTI)")
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["issuer", "client_id"], name="one_registration_per_lms_client")
        ]

    def __str__(self) -> str:
        return self.name or self.issuer


class ContentRef(models.Model):
    """What a school's external id stands for: the media item, playlist or
    live it created on the school's behalf (content_api.py). The school is
    the source of truth and sends its desired state again whenever anything
    changes, so each id names one object, whatever is sent twice.

    One foreign key per kind, not a generic one, so that deleting the object
    deletes its link too (CASCADE) and the database can check the pair.
    """

    class Kind(models.TextChoices):
        MEDIA = "media", _("Media")
        PLAYLIST = "playlist", _("Playlist")
        LIVE = "live", _("Live")

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="content_refs", verbose_name=_("integration"),
    )
    kind = models.CharField(max_length=16, choices=Kind.choices, verbose_name=_("kind"))
    external_id = models.CharField(max_length=200, verbose_name=_("id on the school's side"))
    media = models.ForeignKey(
        "media.Media", on_delete=models.CASCADE, null=True, blank=True, related_name="content_refs",
        verbose_name=_("media item"),
    )
    playlist = models.ForeignKey(
        "media.Playlist", on_delete=models.CASCADE, null=True, blank=True, related_name="content_refs",
        verbose_name=_("playlist"),
    )
    live = models.ForeignKey(
        "live.Live", on_delete=models.CASCADE, null=True, blank=True, related_name="content_refs",
        verbose_name=_("live"),
    )
    created_at = models.DateTimeField(default=timezone.now, verbose_name=_("created at"))

    class Meta:
        verbose_name = _("content link")
        verbose_name_plural = _("content links")
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["integration", "kind", "external_id"], name="one_content_ref_per_external_id",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(kind="media", media_id__isnull=False, playlist_id__isnull=True, live_id__isnull=True)
                    | models.Q(kind="playlist", playlist_id__isnull=False, media_id__isnull=True, live_id__isnull=True)
                    | models.Q(kind="live", live_id__isnull=False, media_id__isnull=True, playlist_id__isnull=True)
                ),
                name="content_ref_points_at_its_kind",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.external_id} ({self.integration})"

    @property
    def target(self):
        return {"media": self.media, "playlist": self.playlist, "live": self.live}[self.kind]


class ApiUpload(models.Model):
    """An upload the school's server started (content_api.py): the upload
    session that carries its bytes, and what the media item will be: the
    external id it is filed under, its kind, title and description."""

    session = models.OneToOneField(
        "uploader.UploadSession", on_delete=models.CASCADE, related_name="api_upload",
        verbose_name=_("upload"),
    )
    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="api_uploads", verbose_name=_("integration"),
    )
    external_id = models.CharField(max_length=200, verbose_name=_("id on the school's side"))
    kind = models.CharField(max_length=16, verbose_name=_("type"))
    title = models.CharField(max_length=255, verbose_name=_("title"))
    description = models.TextField(blank=True, verbose_name=_("description"))
    #: Why the school's file was turned away (say, a "document" that is not a
    #: PDF). Its bytes are gone and it cannot be completed: the school starts
    #: a new upload.
    refused_reason = models.CharField(max_length=200, blank=True, verbose_name=_("refused because"))
    created_at = models.DateTimeField(default=timezone.now, verbose_name=_("created at"))

    class Meta:
        verbose_name = _("upload from an integration")
        verbose_name_plural = _("uploads from integrations")
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.external_id} ({self.integration})"


class SchoolReceipt(models.Model):
    """The answer given to one school event (school_events.py). The same event_id
    is answered with it and applied no more. Kept 30 days (purge_receipts)."""

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="school_receipts", verbose_name=_("integration"),
    )
    event_id = models.CharField(max_length=36, verbose_name=_("event"))
    kind = models.CharField(max_length=32, verbose_name=_("type"))
    answer = models.JSONField(default=dict, verbose_name=_("answer"))
    created_at = models.DateTimeField(default=timezone.now, db_index=True, verbose_name=_("created at"))

    class Meta:
        verbose_name = _("school event receipt")
        verbose_name_plural = _("school event receipts")
        constraints = [
            models.UniqueConstraint(fields=["integration", "event_id"], name="one_school_receipt_per_event"),
        ]

    def __str__(self) -> str:
        return f"{self.kind} {self.event_id} ({self.integration})"


class SchoolRevision(models.Model):
    """The last revision applied for one thing of the school: a path, a course
    version, a media item, a training. Kept for good, so an old event is stale."""

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="school_revisions", verbose_name=_("integration"),
    )
    entity = models.CharField(max_length=16, verbose_name=_("kind of thing"))
    school_id = models.CharField(max_length=200, verbose_name=_("id on the school's side"))
    revision = models.BigIntegerField(verbose_name=_("revision"))
    updated_at = models.DateTimeField(default=timezone.now, verbose_name=_("updated at"))

    class Meta:
        verbose_name = _("school revision")
        verbose_name_plural = _("school revisions")
        constraints = [
            models.UniqueConstraint(
                fields=["integration", "entity", "school_id"], name="one_school_revision_per_thing",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.entity} {self.school_id} r{self.revision} ({self.integration})"


class SchoolCourseVersion(models.Model):
    """One version of a school course, as the school last sent it (the answer
    key and any other field the platform does not use are not kept)."""

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="school_course_versions", verbose_name=_("integration"),
    )
    school_id = models.CharField(max_length=200, verbose_name=_("id on the school's side"))
    family_id = models.CharField(max_length=200, verbose_name=_("course"))
    version = models.PositiveIntegerField(verbose_name=_("version"))
    status = models.CharField(max_length=16, verbose_name=_("status"))
    title = models.CharField(max_length=255, verbose_name=_("title"))
    description = models.TextField(blank=True, verbose_name=_("description"))
    lessons = models.JSONField(default=list, verbose_name=_("lessons"))

    class Meta:
        verbose_name = _("school course version")
        verbose_name_plural = _("school course versions")
        constraints = [
            models.UniqueConstraint(fields=["integration", "school_id"], name="one_school_course_version"),
        ]
        indexes = [models.Index(fields=["integration", "family_id"], name="school_course_family_idx")]

    def __str__(self) -> str:
        return f"{self.family_id} v{self.version} ({self.integration})"


class SchoolPath(models.Model):
    """A path of the school, as last sent: its stages and the courses of each."""

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="school_paths", verbose_name=_("integration"),
    )
    school_id = models.CharField(max_length=200, verbose_name=_("id on the school's side"))
    title = models.CharField(max_length=255, verbose_name=_("title"))
    description = models.TextField(blank=True, verbose_name=_("description"))
    #: As the school sent it. Only a published path has its media in its playlist.
    status = models.CharField(max_length=50, blank=True, default="", verbose_name=_("status"))
    stages = models.JSONField(default=list, verbose_name=_("stages"))

    class Meta:
        verbose_name = _("school path")
        verbose_name_plural = _("school paths")
        constraints = [
            models.UniqueConstraint(fields=["integration", "school_id"], name="one_school_path"),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.integration})"


class SchoolRebuild(models.Model):
    """A rebuild of the school's playlists that is still owed: a media item of the
    school arrived, and the playlists that list it must follow. It is written in the
    arrival's own transaction and removed only once a rebuild has succeeded, so a
    task that failed, or a message the queue lost, leaves it for the periodic sweep
    (tasks.sweep_school_rebuilds)."""

    integration = models.ForeignKey(
        Integration, on_delete=models.CASCADE, related_name="school_rebuilds", verbose_name=_("integration"),
    )
    external_id = models.CharField(max_length=200, verbose_name=_("id on the school's side"))
    requested_at = models.DateTimeField(default=timezone.now, db_index=True, verbose_name=_("requested at"))

    class Meta:
        verbose_name = _("school rebuild")
        verbose_name_plural = _("school rebuilds")
        constraints = [
            models.UniqueConstraint(fields=["integration", "external_id"], name="one_school_rebuild_per_media"),
        ]

    def __str__(self) -> str:
        return f"{self.external_id} ({self.integration})"
