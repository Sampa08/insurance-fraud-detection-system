"""
Management command to backfill the `province` field on all existing Claim
records that currently have it blank.

Usage:
    python manage.py backfill_claim_provinces
    python manage.py backfill_claim_provinces --dry-run   # preview without saving
"""
from django.core.management.base import BaseCommand
from claims.models import Claim


def _extract_province(location_str):
    known_provinces = [
        'central province', 'copperbelt province', 'eastern province',
        'luapula province', 'lusaka province', 'muchinga province',
        'northern province', 'north-western province', 'southern province',
        'western province',
    ]
    text = (location_str or '').lower().strip()
    for province in known_provinces:
        if province in text:
            return province.title()
    return None


class Command(BaseCommand):
    help = 'Backfill the province field on all claims that have it blank.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Print what would be updated without actually saving anything.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        empty_claims = Claim.objects.filter(province='')
        total = empty_claims.count()

        if total == 0:
            self.stdout.write(self.style.SUCCESS('All claims already have a province set. Nothing to do.'))
            return

        self.stdout.write(f'Found {total} claim(s) with no province. Processing...')

        updated = 0
        skipped = 0

        for claim in empty_claims:
            province = _extract_province(claim.incident_location or '')

            if not province:
                self.stdout.write(
                    f'  SKIP  {claim.claim_number} — could not extract province from: '
                    f'{claim.incident_location!r}'
                )
                skipped += 1
                continue

            self.stdout.write(
                f'  {"DRY " if dry_run else ""}UPDATE  {claim.claim_number} -> {province!r}'
            )

            if not dry_run:
                Claim.objects.filter(pk=claim.pk).update(province=province)

            updated += 1

        if dry_run:
            self.stdout.write(self.style.WARNING(
                f'\nDry run complete. Would update {updated} claim(s), skip {skipped}.'
            ))
        else:
            self.stdout.write(self.style.SUCCESS(
                f'\nDone. Updated {updated} claim(s), skipped {skipped} (no province in location string).'
            ))
