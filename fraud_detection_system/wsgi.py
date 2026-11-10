"""
WSGI config for fraud_detection_system project.

It exposes the WSGI callable as a module-level variable named ``application``.

For more information on this file, see
https://docs.djangoproject.com/en/6.0/howto/deployment/wsgi/
"""

import os
from pathlib import Path


def _load_env():
    """Load .env so os.environ keys match what decouple.config sees in settings.

    See manage.py for the full rationale. Duplicated (rather than shared) so
    each entry point is fully self-contained and can be run in isolation by
    any WSGI server (gunicorn, uwsgi, waitress, mod_wsgi, ...) without PYTHONPATH
    hacks to import a sibling helper.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    root = Path(__file__).resolve().parent.parent
    env_path = root / ".env"
    if env_path.is_file():
        load_dotenv(dotenv_path=env_path, override=False)


_load_env()

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')

from django.core.wsgi import get_wsgi_application  # noqa: E402  (env must load first)

application = get_wsgi_application()
