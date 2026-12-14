from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models import F, Q


class User(AbstractUser):
    display_name = models.CharField(max_length=150)
    room_admin = models.BooleanField(default=False)
    must_change_password = models.BooleanField(default=True)


class Room(models.Model):
    name = models.CharField(max_length=100)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["name"], condition=Q(archived_at=None),
                                    name="unique_active_room_name"),
        ]


class Slot(models.Model):
    room = models.ForeignKey(Room, on_delete=models.PROTECT)
    owner = models.ForeignKey(User, on_delete=models.PROTECT)
    start = models.DateTimeField()
    end = models.DateTimeField()
    subject = models.CharField(max_length=200)
    headcount = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True
        constraints = [
            models.CheckConstraint(condition=Q(end__gt=F("start")), name="%(class)s_interval"),
            models.CheckConstraint(condition=Q(headcount__gt=0), name="%(class)s_headcount"),
        ]


class WaitEntry(Slot):
    status = models.CharField(max_length=12, default="waiting")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta(Slot.Meta):
        indexes = [models.Index(fields=["room", "status", "created_at", "id"])]
        constraints = Slot.Meta.constraints + [
            models.UniqueConstraint(
                fields=["room", "owner", "start", "end"], condition=Q(status="waiting"),
                name="unique_waiting_slot",
            ),
        ]


class Booking(Slot):
    cancelled_at = models.DateTimeField(null=True, blank=True)
    source = models.OneToOneField(WaitEntry, null=True, blank=True, on_delete=models.PROTECT)

    class Meta(Slot.Meta):
        indexes = [models.Index(fields=["room", "cancelled_at", "start", "end"])]


class Notice(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.PROTECT)
    event = models.CharField(max_length=12)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["booking", "event"], name="unique_booking_notice"),
        ]


class Operation(models.Model):
    actor = models.ForeignKey(User, on_delete=models.CASCADE)
    action = models.CharField(max_length=25)
    key = models.UUIDField()
    request_hash = models.CharField(max_length=64)
    result = models.PositiveBigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["actor", "action", "key"], name="unique_operation"),
        ]


class RoomEvent(models.Model):
    actor = models.ForeignKey(User, on_delete=models.PROTECT)
    room = models.ForeignKey(Room, on_delete=models.PROTECT)
    action = models.CharField(max_length=12)
    created_at = models.DateTimeField(auto_now_add=True)


class LoginAttempt(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    since = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)
