"""
Management command to email garages whose approved physical inspection has
passed its 2-week deadline without the quotation being submitted.

For every QuotationRequest with status 'inspection_approved' whose
inspection_deadline is in the past and which has not yet been notified, an
email is sent asking the garage to return the vehicle with immediate effect.

Usage:
    python manage.py check_inspection_overdue
    python manage.py check_inspection_overdue --dry-run
"""
from django.core.management.base import BaseCommand
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.utils.html import strip_tags
from django.utils import timezone

from claims.models import QuotationRequest


class Command(BaseCommand):
    help = 'Email garages whose approved physical inspection is overdue (returns the vehicle).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Print what would be emailed without actually sending anything.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']

        overdue = QuotationRequest.objects.filter(
            status='inspection_approved',
            inspection_deadline__lt=timezone.now(),
            overdue_notified_at__isnull=True,
        )

        total = overdue.count()
        if total == 0:
            self.stdout.write(self.style.SUCCESS('No overdue inspections to notify.'))
            return

        self.stdout.write(f'Found {total} overdue inspection(s). Processing...')

        sent = 0
        skipped = 0

        for qr in overdue:
            garage_email = qr.garage_email
            is_placeholder = '@pending.local' in garage_email or '@noemail' in garage_email

            if is_placeholder or not garage_email:
                self.stdout.write(
                    f'  SKIP  {qr.claim.claim_number} — no valid email for {qr.display_garage_name}.'
                )
                skipped += 1
                continue

            if dry_run:
                self.stdout.write(
                    f'  DRY   {qr.claim.claim_number} -> {garage_email} '
                    f'(deadline {qr.inspection_deadline:%Y-%m-%d %H:%M})'
                )
                sent += 1
                continue

            context = {
                'qr': qr,
                'claim': qr.claim,
                'garage_name': qr.display_garage_name,
                'deadline': qr.inspection_deadline.strftime('%B %d, %Y'),
            }
            html_message  = render_to_string('claims/quotation_inspection_overdue_email.html', context)
            plain_message = strip_tags(html_message)

            try:
                send_mail(
                    subject=f'Inspection Overdue — Return Vehicle (Claim {qr.claim.claim_number})',
                    message=plain_message,
                    html_message=html_message,
                    from_email=None,
                    recipient_list=[garage_email],
                    fail_silently=False,
                )
                qr.overdue_notified_at = timezone.now()
                qr.save(update_fields=['overdue_notified_at'])
                self.stdout.write(
                    self.style.SUCCESS(f'  SENT  {qr.claim.claim_number} -> {garage_email}')
                )
                sent += 1
            except Exception as exc:
                self.stdout.write(
                    self.style.WARNING(f'  FAIL  {qr.claim.claim_number} -> {garage_email}: {exc}')
                )
                skipped += 1

        if dry_run:
            self.stdout.write(self.style.WARNING(
                f'\nDry run complete. Would email {sent} garage(s), skip {skipped}.'
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f'\nDone. Emailed {sent} garage(s), skipped {skipped}.'
            ))
