from datetime import timedelta

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db.models import F
from django.test import Client

from modules.leads.management.commands.freshen_dates import LEAD_DATES, NOTE_DATES
from modules.leads.models import Discussion, Lead

pytestmark = pytest.mark.django_db


def nulls():
    return [Lead.unfiltered_objects.filter(**{f"{f}__isnull": True}).count() for f in LEAD_DATES] + [
        Discussion.unfiltered_objects.filter(**{f"{f}__isnull": True}).count() for f in NOTE_DATES
    ]


def screens(client):
    today = client.get("/api/follow-ups/today/").json()
    overdue = client.get("/api/follow-ups/overdue/").json()
    return len(today), sum(bool(x["follow_up_done_at"]) for x in today), {x["name"] for x in overdue}


def test_freshen_brings_stale_seed_data_back_to_today(settings, django_user_model):
    settings.DEBUG = True
    call_command("seed_fixtures")
    client = Client()
    client.force_login(django_user_model.objects.get(email="demo@example.com"))
    fresh, empty = screens(client), nulls()

    age = timedelta(days=10)
    Lead.unfiltered_objects.update(**{f: F(f) - age for f in LEAD_DATES})
    Discussion.unfiltered_objects.update(**{f: F(f) - age for f in NOTE_DATES})
    assert screens(client) != fresh  # stale: today's follow-ups have slid into the past

    call_command("freshen_dates")
    assert screens(client) == fresh
    assert nulls() == empty  # open leads stay open, undone follow-ups stay undone

    call_command("freshen_dates")  # already current: a second run changes nothing
    assert screens(client) == fresh


def test_freshen_needs_yes_outside_debug(settings, django_user_model):
    settings.DEBUG = True
    call_command("seed_fixtures")
    settings.DEBUG = False
    Lead.unfiltered_objects.update(created_at=F("created_at") - timedelta(days=3))
    Discussion.unfiltered_objects.update(created_at=F("created_at") - timedelta(days=3))
    with pytest.raises(CommandError, match="--yes"):
        call_command("freshen_dates")
    call_command("freshen_dates", "--yes")
