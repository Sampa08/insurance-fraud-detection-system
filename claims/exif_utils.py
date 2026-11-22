from datetime import datetime
from fractions import Fraction

from PIL import Image, ExifTags
from .ela_utils import detect_tampering
from .models import ClaimImage


def _parse_exif_datetime(value):
    if not value:
        return None
    if isinstance(value, bytes):
        value = value.decode(errors='ignore')
    try:
        from django.utils import timezone as _tz
        naive = datetime.strptime(str(value), '%Y:%m:%d %H:%M:%S')
        return _tz.make_aware(naive)
    except (ValueError, TypeError):
        return None


def _to_float(value):
    if value is None:
        return None
    if isinstance(value, Fraction):
        return float(value)
    if hasattr(value, 'numerator') and hasattr(value, 'denominator'):
        if value.denominator == 0:
            return None
        return float(value.numerator) / float(value.denominator)
    return float(value)


def _convert_to_degrees(values):
    if not values or len(values) < 3:
        return None
    degrees = _to_float(values[0])
    minutes = _to_float(values[1])
    seconds = _to_float(values[2])
    if degrees is None or minutes is None or seconds is None:
        return None
    return degrees + (minutes / 60.0) + (seconds / 3600.0)


def _extract_gps_coords(exif):
    try:
        gps_info = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except (KeyError, AttributeError, TypeError):
        return None, None

    if not gps_info:
        return None, None

    latitude = _convert_to_degrees(gps_info.get(2))
    latitude_ref = gps_info.get(1)
    longitude = _convert_to_degrees(gps_info.get(4))
    longitude_ref = gps_info.get(3)

    if latitude is None or longitude is None:
        return None, None

    if isinstance(latitude_ref, bytes):
        latitude_ref = latitude_ref.decode(errors='ignore')
    if isinstance(longitude_ref, bytes):
        longitude_ref = longitude_ref.decode(errors='ignore')

    if latitude_ref == 'S':
        latitude = -latitude
    if longitude_ref == 'W':
        longitude = -longitude

    return latitude, longitude


def _open_image_file(image_field):
    """
    Return a file-like object for an image field regardless of storage backend.
    Works with both local filesystem and S3/R2 storage.
    """
    try:
        # Local filesystem — fast path
        return open(image_field.path, 'rb')
    except (NotImplementedError, AttributeError, ValueError):
        # S3/R2 storage — download to a temp buffer
        import io
        image_field.open('rb')
        data = image_field.read()
        image_field.close()
        return io.BytesIO(data)


def extract_image_metadata(image_path_or_field):
    metadata = {
        'exif_date_taken': None,
        'exif_date_digitized': None,
        'exif_gps_latitude': None,
        'exif_gps_longitude': None,
        'exif_device_make': '',
        'exif_device_model': '',
    }

    try:
        # Accept either a path string or a Django FieldFile
        if hasattr(image_path_or_field, 'open'):
            fobj = _open_image_file(image_path_or_field)
        else:
            fobj = open(image_path_or_field, 'rb')

        with Image.open(fobj) as image:
            exif = image.getexif()
    except (OSError, FileNotFoundError, Image.UnidentifiedImageError, Exception):
        return metadata

    if not exif:
        return metadata

    metadata['exif_date_taken'] = _parse_exif_datetime(
        exif.get(ExifTags.Base.DateTimeOriginal) or exif.get(ExifTags.Base.DateTime)
    )
    metadata['exif_date_digitized'] = _parse_exif_datetime(
        exif.get(ExifTags.Base.DateTimeDigitized)
    )

    make = exif.get(ExifTags.Base.Make)
    model = exif.get(ExifTags.Base.Model)
    metadata['exif_device_make'] = str(make).strip() if make else ''
    metadata['exif_device_model'] = str(model).strip() if model else ''

    latitude, longitude = _extract_gps_coords(exif)
    metadata['exif_gps_latitude'] = latitude
    metadata['exif_gps_longitude'] = longitude

    return metadata


def apply_tampering_detection_to_claim_image(claim_image):
    if not claim_image.image:
        return claim_image

    tampering_results = detect_tampering(claim_image.image.path)
    update_data = {
        'ela_mean': tampering_results['ela_mean'],
        'ela_std': tampering_results['ela_std'],
        'ela_threshold': tampering_results['ela_threshold'],
        'suspicious_pixel_percent': tampering_results['suspicious_pixel_percent'],
        'is_tampered': tampering_results['is_tampered'],
    }
    ClaimImage.objects.filter(pk=claim_image.pk).update(**update_data)
    for field, value in update_data.items():
        setattr(claim_image, field, value)
    return claim_image


def apply_damage_detection_to_claim_image(claim_image):
    if not claim_image.image:
        return claim_image

    damages, _ = detect_damages(claim_image.image.path)
    ClaimImage.objects.filter(pk=claim_image.pk).update(detected_damages=damages)
    claim_image.detected_damages = damages
    return claim_image


def apply_metadata_to_claim_image(claim_image):
    if not claim_image.image:
        return claim_image

    # Pass the field object — works with both local and S3/R2 storage
    metadata = extract_image_metadata(claim_image.image)
    ClaimImage.objects.filter(pk=claim_image.pk).update(**metadata)
    for field, value in metadata.items():
        setattr(claim_image, field, value)

    # ELA tampering detection disabled — call apply_tampering_detection_to_claim_image
    # to re-enable when needed.

    return claim_image
