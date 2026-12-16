from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model
from django.test import Client

from modules.leads.models import Discussion, Lead, LeadStatus
from modules.notifications import fcm, jobs
from modules.notifications.models import Device, Notification

pytestmark = pytest.mark.django_db
IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 16, 9, 30, tzinfo=IST)  # a Wednesday morning, inside the 9:00 summary window


def user(email, name):
    return get_user_model().objects.create_user(email, "Lead-Flow-test-2026", name=name)


@pytest.fixture
def asha():
    return user("asha@example.com", "Asha Rao")


@pytest.fixture
def ravi():
    return user("ravi@example.com", "Ravi Shah")


def signed_in(u):
    c = Client()
    c.force_login(u)
    return c


def lead(owner, **fields):
    created = fields.pop("created_at", None)
    fields = {"name": "Ananya Iyer", "company": "Acme"} | fields
    row = Lead.objects.create(created_by=owner, **fields)
    if created:
        Lead.objects.filter(pk=row.pk).update(created_at=created)
        row.refresh_from_db()
    return row


def kinds(u):
    return sorted(u.notifications.values_list("kind", flat=True))


# --- scheduled jobs


def test_morning_counts_the_team_and_goes_to_everyone_once(asha, ravi):
    lead(asha, next_follow_up_at=NOW + timedelta(hours=3))
    lead(ravi, next_follow_up_at=NOW - timedelta(days=2))
    lead(ravi, next_follow_up_at=NOW - timedelta(days=2), lead_status=LeadStatus.WON)  # closed: not overdue
    lead(asha, next_follow_up_at=NOW + timedelta(hours=1), follow_up_done_at=NOW)  # done: not to do

    assert jobs.run(NOW) == 2
    for u in (asha, ravi):
        row = u.notifications.get()
        assert (row.title, row.body, row.target) == ("Today's follow-ups", "1 today, 1 overdue", "/follow-ups")
    assert jobs.run(NOW + timedelta(minutes=15)) == 0  # the key stops a second one


def test_morning_only_from_9_to_12_and_not_when_empty(asha):
    lead(asha, next_follow_up_at=NOW + timedelta(hours=5))
    assert jobs.run(NOW.replace(hour=8, minute=45)) == 0
    assert jobs.run(NOW.replace(hour=12, minute=0)) == 0
    Lead.objects.all().delete()
    assert jobs.run(NOW) == 0


def test_reminder_inside_the_window_to_the_creator(asha, ravi):
    soon = lead(asha, name="Kavya Rao", company="", next_follow_up_at=NOW.replace(hour=13) + timedelta(minutes=10))
    lead(asha, next_follow_up_at=NOW.replace(hour=13) + timedelta(minutes=25))  # too far ahead
    lead(asha, next_follow_up_at=NOW.replace(hour=13) + timedelta(minutes=5), follow_up_done_at=NOW)
    lead(asha, next_follow_up_at=NOW.replace(hour=13) + timedelta(minutes=5), lead_status=LeadStatus.LOST)

    at = NOW.replace(hour=13)
    assert jobs.run(at) == 1
    row = asha.notifications.get()
    assert (row.kind, row.title, row.body, row.target) == ("REMINDER", "Follow-up at 13:40", "Kavya Rao", f"/lead/{soon.pk}")
    assert kinds(ravi) == []
    assert jobs.run(at + timedelta(minutes=5)) == 0

    # Moving the follow-up makes it a new one, with its own reminder.
    Lead.objects.filter(pk=soon.pk).update(next_follow_up_at=at + timedelta(minutes=50))
    assert jobs.run(at + timedelta(minutes=45)) == 1


def test_unanswered_between_4_hours_and_3_days_with_no_note(asha):
    at = NOW.replace(hour=14)
    waiting = lead(asha, name="Kavya Rao", company="Lotus Labs", created_at=at - timedelta(hours=5))
    lead(asha, created_at=at - timedelta(hours=3))  # too new
    lead(asha, created_at=at - timedelta(days=4))  # too old
    noted = lead(asha, created_at=at - timedelta(hours=6))
    Discussion.objects.create(lead=noted, note="Called", created_by=asha)

    assert jobs.run(at) == 1
    row = asha.notifications.get()
    assert row.body == "Kavya Rao (Lotus Labs) has had no reply for 5 hours"
    assert row.target == f"/lead/{waiting.pk}"
    assert jobs.run(at + timedelta(minutes=15)) == 0


# --- instant: a teammate's note


def test_note_goes_to_the_creator_never_the_author(asha, ravi):
    mine = lead(asha, name="Ethan Brooks")

    signed_in(asha).post(f"/api/leads/{mine.pk}/discussions/", {"note": "Own note"}, content_type="application/json")
    assert kinds(asha) == []

    r = signed_in(ravi).post(f"/api/leads/{mine.pk}/discussions/", {"note": "Sent pricing"}, content_type="application/json")
    assert r.status_code == 201
    row = asha.notifications.get()
    assert (row.title, row.body, row.target) == ("New note on Ethan Brooks", "Ravi Shah added a note.", f"/lead/{mine.pk}")
    assert kinds(ravi) == []


# --- API


def test_inbox_is_scoped_paginated_and_counts_unread(asha, ravi):
    for i in range(12):
        Notification.objects.create(owner=asha, kind="NOTE", params={"lead": f"L{i}", "author": "Ravi"}, target="/", key=f"k{i}")
    other = Notification.objects.create(owner=ravi, kind="NOTE", params={"lead": "X", "author": "A"}, target="/", key="x")
    api = signed_in(asha)

    page = api.get("/api/notifications/").json()
    assert (page["count"], page["unread"], len(page["results"])) == (12, 12, 10)
    assert page["results"][0]["title"] == "New note on L11"  # newest first

    newest = page["results"][0]["id"]
    assert api.put(f"/api/notifications/{newest}/read/").status_code == 200
    assert api.get("/api/notifications/").json()["unread"] == 11
    assert api.put(f"/api/notifications/{other.pk}/read/").status_code == 404

    assert api.put("/api/notifications/read-all/").status_code == 200
    assert api.get("/api/notifications/").json()["unread"] == 0
    assert Notification.objects.get(pk=other.pk).read_at is None


def test_inbox_needs_sign_in():
    assert Client().get("/api/notifications/").status_code == 401


def test_device_upsert_moves_the_token_and_delete_removes_it(asha, ravi):
    body = {"token": "tok-1", "platform": "ANDROID"}
    assert signed_in(asha).put("/api/notifications/devices/", body, content_type="application/json").status_code == 200
    assert signed_in(ravi).put("/api/notifications/devices/", body, content_type="application/json").status_code == 200
    assert Device.objects.get(token="tok-1").owner == ravi

    # Asha can't remove Ravi's device; Ravi can.
    signed_in(asha).delete("/api/notifications/devices/", {"token": "tok-1"}, content_type="application/json")
    assert Device.objects.filter(token="tok-1").exists()
    signed_in(ravi).delete("/api/notifications/devices/", {"token": "tok-1"}, content_type="application/json")
    assert not Device.objects.filter(token="tok-1").exists()

    bad = signed_in(asha).put("/api/notifications/devices/", {"token": "t", "platform": "IOS"}, content_type="application/json")
    assert bad.status_code == 400


def test_run_needs_the_cron_secret(settings):
    settings.CRON_SECRET = "s3cret-value"
    assert Client().post("/api/notifications/run/").status_code == 403
    assert Client().post("/api/notifications/run/", headers={"X-Cron-Secret": "wrong"}).status_code == 403
    ok = Client().post("/api/notifications/run/", headers={"X-Cron-Secret": "s3cret-value"})
    assert (ok.status_code, ok.json()) == (201, {"created": 0})

    settings.CRON_SECRET = ""
    assert Client().post("/api/notifications/run/", headers={"X-Cron-Secret": ""}).status_code == 403


# --- FCM sender


class Reply:
    def __init__(self, status):
        self.status_code, self.is_error, self.text = status, status >= 400, ""


def test_send_shapes_the_message_and_drops_dead_tokens(asha, settings, monkeypatch):
    settings.FCM_SERVICE_ACCOUNT = '{"project_id": "leadflow-test"}'
    settings.WEB_APP_URL = "https://leadflow.example"
    fcm._account.cache_clear()
    monkeypatch.setattr(fcm, "_access_token", lambda: "token")
    Device.objects.create(owner=asha, token="live", platform="ANDROID")
    Device.objects.create(owner=asha, token="dead", platform="WEB")
    row = Notification.objects.create(owner=asha, kind="NOTE", params={"lead": "Ethan", "author": "Ravi"}, target="/lead/7", key="n")
    sent = []

    def post(url, headers, json, timeout):
        sent.append((url, json["message"]))
        return Reply(404 if json["message"]["token"] == "dead" else 200)

    monkeypatch.setattr(fcm.httpx, "post", post)
    fcm.send(row)
    fcm._account.cache_clear()

    url, message = sent[0]
    assert url == "https://fcm.googleapis.com/v1/projects/leadflow-test/messages:send"
    assert message["notification"] == {"title": "New note on Ethan", "body": "Ravi added a note."}
    assert message["data"] == {"id": str(row.pk), "target": "/lead/7"}
    assert message["webpush"]["fcm_options"]["link"] == f"https://leadflow.example/dashboard?open=/lead/7&n={row.pk}"
    assert list(Device.objects.values_list("token", flat=True)) == ["live"]


def test_send_does_nothing_without_a_service_account(asha, settings, monkeypatch):
    settings.FCM_SERVICE_ACCOUNT = ""
    Device.objects.create(owner=asha, token="live", platform="ANDROID")
    monkeypatch.setattr(fcm.httpx, "post", lambda *a, **k: pytest.fail("no push without a key"))
    fcm.send(Notification.objects.create(owner=asha, kind="NOTE", params={"lead": "E", "author": "R"}, target="/", key="n"))
