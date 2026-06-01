import time

from django.core.management.base import BaseCommand

from earnings.services.monitor import enable_sqlite_wal, process_due_watches


class Command(BaseCommand):
    help = "Run the local earnings release monitor loop."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process due watches once and exit.")
        parser.add_argument("--sleep", type=float, default=1.0, help="Seconds between scheduler ticks.")
        parser.add_argument("--workers", type=int, default=8, help="Maximum concurrent watch workers.")

    def handle(self, *args, **options):
        enable_sqlite_wal()
        self.stdout.write(self.style.SUCCESS("Earnings monitor runner started."))
        self.stdout.flush()

        while True:
            processed = process_due_watches(max_workers=options["workers"])
            if processed:
                self.stdout.write(f"Processed {processed} active watch(es).")
                self.stdout.flush()
            if options["once"]:
                break
            time.sleep(options["sleep"])
