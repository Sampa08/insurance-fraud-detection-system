"""
Management command: rescan_licences_colab
─────────────────────────────────────────
Re-runs OCR (via Colab/Gemini first, local fallback) on every driver's
licence image across all claims and updates the cached ocr_cache field on
each Claim so the claim_detail page shows accurate, up-to-date results.

Usage:
    python manage.py rescan_licences_colab
    python manage.py rescan_licences_colab --claim-id 42
    python manage.py rescan_licences_colab --only-colab       # skip if Colab not live
    python manage.py rescan_licences_colab --dry-run          # preview, no DB writes
    python manage.py rescan_licences_colab --force            # re-scan even if already cached
"""

from django.core.management.base import BaseCommand
from claims.models import Claim
from claims.ocr_utils import validate_license_expiry


LICENCE_FIELDS = [
    ('drivers_license_front',             "Driver's Licence Front",              False),
    ('drivers_license_back',              "Driver's Licence Back",               False),
    ('driver_license_image',              "Driver's Licence (alternate)",        False),
    ('third_party_drivers_license_front', "Third Party Driver's Licence Front",  True),
    ('third_party_drivers_license_back',  "Third Party Driver's Licence Back",   True),
]


class Command(BaseCommand):
    help = 'Re-scan all driver licence images using Colab/Gemini OCR and update cached results.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--claim-id', type=int, default=None,
            help='Only rescan a single claim by primary key.',
        )
        parser.add_argument(
            '--only-colab', action='store_true',
            help='Skip scanning if Colab is not configured/reachable.',
        )
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Print what would be updated without saving to the database.',
        )
        parser.add_argument(
            '--force', action='store_true',
            help='Re-scan even claims that already have an ocr_cache entry.',
        )

    def handle(self, *args, **options):
        dry_run   = options['dry_run']
        only_colab = options['only_colab']
        force     = options['force']
        claim_id  = options['claim_id']

        # ── Check Colab availability ──────────────────────────────────────
        from claims.colab_ocr_client import is_configured as colab_configured
        colab_live = colab_configured()

        if only_colab and not colab_live:
            self.stdout.write(self.style.WARNING(
                'Colab is not configured (COLAB_OCR_URL is empty). '
                'Exiting because --only-colab was set.'
            ))
            return

        if colab_live:
            self.stdout.write(self.style.SUCCESS('✓ Colab OCR endpoint is configured — will use Gemini.'))
        else:
            self.stdout.write(self.style.WARNING('⚠  Colab not configured — will use local OCR only.'))

        # ── Build queryset ────────────────────────────────────────────────
        qs = Claim.objects.all().order_by('id')
        if claim_id:
            qs = qs.filter(pk=claim_id)
        if not force:
            # Only scan claims that have no ocr_cache yet.
            # Use --force to re-scan ALL claims including ones already cached.
            qs = qs.filter(ocr_cache__isnull=True)

        total = qs.count()
        if total == 0:
            self.stdout.write(self.style.SUCCESS(
                'No claims need rescanning. '
                '(Use --force to re-scan claims that already have cached results.)'
            ))
            return

        self.stdout.write(f'Scanning {total} claim(s)…\n')

        scanned = updated = skipped = errors = 0

        for claim in qs.iterator():
            scanned += 1
            cache = {}
            claim_changed = False

            for field, label, _is_tp in LICENCE_FIELDS:
                image_field = getattr(claim, field, None)
                if not image_field:
                    continue

                try:
                    with image_field.open('rb') as fh:
                        result = validate_license_expiry(fh)
                except Exception as exc:
                    self.stdout.write(
                        f'  [{claim.claim_number}] {label}: ERROR — {exc}'
                    )
                    errors += 1
                    continue

                if not result:
                    continue

                expiry     = result.get('expiry_date')
                expiry_str = expiry.strftime('%Y-%m-%d') if expiry else None
                status     = result.get('status', 'inconclusive')
                source     = result.get('ocr_source', 'local')

                cache[field] = {
                    'label':       label,
                    'status':      status,
                    'expiry_date': expiry_str,
                    'ocr_source':  source,
                    'message':     result.get('message', ''),
                }
                claim_changed = True

                icon = '✓' if status == 'passed' else ('✗' if status == 'failed' else '?')
                self.stdout.write(
                    f'  [{claim.claim_number}] {label}: '
                    f'{icon} {status.upper()} '
                    f'expiry={expiry_str or "not found"} '
                    f'[{source}]'
                    f'{" (DRY RUN)" if dry_run else ""}'
                )

            if claim_changed:
                if not dry_run:
                    Claim.objects.filter(pk=claim.pk).update(ocr_cache=cache)
                updated += 1
            else:
                skipped += 1

        self.stdout.write('')
        if dry_run:
            self.stdout.write(self.style.WARNING(
                f'DRY RUN complete. Would update {updated} claim(s), '
                f'skip {skipped} (no licence images), errors: {errors}.'
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f'Done. Updated {updated} claim(s), '
                f'skipped {skipped} (no licence images), errors: {errors}.'
            ))
