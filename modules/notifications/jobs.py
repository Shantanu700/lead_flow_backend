"The scheduled notifications. The cron Worker calls run() every 15 minutes, 7:30 am to 9:15 pm India time."

from datetime import datetime, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Exists, OuterRef
from django.utils import timezone

from modules.leads.api.v1.views import CLOSED, follow_ups_overdue, follow_ups_today
from modules.leads.models import Discussion, Lead
from modules.notifications import fcm, services
from modules.notifications.choices import NotificationKind as Kind

# (owner id, key, kind, params, target)
Found = tuple[int, str, str, dict, str]
REMIND_AHEAD = timedelta(minutes=20)  # runs are 15 minutes apart, so every follow-up falls in one window


def morning(now: datetime) -> list[Found]:
    "9:00 to 12:00: the team's follow-ups still to do today and overdue, to every user; nothing if both are 0."
    if not 9 <= now.hour < 12:
        return []
    today = follow_ups_today(now).filter(follow_up_done_at=None).count()
    overdue = follow_ups_overdue(now).count()
    if not today and not overdue:
        return []
    params = {"today": str(today), "overdue": str(overdue)}
    users = get_user_model().objects.filter(is_active=True).values_list("pk", flat=True)
    return [(pk, f"{Kind.MORNING}:{now.date()}", Kind.MORNING, params, "/follow-ups") for pk in users]


def reminders(now: datetime) -> list[Found]:
    "Open follow-ups, not done, due in the next 20 minutes: to the lead's creator."
    leads = Lead.objects.filter(
        next_follow_up_at__gte=now,
        next_follow_up_at__lt=now + REMIND_AHEAD,
        follow_up_done_at=None,
        created_by__isnull=False,
    ).exclude(lead_status__in=CLOSED)
    return [
        (
            lead.created_by_id,
            # A new time is a new follow-up, so it gets its own reminder.
            f"{Kind.REMINDER}:{lead.pk}:{int(lead.next_follow_up_at.timestamp())}",
            Kind.REMINDER,
            {"time": timezone.localtime(lead.next_follow_up_at).strftime("%H:%M"), "name": lead.name, "company": lead.company},
            f"/lead/{lead.pk}",
        )
        for lead in leads
    ]


def unanswered(now: datetime) -> list[Found]:
    "Open leads 4 hours to 3 days old with no note yet: to the lead's creator. Older ones are left alone."
    noted = Discussion.objects.filter(lead=OuterRef("pk"))
    leads = (
        Lead.objects.filter(created_at__lte=now - timedelta(hours=4), created_at__gt=now - timedelta(days=3))
        .filter(created_by__isnull=False)
        .exclude(lead_status__in=CLOSED)
        .exclude(Exists(noted))
    )
    return [
        (
            lead.created_by_id,
            f"{Kind.UNANSWERED}:{lead.pk}",
            Kind.UNANSWERED,
            {"name": lead.name, "company": lead.company, "hours": str(int((now - lead.created_at).total_seconds() // 3600))},
            f"/lead/{lead.pk}",
        )
        for lead in leads
    ]


def run(now: datetime | None = None) -> int:
    "Create and push every notification due now; returns how many were created."
    now = timezone.localtime(now)
    created = 0
    for owner_id, key, kind, params, target in [*morning(now), *reminders(now), *unanswered(now)]:
        if row := services.notify(owner_id, key, kind, params, target):
            created += 1
            fcm.send(row)
    return created
