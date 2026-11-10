"""
Management command to re-run EasyOCR-based expiry date extraction on all
existing claims that have a driver's licence image (front or back).

Usage:
    python manage.py rerun_ocr
    python manage.py rerun_ocr --claim-id 42   # single claim
"""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Re-run licence expiry OCR on existing claims using the updated pipeline."

    def add_arguments(self, parser):
        parser.add_argument(
            '--claim-id', type=int, default=None,
            help='Only re-process a specific claim pk'
        )

    def handle(self, *args, **options):
        from claims.models import Claim
        from claims.ocr_utils import validate_license_expiry

        claim_id = options['claim_id']

        qs = Claim.objects.all().order_by('pk')
        if claim_id:
            qs = qs.filter(pk=claim_id)

        # Only process claims that actually have at least one DL image
        qs = qs.filter(
            drivers_license_front__isnull=False
        ).exclude(drivers_license_front='')

        total = qs.count()
        if total == 0:
            self.stdout.write(self.style.WARNING('No claims with driver\'s licence images found.'))
            return

        self.stdout.write(f'Re-running OCR on {total} claim(s)...\n')

        passed = expired = inconclusive = errors = 0

        for claim in qs.iterator():
            try:
                self.stdout.write(
                    f'  Claim {claim.claim_number or claim.pk} ... ',
                    ending=''
                )
                self.stdout.flush()

                # Try front image first, fall back to back
                image_field = claim.drivers_license_front or claim.drivers_license_back
                if not image_field:
                    self.stdout.write(self.style.WARNING('no image — skip'))
                    continue

                with image_field.open('rb') as f:
                    result = validate_license_expiry(f)

                status = result.get('status', 'inconclusive')
                expiry = result.get('expiry_date')
                msg    = result.get('message', '')

                if status == 'passed':
                    passed += 1
                    self.stdout.write(
                        self.style.SUCCESS(f"PASSED — expiry {expiry}")
                    )
                elif status == 'failed':
                    expired += 1
                    self.stdout.write(
                        self.style.ERROR(f"FAILED — expired {expiry}")
                    )
                else:
                    inconclusive += 1
                    self.stdout.write(
                        self.style.WARNING(f"INCONCLUSIVE — {msg[:80]}")
                    )

            except Exception as e:
                errors += 1
                self.stdout.write(self.style.ERROR(f'ERROR: {e}'))

        self.stdout.write('')
        self.stdout.write(
            self.style.SUCCESS(
                f'Done. {total} claim(s) processed — '
                f'{passed} passed, {expired} expired, '
                f'{inconclusive} inconclusive, {errors} errors.'
            )
        )
