"""
Custom Django email backend using Brevo's (Sendinblue) HTTP API.

Bypasses SMTP entirely — sends over HTTPS (port 443) which Railway
never blocks. Drop-in replacement for the Resend backend.

Brevo free plan: 300 emails/day, NO domain verification required —
emails can be sent to any recipient immediately.

Configuration (set in Railway env vars):
    EMAIL_BACKEND = fraud_detection_system.brevo_backend.BrevoEmailBackend
    BREVO_API_KEY = xkeysib-xxxx...
    DEFAULT_FROM_EMAIL = FraudGuard Claims <mwapesampa08@gmail.com>
"""

import logging
from django.core.mail.backends.base import BaseEmailBackend
from django.conf import settings

logger = logging.getLogger(__name__)

BREVO_API_URL = 'https://api.brevo.com/v3/smtp/email'


class BrevoEmailBackend(BaseEmailBackend):

    def __init__(self, fail_silently=False, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = getattr(settings, 'BREVO_API_KEY', '')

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
                from_email = msg.from_email or settings.DEFAULT_FROM_EMAIL

                # Parse "Name <email>" format
                import re
                match = re.match(r'^(.*?)\s*<(.+?)>\s*$', from_email)
                if match:
                    sender = {'name': match.group(1).strip(), 'email': match.group(2).strip()}
                else:
                    sender = {'email': from_email.strip()}

                # Build recipient list
                to_list = []
                for addr in msg.to:
                    m = re.match(r'^(.*?)\s*<(.+?)>\s*$', addr)
                    if m:
                        to_list.append({'name': m.group(1).strip(), 'email': m.group(2).strip()})
                    else:
                        to_list.append({'email': addr.strip()})

                payload = {
                    'sender':  sender,
                    'to':      to_list,
                    'subject': msg.subject,
                    'textContent': msg.body,
                }

                # HTML body
                for content, mimetype in getattr(msg, 'alternatives', []):
                    if mimetype == 'text/html':
                        payload['htmlContent'] = content
                        break

                # CC / BCC
                if msg.cc:
                    payload['cc'] = [{'email': a} for a in msg.cc]
                if msg.bcc:
                    payload['bcc'] = [{'email': a} for a in msg.bcc]
                if msg.reply_to:
                    payload['replyTo'] = {'email': list(msg.reply_to)[0]}

                resp = _requests.post(
                    BREVO_API_URL,
                    json=payload,
                    headers={
                        'api-key': self.api_key,
                        'Content-Type': 'application/json',
                    },
                    timeout=15,
                )

                if resp.status_code in (200, 201):
                    sent += 1
                    logger.info('[brevo] Sent to %s — id: %s',
                                msg.to, resp.json().get('messageId'))
                else:
                    logger.warning('[brevo] Failed to send to %s — HTTP %s: %s',
                                   msg.to, resp.status_code, resp.text)
                    if not self.fail_silently:
                        raise Exception(
                            f'Brevo API returned HTTP {resp.status_code}: {resp.text}'
                        )

            except Exception as exc:
                logger.exception('[brevo] Exception sending to %s: %s', msg.to, exc)
                if not self.fail_silently:
                    raise

        return sent
