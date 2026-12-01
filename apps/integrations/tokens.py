"""The token a site signs for the person signed in there.

A JSON Web Token (RFC 7519) signed with HMAC-SHA256 and the integration's
secret, so any JWT library does it in a few lines (examples on the
integration's page in the studio). Header and claims:

    {"alg": "HS256", "typ": "JWT", "kid": "<integration key>"}
    {
      "sub": "123",                         # a stable pseudonym of the person, never their raw id
                                            # (the school's HMAC, docs/contrato-escola.md); required
      "name": "Ana Lima",                   # shown in the chat (required)
      "email": "ana@escola.com.br",         # optional, for the admins' reference
      "picture": "https://.../ana.jpg",     # optional, https only
      "moderator": true,                    # optional: may hide chat messages
      "broadcast": true,                    # optional: the session this token opens may transmit the
                                            # live of this token from the school's page, until exp
                                            # (a live's token, minutes only; the right stays in that
                                            # session: docs/contrato-escola.md, section 6)
      "groups": ["turma-a"],                # optional: the person's classes;
                                            # ["*"] is every class (teachers)
      "ctx": "aula.Ab3dEf-_0123456789xyzQ", # optional: the lesson the person is in, for a
                                            # lesson's video (docs/contrato-escola.md, section 6);
                                            # letters, digits, ".", "_", "-", at most 64
      "player": {"speed": false},           # optional: what the player offers (speed, stats,
                                            # captions, quality, pip, fullscreen, seek); absent: everything
      "iat": 1767225600,
      "exp": 1767226200                     # required, at most a day ahead
    }

Only HS256 is accepted, whatever the header says, so a token cannot choose a
weaker check for itself.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlsplit

from django.utils.translation import gettext as _

from apps.live.models import parse_groups

from .models import Integration

#: Longest a token may still be valid for. Sites should sign them for minutes.
MAX_LIFETIME = 24 * 3600
#: Clocks of two servers are never quite equal.
LEEWAY = 120
MAX_TOKEN_LENGTH = 8192
#: Longest an API token (the site's server talking to QQplay) may be valid for.
API_LIFETIME = 3600
#: Longest a token with the ``broadcast`` claim may be valid for: the right to
#: transmit lasts exactly as long as the token does, and the school signs those
#: for minutes (contract, section 6).
BROADCAST_LIFETIME = 600
#: What a lesson's id (the ``ctx`` claim) may look like: the school's own
#: ``aula.`` plus 22 base64url characters is 27 of them.
CONTEXT_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
#: What the school may switch off in its player (contract, section 6), and
#: everything offered when the claim leaves them out.
PLAYER_OPTIONS = ("speed", "stats", "captions", "quality", "pip", "fullscreen", "seek")
FULL_PLAYER = {key: True for key in PLAYER_OPTIONS}


class TokenError(Exception):
    """Why a token was refused, in words for the site's developer. Carries
    the integration when the token named one, for its diagnostics."""

    def __init__(self, message, integration=None):
        super().__init__(message)
        self.integration = integration


@dataclass
class Person:
    integration: Integration
    external_id: str
    name: str
    email: str
    picture: str
    moderator: bool
    groups: list
    #: Which of the secrets in force signed the token (Integration.version_of).
    secret_version: str = ""
    #: The lesson the person is in ("" for none): the ``ctx`` claim, checked.
    context: str = ""
    #: What the player offers the person: the ``player`` claim (FULL_PLAYER when absent).
    player: dict = field(default_factory=lambda: dict(FULL_PLAYER))
    #: Until when the person may transmit the live of this token: the token's
    #: expiry when it carries ``broadcast: true``, None otherwise.
    broadcast_until: datetime | None = None


def _b64decode(part: str) -> bytes:
    padding = "=" * (-len(part) % 4)
    return base64.urlsafe_b64decode(part + padding)


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def sign(claims: dict, integration: Integration) -> str:
    """A token as a site would make it: for the studio's preview and tests."""
    header = {"alg": "HS256", "typ": "JWT", "kid": integration.key}
    head = _b64encode(json.dumps(header, separators=(",", ":")).encode())
    body = _b64encode(json.dumps(claims, separators=(",", ":")).encode())
    signature = hmac.new(integration.secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{_b64encode(signature)}"


def _text(value, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _check(token: str, now: float, max_lifetime: int) -> tuple[Integration, dict]:
    """The integration that signed a token and its claims, or TokenError."""
    if not token or len(token) > MAX_TOKEN_LENGTH or token.count(".") != 2:
        raise TokenError(_("This is not a token."))
    head_part, body_part, signature_part = token.split(".")
    try:
        header = json.loads(_b64decode(head_part))
        claims = json.loads(_b64decode(body_part))
        signature = _b64decode(signature_part)
    except (ValueError, TypeError) as exc:
        raise TokenError(_("This is not a token.")) from exc
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise TokenError(_("This is not a token."))
    if header.get("alg") != "HS256":
        raise TokenError(_("Tokens must be signed with HS256."))

    key = header.get("kid") or claims.get("iss")
    integration = Integration.objects.filter(key=key, is_active=True).first() if isinstance(key, str) else None
    if integration is None:
        raise TokenError(_("No active integration has this key."))
    signed = f"{head_part}.{body_part}".encode()
    # The current secret, or the one before it while it is still accepted.
    version = ""
    for secret in integration.secrets_in_force():
        if hmac.compare_digest(hmac.new(secret.encode(), signed, hashlib.sha256).digest(), signature):
            version = Integration.version_of(secret)
            break
    if not version:
        raise TokenError(_("The signature does not match: check the integration's secret."), integration)

    expires = claims.get("exp")
    if isinstance(expires, bool) or not isinstance(expires, (int, float)) or not math.isfinite(expires):
        raise TokenError(_("The token needs an expiry (exp)."), integration)
    if expires < now - LEEWAY:
        raise TokenError(_("The token has expired."), integration)
    if expires > now + max_lifetime + LEEWAY:
        if max_lifetime == MAX_LIFETIME:
            raise TokenError(_("The token is valid for too long: at most a day."), integration)
        raise TokenError(_("The token is valid for too long: at most an hour."), integration)
    not_before = claims.get("nbf")
    if isinstance(not_before, (int, float)) and not isinstance(not_before, bool) and not (
        math.isfinite(not_before) and not_before <= now + LEEWAY
    ):
        raise TokenError(_("The token is not valid yet."), integration)
    claims["_secret_version"] = version
    return integration, claims


def verify_api(token: str, now: float | None = None) -> Integration:
    """The integration whose server sent an API request, or TokenError.

    The same kind of token as for people, made by the site's server with
    ``"scope": "api"`` and no person, valid for an hour at most.
    """
    now = time.time() if now is None else now
    integration, claims = _check(token, now, API_LIFETIME)
    if claims.get("scope") != "api":
        raise TokenError(_("An API token needs \"scope\": \"api\"."))
    return integration


def _player_options(claim, integration: Integration) -> dict:
    """The ``player`` claim as the options it sets. Absent or null: everything
    is offered. An object whose keys are the options of the contract (speed,
    stats, captions, quality, pip, fullscreen), true or false; a key left out
    keeps its option. Anything else is refused, unknown keys too: a misspelt one
    must not leave an option on by accident."""
    options = dict(FULL_PLAYER)
    if claim is None:
        return options
    if not isinstance(claim, dict) or any(key not in PLAYER_OPTIONS for key in claim) or any(
        not isinstance(value, bool) for value in claim.values()
    ):
        raise TokenError(
            _("The token's player claim is not valid: its keys are the options of section 6, true or false."),
            integration,
        )
    options.update(claim)
    return options


def verify(token: str, now: float | None = None) -> Person:
    """The person a token names, or TokenError."""
    now = time.time() if now is None else now
    integration, claims = _check(token, now, MAX_LIFETIME)
    if claims.get("scope") == "api":
        raise TokenError(_("This is an API token, not a person's."), integration)

    subject = claims.get("sub")
    if isinstance(subject, int):
        subject = str(subject)
    subject = _text(subject, 200)
    if not subject:
        raise TokenError(_("The token needs the person's id (sub)."), integration)
    name = _text(claims.get("name"), 120)
    if not name:
        raise TokenError(_("The token needs the person's name (name)."), integration)
    picture = _text(claims.get("picture"), 1000)
    if picture and urlsplit(picture).scheme != "https":
        picture = ""
    email = _text(claims.get("email"), 254)
    if "@" not in email:
        email = ""
    context = claims.get("ctx")
    if context is None:
        context = ""
    elif not isinstance(context, str) or not CONTEXT_RE.fullmatch(context):
        raise TokenError(_("The token's context (ctx) is not valid."), integration)
    player = _player_options(claims.get("player"), integration)
    broadcast = claims.get("broadcast", False)
    if not isinstance(broadcast, bool):
        raise TokenError(_("The token's broadcast claim must be true or false."), integration)
    broadcast_until = None
    if broadcast:
        # The right to transmit ends with the token, and the token is short.
        if claims["exp"] > now + BROADCAST_LIFETIME + LEEWAY:
            raise TokenError(
                _("The token's broadcast right is valid for too long: at most ten minutes."), integration
            )
        broadcast_until = datetime.fromtimestamp(claims["exp"], tz=timezone.utc)
    return Person(
        integration=integration,
        external_id=subject,
        name=name,
        email=email,
        picture=picture,
        moderator=claims.get("moderator") is True,
        groups=parse_groups(claims.get("groups")) if isinstance(claims.get("groups"), (list, str)) else [],
        secret_version=claims["_secret_version"],
        context=context,
        player=player,
        broadcast_until=broadcast_until,
    )
