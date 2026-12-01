"""Keeps the secrets that travel in addresses out of the logs.

Several addresses carry a secret that opens something for as long as it lasts,
so whoever reads a log could use it:

- a signed media link (``/media/s/<window>.<signature>/...``, apps/media/signing.py);
- a token in a query string, ``?token=`` or ``&access_token=``: the frames'
  scripts read it from the address to sign the person in, so the page's own
  request carries it; and ``registration_token=``, which an LMS sends when it
  opens the LTI registration address;
- a segment of the path: the live's hook address (``/live/hooks/<secret>/...``,
  the shared secret of the ingest server) and the LTI registration address
  (``/lti/register/<token>/``);
- the ticket of the live's events, ``?t=`` on ``/live/<uid>/events/`` (and only
  there: another ``t`` is a video's time, say, and stays);
- an RTMP address, ``rtmp://host/live/<playback>?key=<stream key>``: the key an
  encoder publishes with, which the ingest server checks.

The access logs of gunicorn and uvicorn, the errors of both, and the messages
of the requests (django.request names the path of every 404) are redacted
before they are written. The secret becomes ``[redigido]``, and the rest of the
line stays, so the log still says which file or address was asked for.
"""
import logging
import re

#: A token as apps/media/signing.py makes it: the window in hex, a dot and
#: the 64 hex digits of the signature.
TOKEN_IN_PATH = re.compile(r"/media/s/[0-9a-f]{1,12}\.[0-9a-f]{64}")
MARK = "/media/s/[redigido]"
#: A token in a query string: the parameter's name is kept, its value goes. A
#: bare query string (QUERY_STRING in the access log) starts at the beginning.
#: Query parameters that are credentials or one-time values: the tokens (and
#: registration_token, access_token), the purchase hook's signature (an HMAC of
#: the body, replayable with it) and the LTI launch hint (lti_message_hint).
TOKEN_IN_QUERY = re.compile(
    r"""((?:^|[?&])(?:(?:access_|registration_)?token|signature|lti_message_hint)=)[^&\s"'#]+"""
)
#: A path segment that is a secret. The route keeps its shape; the value goes:
#: the live's hook (its shared secret), the LTI registration address (its token),
#: the purchase hook's secret (the last segment only: the key before it names the
#: integration), the allauth e-mail confirmation key, and the allauth password
#: reset key (the uidb36 before its dash names the account, the key follows).
SECRET_SEGMENT = re.compile(
    r"""(/live/hooks/|/lti/register/|/accounts/confirm-email/|/accounts/password/reset/key/[0-9A-Za-z]+-)"""
    r"""[^/\s"'?]+"""
)
PURCHASE_HOOK_SECRET = re.compile(r"""(/api/integrations/hooks/[^/\s"'?]+/)[^/\s"'?]+""")
#: The ticket of the live's events, in ?t= of its events address and nowhere else.
EVENTS_TICKET = re.compile(r"""(/events/\?(?:[^\s"'&]+&)*t=)[^&\s"']+""")


#: An RTMP address, whose ``?key=`` is an encoder's stream key (apps/live/relay.py
#: prints none of them; ffmpeg's errors do): the whole address goes, host and key.
RTMP_ADDRESS = re.compile(r"""rtmps?://[^\s"'<>]+""")


def redact(text: str) -> str:
    text = RTMP_ADDRESS.sub("rtmp://[redigido]", text)
    text = TOKEN_IN_PATH.sub(MARK, text)
    text = SECRET_SEGMENT.sub(r"\1[redigido]", text)
    text = PURCHASE_HOOK_SECRET.sub(r"\1[redigido]", text)
    text = EVENTS_TICKET.sub(r"\1[redigido]", text)
    return TOKEN_IN_QUERY.sub(r"\1[redigido]", text)


class TokenRedactionFilter(logging.Filter):
    """The message and the arguments of every record that passes are redacted
    before anything formats them."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(arg) if isinstance(arg, str) else arg for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: redact(value) if isinstance(value, str) else value
                           for key, value in record.args.items()}
        return True


def attach_to_uvicorn() -> None:
    """uvicorn's access and error logs do not propagate to the root logger (its
    own configuration keeps them apart), so they take the redactor themselves.
    Called from config/asgi.py, where uvicorn loads the application."""
    for name in ("uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        if not any(isinstance(item, TokenRedactionFilter) for item in logger.filters):
            logger.addFilter(TokenRedactionFilter())
