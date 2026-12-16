import threading

from django.db import close_old_connections, transaction

from modules.notifications import fcm
from modules.notifications.choices import NotificationKind as Kind
from modules.notifications.models import Notification


def notify(owner_id: int, key: str, kind: str, params: dict, target: str) -> Notification | None:
    "Create the inbox row once per (owner, key); returns it only when it is new."
    row, new = Notification.objects.get_or_create(
        owner_id=owner_id, key=key, defaults={"kind": kind, "params": params, "target": target}
    )
    return row if new else None


def _push_later(row: Notification) -> None:
    "Push once the request's transaction commits, on a thread, so the save doesn't wait for Google."

    def go():
        try:
            fcm.send(row)
        finally:
            close_old_connections()

    # ponytail: a thread per push, not a queue; add one if sends start failing under load.
    transaction.on_commit(lambda: threading.Thread(target=go, daemon=True).start())


def note_added(discussion) -> None:
    "Tell the lead's creator a teammate added a note; never the note's own author."
    lead, author = discussion.lead, discussion.created_by
    if not lead.created_by_id or lead.created_by_id == getattr(author, "pk", None):
        return
    params = {"lead": lead.name, "author": (author.name or author.email.split("@")[0]) if author else "Someone"}
    row = notify(lead.created_by_id, f"{Kind.NOTE}:{discussion.pk}", Kind.NOTE, params, f"/lead/{lead.pk}")
    if row:
        _push_later(row)
