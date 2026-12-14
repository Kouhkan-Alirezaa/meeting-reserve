from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone as utc_zone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook

from . import clock
from .models import Booking, Notice, Room, User, WaitEntry
from .services import Conflict, execute


def staff(number, **fields):
    return User.objects.create(username=number, display_name="کاربر " + number,
                               must_change_password=False, **fields)


class RoomFlow(TestCase):
    def setUp(self):
        self.room = Room.objects.get()
        self.owner = staff("001")
        self.first = staff("002")
        self.second = staff("003")
        self.start = (timezone.now() + timedelta(days=1)).replace(second=0, microsecond=0)

    def data(self, offset=0, duration=60):
        start = self.start + timedelta(minutes=offset)
        return {"room": self.room.pk, "start": start, "end": start + timedelta(minutes=duration),
                "subject": "جلسه", "headcount": 8}

    def test_half_open_and_idempotent(self):
        key = uuid4()
        pk = execute(self.owner, "book", key, self.data())
        self.assertEqual(pk, execute(self.owner, "book", key, self.data()))
        with self.assertRaisesMessage(Conflict, "شناسه درخواست"):
            execute(self.owner, "book", key, self.data(60))
        execute(self.owner, "book", uuid4(), self.data(60))
        with self.assertRaisesMessage(Conflict, "تداخل"):
            execute(self.first, "book", uuid4(), self.data(30))
        self.assertEqual(Booking.objects.count(), 2)
        self.assertFalse(WaitEntry.objects.exists())

    def test_queue_allocation_and_duplicate(self):
        booking = execute(self.owner, "book", uuid4(), self.data())
        a = execute(self.first, "wait", uuid4(), self.data())
        b = execute(self.second, "wait", uuid4(), self.data())
        with self.assertRaisesMessage(Conflict, "در صف شما"):
            execute(self.second, "wait", uuid4(), self.data())
        key = uuid4()
        execute(self.owner, "cancel_booking", key, {"id": booking})
        execute(self.owner, "cancel_booking", key, {"id": booking})
        self.assertEqual(WaitEntry.objects.get(pk=a).status, "allocated")
        self.assertEqual(WaitEntry.objects.get(pk=b).status, "waiting")
        promoted = Booking.objects.get(source_id=a)
        self.assertEqual(promoted.owner, self.first)
        self.assertEqual(Notice.objects.filter(booking=promoted, event="promoted").count(), 1)
        self.client.force_login(self.first)
        self.assertContains(self.client.get(reverse("notifications")), "درخواست صف به رزرو قطعی تبدیل شد")
        notice = Notice.objects.get(booking=promoted)
        self.client.post(reverse("read_notice", args=[notice.pk]))
        notice.refresh_from_db()
        self.assertIsNotNone(notice.read_at)

    def test_blocked_oldest_and_rollback(self):
        booking = execute(self.owner, "book", uuid4(), self.data())
        execute(self.owner, "book", uuid4(), self.data(60, 30))
        blocked = execute(self.first, "wait", uuid4(), self.data(30, 60))
        a = execute(self.second, "wait", uuid4(), self.data(0, 30))
        b = execute(self.second, "wait", uuid4(), self.data(30, 30))
        original = Notice.objects.create

        def inject(**kwargs):
            if kwargs["event"] == "promoted":
                raise RuntimeError("forced")
            return original(**kwargs)

        with patch("reserve.services.Notice.objects.create", side_effect=inject):
            with self.assertRaises(RuntimeError):
                execute(self.owner, "cancel_booking", uuid4(), {"id": booking})
        self.assertIsNone(Booking.objects.get(pk=booking).cancelled_at)
        self.assertEqual(WaitEntry.objects.filter(status="waiting").count(), 3)
        execute(self.owner, "cancel_booking", uuid4(), {"id": booking})
        self.assertEqual(WaitEntry.objects.get(pk=blocked).status, "waiting")
        self.assertEqual(set(Booking.objects.exclude(source=None).values_list("source", flat=True)), {a, b})

    def test_permissions_and_archive(self):
        booking = execute(self.owner, "book", uuid4(), self.data())
        self.client.force_login(self.first)
        self.assertEqual(self.client.get(reverse("rooms")).status_code, 403)
        self.assertEqual(self.client.get(reverse("all_bookings")).status_code, 403)
        result = self.client.post(reverse("cancel_booking", args=[booking]), {"key": uuid4()})
        self.assertEqual(result.status_code, 404)
        admin = staff("007", room_admin=True)
        self.client.force_login(admin)
        url = reverse("archive_room", args=[self.room.pk])
        self.assertEqual(self.client.post(url, {"key": uuid4()}).status_code, 409)
        execute(self.owner, "cancel_booking", uuid4(), {"id": booking})
        self.assertRedirects(self.client.post(url, {"key": uuid4()}), reverse("rooms"))
        self.assertContains(self.client.get(reverse("all_bookings")), "لغوشده")
        self.assertContains(self.client.get(reverse("dashboard")), "اتاق فعالی وجود ندارد")
        self.assertRedirects(self.client.post(reverse("rooms"), {"key": uuid4(), "name": "اتاق تازه"}), reverse("rooms"))

    def test_form_wait_to_booking_preserves_fields(self):
        booking = execute(self.owner, "book", uuid4(), self.data())
        self.client.force_login(self.first)
        local = clock.local(self.start)
        data = {"key": uuid4(), "room": self.room.pk, "date": clock.jalali(local.date()),
                "time": local.strftime("%H:%M"), "mode": "duration", "duration": 60,
                "subject": "برنامه‌ریزی", "headcount": 5, "action": "book"}
        url = reverse("slot")
        first = self.client.post(url, data)
        self.assertContains(first, 'data-code="TIME_CONFLICT"', status_code=409)
        self.assertContains(first, "برنامه‌ریزی", status_code=409)
        execute(self.owner, "cancel_booking", uuid4(), {"id": booking})
        result = self.client.post(url, {**data, "action": "wait"})
        self.assertContains(result, 'data-code="SLOT_NOW_AVAILABLE"', status_code=409)
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(Booking.objects.filter(owner=self.first).count(), 1)

    def test_shamsi_and_week_boundary(self):
        self.assertEqual(clock.parse("۱۴۰۵/۰۹/۰۴", "۱۴:۳۰"),
                         datetime(2026, 11, 25, 11, tzinfo=utc_zone.utc))
        before = datetime(2026, 11, 27, 20, 29, tzinfo=utc_zone.utc)
        after = before + timedelta(minutes=1)
        self.assertEqual(clock.week(after)[0] - clock.week(before)[0], timedelta(days=7))
        self.assertContains(self.client.get(reverse("login")), "شماره پرسنلی")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get(reverse("dashboard")), 'class="day-column ', count=7)

    def test_import_and_initial_login(self):
        with TemporaryDirectory() as directory:
            file = Path(directory) / "staff.xlsx"
            book = Workbook()
            sheet = book.active
            sheet.append(["شماره پرسنلی", "نام نمایشی", "رمز اولیه", "نقش"])
            sheet.append(["00009", "آزمایشی", "only-temporary-123", "ادمین"])
            sheet.append(["00009", "تکراری", "other-temporary-123", None])
            book.save(file)
            with self.assertRaisesMessage(CommandError, "ردیف 3"):
                call_command("import_staff", file, apply=True, allow_admin=True)
            self.assertFalse(User.objects.filter(username="00009").exists())
            sheet.delete_rows(3)
            book.save(file)
            call_command("import_staff", file, apply=True, allow_admin=True)
            call_command("import_staff", file, apply=True, allow_admin=True)
        user = User.objects.get(username="00009")
        self.assertTrue(user.room_admin)
        self.assertTrue(user.check_password("only-temporary-123"))
        self.assertEqual(self.client.post(reverse("login"), {"username": "00009", "password": "only-temporary-123"}).status_code, 302)
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("password"))
        self.assertEqual(self.client.post(reverse("password"), {
            "new_password1": "replacement-example-643", "new_password2": "replacement-example-643",
        }).status_code, 302)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)

    def test_csrf_and_login_throttle(self):
        browser = Client(enforce_csrf_checks=True)
        self.assertEqual(browser.post(reverse("login"), {}).status_code, 403)
        for _ in range(15):
            self.assertEqual(self.client.post(reverse("login"), {"username": "unknown"}).status_code, 401)
        self.assertEqual(self.client.post(reverse("login"), {"username": "unknown"}).status_code, 429)


class ConcurrentBooking(TransactionTestCase):
    def test_twenty_simultaneous_requests(self):
        room = Room.objects.create(name="آزمون هم‌زمانی")
        actors = [staff(f"staff-{i}") for i in range(20)]
        start = timezone.now() + timedelta(days=1)
        data = {"room": room.pk, "start": start, "end": start + timedelta(hours=1),
                "subject": "آزمون", "headcount": 2}
        barrier = Barrier(len(actors))

        def reserve(actor):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                execute(actor, "book", uuid4(), data)
                return "created"
            except Conflict as exc:
                return exc.code
            finally:
                connections.close_all()

        if connection.vendor == "sqlite":
            self.skipTest("Concurrent locking is tested on PostgreSQL.")
        with ThreadPoolExecutor(max_workers=len(actors)) as threads:
            results = list(threads.map(reserve, actors))
        self.assertEqual(results.count("created"), 1)
        self.assertEqual(results.count("TIME_CONFLICT"), 19)
        self.assertEqual(Booking.objects.count(), 1)
        self.assertFalse(WaitEntry.objects.exists())
        values = dict(data, room=room, owner=actors[0])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Booking.objects.create(**values)

    def test_cancellation_does_not_release_room_before_promotion(self):
        if connection.vendor == "sqlite":
            self.skipTest("Concurrent locking is tested on PostgreSQL.")
        room = Room.objects.create(name="آزمون تخصیص")
        owner, queued, newcomer = (staff(f"race-{i}") for i in range(3))
        start = timezone.now() + timedelta(days=1)
        data = {"room": room.pk, "start": start, "end": start + timedelta(hours=1),
                "subject": "آزمون صف", "headcount": 2}
        booking = execute(owner, "book", uuid4(), data)
        entry = execute(queued, "wait", uuid4(), data)
        barrier = Barrier(2)

        def cancel_original():
            try:
                barrier.wait(timeout=15)
                return execute(owner, "cancel_booking", uuid4(), {"id": booking})
            finally:
                connections.close_all()

        def try_new_booking():
            try:
                barrier.wait(timeout=15)
                execute(newcomer, "book", uuid4(), data)
            except Conflict as exc:
                return exc.code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as threads:
            cancel = threads.submit(cancel_original)
            new = threads.submit(try_new_booking)
            self.assertEqual(cancel.result(), booking)
            self.assertEqual(new.result(), "TIME_CONFLICT")
        self.assertEqual(Booking.objects.get(cancelled_at=None).source_id, entry)
