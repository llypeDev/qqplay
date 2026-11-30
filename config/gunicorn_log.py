"""gunicorn's logger, with the tokens of signed media links taken out of its
logs (config/logredact.py). The Dockerfile starts gunicorn with it:
``--logger-class config.gunicorn_log.Logger``.

gunicorn builds the access line from its atoms (the request line, the path,
the referer...): ``atoms`` is where they are made, so redacting them there
covers every access line. The error log gets the request's URI too (the
worker's "Error handling request %s", gunicorn/workers/base.py), so every
level of it is redacted: the message and the string arguments.
"""
from gunicorn.glogging import Logger as GunicornLogger

from config.logredact import redact


def _redacted(args):
    return tuple(redact(arg) if isinstance(arg, str) else arg for arg in args)


class Logger(GunicornLogger):
    def atoms(self, resp, req, environ, request_time):
        atoms = super().atoms(resp, req, environ, request_time)
        return {key: redact(value) if isinstance(value, str) else value for key, value in atoms.items()}

    def critical(self, msg, *args, **kwargs):
        super().critical(redact(msg) if isinstance(msg, str) else msg, *_redacted(args), **kwargs)

    def error(self, msg, *args, **kwargs):
        super().error(redact(msg) if isinstance(msg, str) else msg, *_redacted(args), **kwargs)

    def warning(self, msg, *args, **kwargs):
        super().warning(redact(msg) if isinstance(msg, str) else msg, *_redacted(args), **kwargs)

    def info(self, msg, *args, **kwargs):
        super().info(redact(msg) if isinstance(msg, str) else msg, *_redacted(args), **kwargs)

    def debug(self, msg, *args, **kwargs):
        super().debug(redact(msg) if isinstance(msg, str) else msg, *_redacted(args), **kwargs)

    def exception(self, msg, *args, **kwargs):
        super().exception(redact(msg) if isinstance(msg, str) else msg, *_redacted(args), **kwargs)

    def log(self, lvl, msg, *args, **kwargs):
        super().log(lvl, redact(msg) if isinstance(msg, str) else msg, *_redacted(args), **kwargs)
