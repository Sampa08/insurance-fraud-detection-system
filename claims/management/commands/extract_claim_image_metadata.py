from django.core.management.base import BaseCommand

from claims.exif_utils import apply_metadata_to_claim_image
from claims.models import ClaimImage


class Command(BaseCommand):
    help = 'Extract EXIF metadata and run image integrity analysis on all accident evidence images.'

    def handle(self, *args, **options):
        images = ClaimImage.objects.all()
        total = images.count()
        processed = 0

        for image in images:
            apply_metadata_to_claim_image(image)
            processed += 1

        self.stdout.write(self.style.SUCCESS(
            f'Processed metadata and image integrity analysis for {processed} of {total} accident image(s).'
        ))
