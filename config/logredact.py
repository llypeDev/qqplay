"""Keeps the tokens of signed media links out of the logs.

A signed link (``/media/s/<window>.<signature>/...``, apps/media/signing.py)
opens its item's file for as long as the token lasts, so whoever reads a log
could open the item too. The access log of gunicorn and the messages of the
requests (django.request names the path of every 404) are redacted here
before they are written: the token becomes ``[redigido]``, and the rest of
the path stays, so the log still says which file was asked for.
"""
import logging
import re

#: A token as apps/media/signing.py makes it: the window in hex, a dot and
#: the 64 hex digits of the signature.
TOKEN_IN_PATH = re.compile(r"/media/s/[0-9a-f]{1,12}\.[0-9a-f]{64}")
MARK = "/media/s/[redigido]"


def redact(text: str) -> str:
    return TOKEN_IN_PATH.sub(MARK, text)


class TokenRedactionFilter(logging.Filter):
    """For the console handler: the message and the arguments of every record
    are redacted before anything formats them."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(arg) if isinstance(arg, str) else arg for arg in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: redact(value) if isinstance(value, str) else value
                           for key, value in record.args.items()}
        return True
