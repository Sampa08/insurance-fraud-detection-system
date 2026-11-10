from django import template
from claims.views import OCR_SOURCE_BADGES, _OCR_SOURCE_BADGE_DEFAULT


register = template.Library()

_DEFAULT = dict(_OCR_SOURCE_BADGE_DEFAULT)


@register.filter(name='ocr_badge')
def ocr_badge_filter(source):
    """Django template filter — maps an ocr_source string to a reviewer-visible
    badge dict. Usage in any claims template (after {% load claims_tags %}):

        {% with badge=item.ocr_source|ocr_badge %}
          <span style="background:{{ badge.bg }};border:1px solid {{ badge.bdr }};
                       color:{{ badge.txt }};">
            <i class="bi {{ badge.icon }}"></i> {{ badge.label }}
          </span>
        {% endwith %}

    Unknown / None / empty sources fall back to a neutral 'OCR' default so
    templates never crash.
    """
    if not source:
        return dict(_DEFAULT)
    if source in OCR_SOURCE_BADGES:
        return dict(OCR_SOURCE_BADGES[source])
    return dict(_DEFAULT)
