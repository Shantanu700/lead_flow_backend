from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import F, Max
from django.utils import timezone

from modules.leads.models import Discussion, Lead

# Dates moved forward. Adding to a NULL keeps it NULL, so open leads stay open and undone follow-ups stay undone.
LEAD_DATES = ("created_at", "updated_at", "closed_at", "follow_up_done_at", "next_follow_up_at")
NOTE_DATES = ("created_at", "updated_at", "follow_up_at")
# Of those, the ones that record something that already happened, so they can't end up in the future.
LEAD_PAST = ("created_at", "updated_at", "closed_at", "follow_up_done_at")
NOTE_PAST = ("created_at", "updated_at")


class Command(BaseCommand):
    help = (
        "Move every lead and note date forward so the newest note lands today, and the dashboard, follow-ups "
        "and reports look current again. Only dates change."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--days", type=int, help="Shift by this many days instead of working it out (negative undoes a shift)."
        )
        parser.add_argument("--dry-run", action="store_true", help="Report the shift without changing anything.")
        parser.add_argument("--yes", action="store_true", help="Required when DJANGO_DEBUG is off (production).")

    def handle(self, *args, days=None, dry_run=False, yes=False, **options):
        db = connection.settings_dict
        self.stdout.write(f"Database: {db['NAME']} on {db['HOST'] or 'localhost'}")
        newest = Discussion.unfiltered_objects.aggregate(m=Max("created_at"))["m"] or Lead.unfiltered_objects.aggregate(
            m=Max("created_at")
        )["m"]
        if newest is None:
            raise CommandError("There are no leads to freshen.")
        now = timezone.now()
        if days is None:
            # Whole days, rounded, so times of day are kept and a run just after midnight doesn't add a day.
            days = round((now - newest) / timedelta(days=1))
        self.stdout.write(f"Newest note: {timezone.localtime(newest):%d %B %Y, %H:%M}. Shift: {days} days.")
        if days == 0:
            self.stdout.write("Already current; nothing to do.")
            return
        if dry_run:
            self.stdout.write("Dry run; nothing changed.")
            return
        if not settings.DEBUG and not yes:
            raise CommandError("DJANGO_DEBUG is off, so this may be production. Re-run with --yes to change it.")

        delta = timedelta(days=days)
        just_now = now - timedelta(minutes=1)
        with transaction.atomic():
            leads = Lead.unfiltered_objects.update(**{f: F(f) + delta for f in LEAD_DATES})
            notes = Discussion.unfiltered_objects.update(**{f: F(f) + delta for f in NOTE_DATES})
            pulled = sum(
                model.unfiltered_objects.filter(**{f"{f}__gt": now}).update(**{f: just_now})
                for model, fields in ((Lead, LEAD_PAST), (Discussion, NOTE_PAST))
                for f in fields
            )
        self.stdout.write(self.style.SUCCESS(f"Moved {leads} leads and {notes} notes forward {days} days."))
        if pulled:
            self.stdout.write(f"Pulled {pulled} dates that would have been in the future back to just now.")
