#!/usr/bin/env python
"""Django's command-line utility for administrative tasks."""
import os
import sys
from pathlib import Path


def _load_env():
    """Load .env into os.environ *before* Django imports anything.

    This project uses two mechanisms for reading env vars:
      • settings.py uses python-decouple (decouple.config), which parses .env
        internally but deliberately does NOT populate os.environ.
      • Utility modules such as claims/colab_ocr_client.py read directly from
        os.environ (so they can easily be reconfigured at runtime without a
        server restart).

    Explicitly calling load_dotenv() bridges the two — .env keys become
    visible through both decouple.config AND os.environ.get.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    root = Path(__file__).resolve().parent
    env_path = root / ".env"
    if env_path.is_file():
        load_dotenv(dotenv_path=env_path, override=False)


_load_env()


def main():
    """Run administrative tasks."""
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fraud_detection_system.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed and "
            "available on your PYTHONPATH environment variable? Did you "
            "forget to activate a virtual environment?"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == '__main__':
    main()
