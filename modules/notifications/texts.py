"""Every notification's words, built from its kind and params. The push and the API both use these, so the
apps show `title` and `body` as they come. No phone numbers or note text: pushes pass through Google and show
on lock screens."""

from modules.notifications.choices import NotificationKind as Kind


def _named(p: dict) -> str:
    return p["name"] + (f" ({p['company']})" if p.get("company") else "")


def _morning(p: dict) -> tuple[str, str]:
    parts = [f"{p['today']} today" if p["today"] != "0" else "", f"{p['overdue']} overdue" if p["overdue"] != "0" else ""]
    return "Today's follow-ups", ", ".join(x for x in parts if x)


TEXTS = {
    Kind.MORNING: _morning,
    Kind.REMINDER: lambda p: (f"Follow-up at {p['time']}", p["name"] + (f" · {p['company']}" if p.get("company") else "")),
    Kind.UNANSWERED: lambda p: ("New lead waiting", f"{_named(p)} has had no reply for {p['hours']} hours"),
    Kind.NOTE: lambda p: (f"New note on {p['lead']}", f"{p['author']} added a note."),
}


def text(kind: str, params: dict) -> tuple[str, str]:
    return TEXTS[kind](params)
