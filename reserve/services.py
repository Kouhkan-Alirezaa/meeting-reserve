import hashlib
import json

from django.db import connection, transaction
from django.http import Http404
from django.utils import timezone

from .models import Booking, Notice, Operation, Room, RoomEvent, WaitEntry


class Conflict(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def active_bookings(room):
    return Booking.objects.filter(room=room, cancelled_at=None)


def overlap(room, start, end):
    return active_bookings(room).filter(start__lt=end, end__gt=start)


def locked_room(id):
    try:
        return Room.objects.select_for_update().get(pk=id)
    except Room.DoesNotExist as exc:
        raise Http404 from exc


def check_active(room):
    if room.archived_at:
        raise Conflict("ROOM_ARCHIVED", "این اتاق بایگانی شده است.")


def create_slot(actor, action, data):
    room = locked_room(data["room"])
    check_active(room)
    start, end = data["start"], data["end"]
    if start <= timezone.now():
        raise Conflict("BOOKING_STARTED", "زمان شروع باید در آینده باشد.")
    overlapping = overlap(room, start, end)
    values = {key: data[key] for key in ("start", "end", "subject", "headcount")}
    values.update(room=room, owner=actor)
    if action == "book":
        if overlapping.exists():
            raise Conflict("TIME_CONFLICT", "این بازه تداخل دارد. می‌توانید وارد صف انتظار شوید.")
        booking = Booking.objects.create(**values)
        Notice.objects.create(booking=booking, event="booked")
        return booking.pk
    if not overlapping.exists():
        raise Conflict("SLOT_NOW_AVAILABLE", "بازه آزاد شده است. می‌توانید رزرو را ثبت کنید.")
    if overlapping.filter(owner=actor, start=start, end=end).exists():
        raise Conflict("OWN_BOOKING", "همین بازه قبلاً به نام شما رزرو شده است.")
    if WaitEntry.objects.filter(room=room, owner=actor, start=start, end=end,
                                status="waiting").exists():
        raise Conflict("DUPLICATE_WAIT", "این درخواست در صف شما وجود دارد.")
    return WaitEntry.objects.create(**values).pk


def promote(room, now):
    pending = WaitEntry.objects.filter(room=room, status="waiting")
    pending.filter(start__lte=now).update(status="expired", resolved_at=now)
    for entry in pending.filter(start__gt=now).order_by("created_at", "id"):
        if overlap(room, entry.start, entry.end).exists():
            continue
        booking = Booking.objects.create(
            room=room, owner=entry.owner, start=entry.start, end=entry.end,
            subject=entry.subject, headcount=entry.headcount, source=entry,
        )
        entry.status = "allocated"
        entry.resolved_at = now
        entry.save(update_fields=["status", "resolved_at"])
        Notice.objects.create(booking=booking, event="promoted")


def cancel(actor, action, pk):
    model = Booking if action == "cancel_booking" else WaitEntry
    try:
        slot = model.objects.get(pk=pk, owner=actor)
    except model.DoesNotExist as exc:
        raise Http404 from exc
    room = locked_room(slot.room_id)
    slot.refresh_from_db()
    now = timezone.now()
    if action == "cancel_booking":
        if slot.cancelled_at:
            return pk
        if slot.start <= now:
            raise Conflict("BOOKING_STARTED", "زمان جلسه شروع شده است.")
        slot.cancelled_at = now
        slot.save(update_fields=["cancelled_at"])
        Notice.objects.create(booking=slot, event="cancelled")
        promote(room, now)
    elif slot.status != "cancelled":
        if slot.status != "waiting" or slot.start <= now:
            raise Conflict("WAIT_RESOLVED", "این درخواست دیگر در انتظار نیست.")
        slot.status = "cancelled"
        slot.resolved_at = now
        slot.save(update_fields=["status", "resolved_at"])
    return pk


def change_room(actor, action, data):
    if action == "add_room":
        if Room.objects.filter(name=data["name"], archived_at=None).exists():
            raise Conflict("ROOM_NAME_EXISTS", "اتاق فعال با این نام وجود دارد.")
        room = Room.objects.create(name=data["name"])
    else:
        room = locked_room(data["id"])
        if room.archived_at:
            return room.pk
        now = timezone.now()
        if active_bookings(room).filter(end__gt=now).exists() or WaitEntry.objects.filter(
            room=room, status="waiting", start__gt=now,
        ).exists():
            raise Conflict("ROOM_HAS_COMMITMENTS", "اتاق رزرو جاری، آینده یا صف فعال دارد.")
        room.archived_at = now
        room.save(update_fields=["archived_at"])
    RoomEvent.objects.create(actor=actor, room=room, action=action)
    return room.pk


@transaction.atomic
def execute(actor, action, key, data):
    # Serialize repeat keys for a user before taking a room lock.
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                           ["room-actor:" + str(actor.pk)])
            if action == "add_room":
                cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                               ["room-name:" + data["name"]])
    digest = hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()
    previous = Operation.objects.filter(actor=actor, action=action, key=key).first()
    if previous:
        if previous.request_hash != digest:
            raise Conflict("KEY_REUSED", "شناسه درخواست قبلاً با اطلاعات دیگری استفاده شده است.")
        return previous.result
    if action in ("book", "wait"):
        result = create_slot(actor, action, data)
    elif action in ("cancel_booking", "cancel_wait"):
        result = cancel(actor, action, data["id"])
    else:
        result = change_room(actor, action, data)
    Operation.objects.create(actor=actor, action=action, key=key, request_hash=digest, result=result)
    return result
