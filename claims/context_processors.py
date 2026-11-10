from .models import Claim, Notification
from .views import OCR_SOURCE_BADGES, _OCR_SOURCE_BADGE_DEFAULT


_OCR_SOURCE_BADGE_DEFAULT_COPY = dict(_OCR_SOURCE_BADGE_DEFAULT)


def _ocr_badge_for(source):
    """Return the reviewer-visible source badge for any ocr_source value.

    Safe wrapper around OCR_SOURCE_BADGES that falls back to a neutral
    'OCR' default when the source string is None, empty, or unknown.
    Used in templates (Driver's Licence section cards) so reviewers can
    tell exactly which backend produced a licence-expiry detection.
    """
    if not source:
        return dict(_OCR_SOURCE_BADGE_DEFAULT_COPY)
    return OCR_SOURCE_BADGES.get(source, dict(_OCR_SOURCE_BADGE_DEFAULT_COPY))


def claim_stats(request):
    """Provide claim statistics and notifications for internal portal templates."""
    if not request.user.is_authenticated:
        return {}

    total    = Claim.objects.count()
    pending  = Claim.objects.exclude(status__in=['approved', 'rejected']).count()
    approved = Claim.objects.filter(status='approved').count()
    rejected = Claim.objects.filter(status='rejected').count()

    # Show notifications to ALL authenticated internal users (staff and non-staff)
    unread_notifications = Notification.objects.filter(is_read=False).count()
    notifications        = Notification.objects.all()[:15]

    return {
        'claim_stats': {
            'total':    total,
            'pending':  pending,
            'approved': approved,
            'rejected': rejected,
        },
        'unread_notifications': unread_notifications,
        'admin_notifications':  notifications,
        'ocr_badge_for':        _ocr_badge_for,
    }
