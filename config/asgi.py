import os

from django.core.asgi import get_asgi_application

from config.logredact import attach_to_uvicorn

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.prod")

application = get_asgi_application()
# uvicorn's access log names the events' ticket in the address (config/logredact.py).
attach_to_uvicorn()
