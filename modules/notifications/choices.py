from django.db import models


class Platform(models.TextChoices):
    ANDROID = "ANDROID"
    WEB = "WEB"


class NotificationKind(models.TextChoices):
    MORNING = "MORNING"
    REMINDER = "REMINDER"
    UNANSWERED = "UNANSWERED"
    NOTE = "NOTE"
