from django.apps import AppConfig
from django.core.validators import RegexValidator
from django.utils.translation import gettext_lazy as _
from django.db.backends.signals import connection_created
from django.dispatch import receiver


class SpaceAllowingUsernameValidator(RegexValidator):
    """Username validator that permits letters, numbers, spaces, and @/./+/-/_ characters."""
    regex = r'^[\w .@+-]+\Z'
    message = _(
        "Enter a valid username. This value may contain only letters, "
        "numbers, spaces, and @/./+/-/_ characters."
    )
    flags = 0


@receiver(connection_created)
def _set_sqlite_pragmas(sender, connection, **kwargs):
    """Configure SQLite for safer, faster, and sandbox-compatible operation."""
    if connection.vendor == 'sqlite':
        try:
            with connection.cursor() as cursor:
                cursor.execute('PRAGMA temp_store=MEMORY;')
                cursor.execute('PRAGMA journal_mode=WAL;')
                cursor.execute('PRAGMA synchronous=NORMAL;')
                cursor.execute('PRAGMA mmap_size=268435456;')
                cursor.execute('PRAGMA foreign_keys=ON;')
        except Exception:
            pass


class ClaimsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'claims'

    def ready(self):
        # Register the HEIF/HEIC opener with Pillow so that .heic and .heif
        # uploads (common from iPhones) can be opened by PIL across all
        # image-processing modules (OCR, EXIF, ELA, damage detection).
        try:
            from pillow_heif import register_heif_opener
            register_heif_opener()
        except Exception:
            pass

        import claims.signals  # noqa: F401

        # Globally patch User.username field validators so spaces (e.g. "Mwape Sampa") are allowed
        try:
            from django.contrib.auth.models import User
            from django.contrib.auth.validators import UnicodeUsernameValidator, ASCIIUsernameValidator
            username_field = User._meta.get_field('username')
            username_field.validators = [
                v for v in username_field.validators
                if not isinstance(v, (UnicodeUsernameValidator, ASCIIUsernameValidator))
            ] + [SpaceAllowingUsernameValidator()]
            username_field.help_text = _(
                "Required. 150 characters or fewer. Letters, digits, spaces and @/./+/-/_ only."
            )
        except Exception:
            pass

        # Pre-warm ONNX damage model, vehicle detector, and Tesseract in a
        # background thread so the first claim load doesn't block.
        import threading
        def _warm_up():
            try:
                from .damage_detection import get_damage_model, _get_vehicle_model
                get_damage_model()
                _get_vehicle_model()
            except Exception:
                pass
            try:
                import pytesseract
                pytesseract.get_tesseract_version()
            except Exception:
                pass
        threading.Thread(target=_warm_up, daemon=True).start()

