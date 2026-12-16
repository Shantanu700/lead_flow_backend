from django.conf import settings
from django.db import models

from modules.notifications.choices import NotificationKind, Platform
from modules.notifications.texts import text

# Plain models, not ModelBase: dead tokens and old rows are deleted for real, and a token can re-register.


class Device(models.Model):
    "An FCM registration token of one of the user's phones or browsers."

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="devices")
    token = models.CharField(max_length=512, unique=True)
    platform = models.CharField(max_length=16, choices=Platform.choices)
    updated_at = models.DateTimeField(auto_now=True)


class Notification(models.Model):
    "The inbox row; a push is only its alert. `target` is the app route it opens, such as /lead/12."

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=32, choices=NotificationKind.choices)
    params = models.JSONField(default=dict)
    target = models.CharField(max_length=64)
    # Unique per owner (MORNING:<date>, REMINDER:<lead>:<time>, …), so a repeated cron run sends nothing twice.
    key = models.CharField(max_length=64)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]
        constraints = [models.UniqueConstraint(fields=["owner", "key"], name="notification_once_per_key")]

    @property
    def title(self) -> str:
        return text(self.kind, self.params)[0]

    @property
    def body(self) -> str:
        return text(self.kind, self.params)[1]
