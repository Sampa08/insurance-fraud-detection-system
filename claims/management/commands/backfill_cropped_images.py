import os
import threading
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from claims.damage_detection import (
    detect_damages,
    generate_cropped_and_annotated,
)
from claims.models import ClaimImage


class Command(BaseCommand):
    help = (
        'Retroactively populate ClaimImage.cropped_image and '
        'ClaimImage.cropped_annotated_image for ALL images uploaded before '
        'the new side-by-side layout was added.  Safely skips any images '
        'that already have both outputs (no double-processing).  By default '
        'it reuses any previously-cached detected_damages JSON stored on the '
        'ClaimImage so it does NOT re-run the slow YOLO damage model.'
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--max',
            type=int,
            default=0,
            help='Maximum number of ClaimImages to process in this run (0 = all).',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help="Print what we WOULD do without writing any files.",
        )
        parser.add_argument(
            '--force-detect',
            action='store_true',
            help=(
                "Re-run YOLO detect_damages() from scratch even when the "
                "ClaimImage already has a cached detected_damages list. "
                "(Slow — only use if you suspect the old detections are stale.)"
            ),
        )
        parser.add_argument(
            '--claim',
            type=int,
            default=0,
            help='Only process ClaimImages belonging to a specific Claim.pk.',
        )
        parser.add_argument(
            '--threads',
            type=int,
            default=2,
            help='Number of parallel threads used for drawing/saving (default: 2).',
        )

    @staticmethod
    def _process_one(img_pk: int, force_detect: bool, dry_run: bool) -> tuple:
        """Process one ClaimImage.  Returns (status, img_pk, message)."""
        try:
            ci = ClaimImage.objects.get(pk=img_pk)
        except ClaimImage.DoesNotExist:
            return ('skip', img_pk, 'ClaimImage no longer exists')

        if not ci.image:
            return ('skip', img_pk, 'No source file')

        # If both sides already exist, nothing to do.
        if ci.cropped_image and ci.cropped_annotated_image and not force_detect:
            return ('skip', img_pk, 'Crops already generated')

        detections = ci.detected_damages or []
        vehicle_bbox = None
        if force_detect or not detections:
            # Need to actually run YOLO.  This is the slow path.
            try:
                detections, vehicle_bbox = detect_damages(ci.image.path)
            except Exception as e:
                return ('fail', img_pk, f'detect_damages raised: {e}')

        if dry_run:
            return (
                'would_process',
                img_pk,
                f'would use {len(detections)} cached detection(s)',
            )

        # --- Generate crops ----------------------------------------------
        try:
            result = generate_cropped_and_annotated(ci.image.path, detections, vehicle_bbox=vehicle_bbox)
        except Exception as e:
            return ('fail', img_pk, f'generate_cropped_and_annotated raised: {e}')

        cropped_bytes = (result or {}).get('cropped')
        cropped_ann_bytes = (result or {}).get('cropped_annotated')

        orig_name = os.path.basename(ci.image.name)
        stem, _ = os.path.splitext(orig_name)

        written = 0

        try:
            if cropped_bytes and not ci.cropped_image:
                ci.cropped_image.save(
                    f'{stem}_cropped.jpg',
                    ContentFile(cropped_bytes),
                    save=False,
                )
                written += 1
            if cropped_ann_bytes and not ci.cropped_annotated_image:
                ci.cropped_annotated_image.save(
                    f'{stem}_cropped_annotated.jpg',
                    ContentFile(cropped_ann_bytes),
                    save=False,
                )
                written += 1
        except Exception as e:
            return ('fail', img_pk, f'file save raised: {e}')

        if written:
            # Also persist (or refresh) the detections JSON so the annotated
            # crop matches what's stored on the row.  Use queryset.update to
            # avoid firing the post_save signal and looping forever.
            update_kwargs = {}
            if ci.cropped_image:
                update_kwargs['cropped_image'] = ci.cropped_image
            if ci.cropped_annotated_image:
                update_kwargs['cropped_annotated_image'] = ci.cropped_annotated_image
            if detections and (force_detect or not ci.detected_damages):
                update_kwargs['detected_damages'] = detections
            if update_kwargs:
                ClaimImage.objects.filter(pk=ci.pk).update(**update_kwargs)
            return ('ok', img_pk, f'wrote {written} file(s), {len(detections)} detection(s)')
        return ('skip', img_pk, 'Nothing written (outputs already populated)')

    def handle(self, *args, **options):
        max_rows = max(0, int(options.get('max') or 0))
        dry_run = bool(options.get('dry_run'))
        force_detect = bool(options.get('force_detect'))
        only_claim_pk = max(0, int(options.get('claim') or 0))
        n_threads = max(1, min(8, int(options.get('threads') or 1)))

        # Build the queryset of images we should touch.
        qs = ClaimImage.objects.select_related('claim').order_by('uploaded_at')
        if only_claim_pk:
            qs = qs.filter(claim__pk=only_claim_pk)

        # By default we skip rows that already have both crops.  In force-detect
        # mode we include everything.
        if not force_detect:
            from django.db.models import Q
            qs = qs.filter(
                Q(cropped_image__isnull=True)
                | Q(cropped_image='')
                | Q(cropped_annotated_image__isnull=True)
                | Q(cropped_annotated_image='')
            )

        total = qs.count()
        self.stdout.write(
            f'ClaimImages needing processing: {total}'
            f"{' (claim_id=' + str(only_claim_pk) + ')' if only_claim_pk else ''}"
        )
        if dry_run:
            self.stdout.write(self.style.WARNING('DRY RUN — no files will be written'))
        if force_detect:
            self.stdout.write(self.style.WARNING(
                '--force-detect is on: YOLO damage detection will be re-run for every row'
            ))
        if max_rows:
            qs = qs[:max_rows]

        pk_list = list(qs.values_list('pk', flat=True))
        self.stdout.write(
            f"Processing {len(pk_list)} row(s) across {n_threads} thread(s)..."
        )

        results = {'ok': 0, 'skip': 0, 'would_process': 0, 'fail': 0}
        per_row = []

        if n_threads == 1 or dry_run:
            # No threads for dry-run (easier to read output)
            for pk in pk_list:
                status, row_pk, msg = Command._process_one(pk, force_detect, dry_run)
                per_row.append((status, row_pk, msg))
                results[status] = results.get(status, 0) + 1
        else:
            lock = threading.Lock()

            def worker(work_pks):
                for pk in work_pks:
                    status, row_pk, msg = Command._process_one(pk, force_detect, dry_run)
                    with lock:
                        per_row.append((status, row_pk, msg))
                        results[status] = results.get(status, 0) + 1

            # Split pk_list into n_threads chunks
            chunks = [[] for _ in range(n_threads)]
            for idx, pk in enumerate(pk_list):
                chunks[idx % n_threads].append(pk)
            threads = [
                threading.Thread(target=worker, args=(chunk,), daemon=True)
                for chunk in chunks if chunk
            ]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

        # Print 10 example per-result lines
        for status, row_pk, msg in per_row[:10]:
            style_map = {
                'ok': self.style.SUCCESS,
                'skip': self.style.MIGRATE_LABEL,
                'would_process': self.style.WARNING,
                'fail': self.style.ERROR,
            }
            style_fn = style_map.get(status, str)
            self.stdout.write(f"  [{status:>13}] pk={row_pk:<8} {msg}")
        if len(per_row) > 10:
            self.stdout.write(f"  ...and {len(per_row) - 10} more row(s)")

        # Final tally
        tally_msg = (
            f"\nDone.  ok={results.get('ok', 0)}  "
            f"skipped={results.get('skip', 0)}  "
            f"would_process={results.get('would_process', 0)}  "
            f"failed={results.get('fail', 0)}"
        )
        if results.get('fail', 0):
            self.stdout.write(self.style.ERROR(tally_msg))
        else:
            self.stdout.write(self.style.SUCCESS(tally_msg))
