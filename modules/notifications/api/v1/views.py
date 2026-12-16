import hmac

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import PermissionDenied

from base.exceptions import SerializerError
from base.pagination import DefaultPagination
from base.views import BaseAV
from modules.notifications import jobs
from modules.notifications.api.v1.serializers import (
    DeviceSerializer,
    DeviceTokenSerializer,
    NotificationPageSerializer,
    NotificationSerializer,
    RunResultSerializer,
)
from modules.notifications.models import Device


def valid(serializer):
    if not serializer.is_valid():
        raise SerializerError(serializer.errors)
    return serializer.validated_data


class DeviceAV(BaseAV):
    """Register this phone's or browser's FCM token for the signed-in user (PUT again whenever it changes; the
    token moves to whoever signed in last). DELETE it at sign-out so the device stops getting this user's pushes."""

    http_method_names = ["put", "delete", "options"]

    @extend_schema(request=DeviceSerializer, responses={200: OpenApiTypes.OBJECT}, operation_id="put_notification_device")
    def put(self, request):
        body = valid(DeviceSerializer(data=request.data))
        Device.objects.update_or_create(
            token=body["token"], defaults={"owner": request.user, "platform": body["platform"]}
        )
        return self.success("Device saved.")

    @extend_schema(request=DeviceTokenSerializer, responses={200: OpenApiTypes.OBJECT}, operation_id="delete_notification_device")
    def delete(self, request):
        body = valid(DeviceTokenSerializer(data=request.data))
        request.user.devices.filter(token=body["token"]).delete()
        return self.success("Device removed.")


class NotificationListAV(BaseAV):
    "The signed-in user's inbox, newest first, with `unread`: how many are not read yet."

    http_method_names = ["get", "options"]

    @extend_schema(responses={200: NotificationPageSerializer}, operation_id="get_notifications")
    def get(self, request):
        rows = request.user.notifications.all()
        paginator = DefaultPagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        response = paginator.get_paginated_response(NotificationSerializer(page, many=True).data)
        response.data["unread"] = rows.filter(read_at__isnull=True).count()
        return response


class NotificationReadAV(BaseAV):
    http_method_names = ["put", "options"]

    @extend_schema(request=None, responses={200: OpenApiTypes.OBJECT}, operation_id="put_notification_read")
    def put(self, request, pk: int):
        row = get_object_or_404(request.user.notifications, pk=pk)
        if row.read_at is None:
            row.read_at = timezone.now()
            row.save(update_fields=["read_at"])
        return self.success("Marked as read.")


class NotificationReadAllAV(BaseAV):
    http_method_names = ["put", "options"]

    @extend_schema(request=None, responses={200: OpenApiTypes.OBJECT}, operation_id="put_notifications_read_all")
    def put(self, request):
        request.user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
        return self.success("All marked as read.")


class RunAV(BaseAV):
    "Called by the cron Worker with the X-Cron-Secret header; creates and pushes what is due now."

    authentication = False
    http_method_names = ["post", "options"]

    @extend_schema(request=None, responses={201: RunResultSerializer}, operation_id="run_notifications")
    def post(self, request):
        secret = request.headers.get("X-Cron-Secret", "")
        if not settings.CRON_SECRET or not hmac.compare_digest(secret, settings.CRON_SECRET):
            raise PermissionDenied("Wrong cron secret.")
        return {"created": jobs.run()}
