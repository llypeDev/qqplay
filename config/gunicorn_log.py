"""gunicorn's logger, with the tokens of signed media links taken out of the
access log (config/logredact.py). The Dockerfile starts gunicorn with it:
``--logger-class config.gunicorn_log.Logger``.

gunicorn builds the access line from its atoms (the request line, the path,
the referer...): ``atoms`` is where they are made, so redacting them there
covers every line the access log writes.
"""
from gunicorn.glogging import Logger as GunicornLogger

from config.logredact import redact


class Logger(GunicornLogger):
    def atoms(self, resp, req, environ, request_time):
        atoms = super().atoms(resp, req, environ, request_time)
        return {key: redact(value) if isinstance(value, str) else value for key, value in atoms.items()}
