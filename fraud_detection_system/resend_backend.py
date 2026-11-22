"""
Custom Django email backend using Resend's HTTP API.

Bypasses SMTP entirely — sends over HTTPS (port 443) which Railway
never blocks. Drop-in replacement: works with Django's send_mail(),
EmailMessage, and render_to_string patterns unchanged.

Configuration (set in Railway env vars):
    EMAIL_BACKEND = fraud_detection_system.resend_backend.ResendEmailBackend
    RESEND_API_KEY = re_xxxx...
    DEFAULT_FROM_EMAIL = FraudGuard Claims <onboarding@resend.dev>
"""

import logging
from django.core.mail.backends.base import BaseEmailBackend
from django.conf import settings

logger = logging.getLogger(__name__)

RESEND_API_URL = 'https://api.resend.com/emails'


class ResendEmailBackend(BaseEmailBackend):

    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = getattr(settings, 'RESEND_API_KEY', '')

    def send_messages(self, email_messages):
        if not email_messages:
            return 0

        try:
            import requests as _requests
        except ImportError:
            if not self.fail_silently:
                raise
            return 0

        sent = 0
        for msg in email_messages:
            try:
                # Build payload
                payload = {
                    'from': msg.from_email or settings.DEFAULT_FROM_EMAIL,
                    'to': list(msg.to),
                    'subject': msg.subject,
                    'text': msg.body,
                }

                # Add HTML body if present
                for content, mimetype in getattr(msg, 'alternatives', []):
                    if mimetype == 'text/html':
                        payload['html'] = content
                        break

                # CC / BCC
                if msg.cc:
                    payload['cc'] = list(msg.cc)
                if msg.bcc:
                    payload['bcc'] = list(msg.bcc)
                if msg.reply_to:
                    payload['reply_to'] = list(msg.reply_to)

                resp = _requests.post(
                    RESEND_API_URL,
                    json=payload,
                    headers={
                        'Authorization': f'Bearer {self.api_key}',
                        'Content-Type': 'application/json',
                    },
                    timeout=15,
                )

                if resp.status_code in (200, 201):
                    sent += 1
                    logger.info('[resend] Sent to %s — id: %s',
                                msg.to, resp.json().get('id'))
                else:
                    logger.warning('[resend] Failed to send to %s — HTTP %s: %s',
                                   msg.to, resp.status_code, resp.text)
                    if not self.fail_silently:
                        raise Exception(
                            f'Resend API returned HTTP {resp.status_code}: {resp.text}'
                        )

            except Exception as exc:
                logger.exception('[resend] Exception sending to %s: %s', msg.to, exc)
                if not self.fail_silently:
                    raise

        return sent
