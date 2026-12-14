from datetime import timedelta
from functools import wraps
from uuid import uuid4

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from . import clock, services
from .forms import KeyForm, RoomForm, SlotForm
from .models import Booking, Notice, Room, WaitEntry


def ready(view):
    @login_required
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if request.user.must_change_password:
            return redirect("password")
        return view(request, *args, **kwargs)
    return wrapped


def badge(request):
    user = request.user
    count = 0
    if user.is_authenticated and not user.must_change_password:
        count = Notice.objects.filter(booking__owner=user, read_at=None).count()
    return {"unread": count}


def csrf_failure(request, reason=""):
    return render(request, "error.html", {"error": "اعتبار فرم پایان یافته است. صفحه را دوباره باز کنید."}, status=403)


@ready
@require_safe
def dashboard(request):
    now = timezone.now()
    days = clock.week(now)
    rooms = list(Room.objects.filter(archived_at=None).order_by("id"))
    selected = request.GET.getlist("room")
    if "filter" not in request.GET:
        selected = [str(room.pk) for room in rooms]
    calendars = []
    for room in rooms:
        if str(room.pk) in selected:
            start, end = clock.combine(days[0]), clock.combine(days[-1] + timedelta(days=1))
            bookings = list(services.overlap(room, start, end).select_related("owner").order_by("start"))
            calendars.append((room, clock.calendar_days(days, bookings, now)))
    current = clock.local(now)
    return render(request, "dashboard.html", {
        "rooms": rooms, "selected": selected, "calendars": calendars,
        "range_start": clock.jalali(days[0]), "range_end": clock.jalali(days[-1]),
        "scroll_minute": max(0, current.hour * 60 + current.minute - 105),
        "today": clock.jalali(current.date()), "hours": range(24),
    })


@ready
@require_http_methods(["GET", "POST"])
def slot_form(request):
    rooms = list(Room.objects.filter(archived_at=None).order_by("id"))
    current = clock.local(timezone.now())
    upcoming = current.replace(second=0, microsecond=0) + timedelta(minutes=15 - current.minute % 15)
    initial = {
        "key": uuid4(), "room": request.GET.get("room") or (rooms[0].pk if rooms else None),
        "date": request.GET.get("date") or clock.jalali(upcoming.date()),
        "time": request.GET.get("time") or upcoming.strftime("%H:%M"),
        "mode": "duration", "duration": 30, "headcount": 1,
    }
    event = None
    if request.method == "GET" and request.GET.get("event", "").isdigit():
        event = get_object_or_404(Booking.objects.select_related("owner", "room"), pk=request.GET["event"], cancelled_at=None)
        start, end = clock.local(event.start), clock.local(event.end)
        initial.update(room=event.room_id, date=clock.jalali(start.date()), time=start.strftime("%H:%M"),
                       mode="end", end_date=clock.jalali(end.date()), end_time=end.strftime("%H:%M"))
    action = "wait" if (request.POST.get("action") == "wait" or event) else "book"
    form = SlotForm(request.POST if request.method == "POST" else None, initial=initial, rooms=rooms)
    conflict = None
    status = 200
    if request.method == "POST":
        if form.is_valid():
            data = {name: form.cleaned_data[name] for name in ("room", "start", "end", "subject", "headcount")}
            try:
                result = services.execute(request.user, action, form.cleaned_data["key"], data)
            except services.Conflict as exc:
                conflict, status = exc, 409
                if exc.code == "TIME_CONFLICT":
                    action = "wait"
                if exc.code == "SLOT_NOW_AVAILABLE":
                    action = "book"
            else:
                messages.success(request, "رزرو قطعی شد." if action == "book" else "درخواست در صف ثبت شد.")
                if action == "book":
                    return redirect("booking_detail", pk=result)
                return redirect("waitlist")
        else:
            status = 400
    span = None
    if form.is_bound and "start" in form.cleaned_data and "end" in form.cleaned_data:
        span = (clock.label(form.cleaned_data["start"]), clock.label(form.cleaned_data["end"]))
    event_display = (clock.label(event.start), clock.label(event.end)) if event else None
    return render(request, "slot.html", {"form": form, "action": action, "conflict": conflict,
                "event": event, "event_display": event_display, "span": span, "rooms": rooms}, status=status)


def slot_row(slot, now):
    if isinstance(slot, Booking):
        if slot.cancelled_at:
            status = "لغوشده"
        elif slot.start > now:
            status = "آینده"
        elif slot.end > now:
            status = "در حال برگزاری"
        else:
            status = "پایان‌یافته"
        can_cancel = not slot.cancelled_at and slot.start > now
    else:
        effective = "expired" if slot.status == "waiting" and slot.start <= now else slot.status
        status = {"waiting": "در انتظار", "expired": "منقضی", "allocated": "تخصیص‌یافته",
                  "cancelled": "لغوشده"}[effective]
        can_cancel = effective == "waiting"
    return {"slot": slot, "start": clock.label(slot.start), "end": clock.label(slot.end),
            "status": status, "can_cancel": can_cancel, "key": uuid4()}


def listing(request, kind):
    if kind == "all" and not request.user.room_admin:
        raise PermissionDenied
    model = WaitEntry if kind == "wait" else Booking
    items = model.objects.select_related("room", "owner").order_by("-start", "-pk")
    if kind != "all":
        items = items.filter(owner=request.user)
    page = Paginator(items, 25).get_page(request.GET.get("page"))
    now = timezone.now()
    return render(request, "list.html", {"rows": [slot_row(slot, now) for slot in page.object_list],
        "page": page, "kind": kind, "title": {"mine": "رزروهای من", "wait": "صف من", "all": "سوابق همه"}[kind]})


@ready
@require_safe
def history(request, kind="mine"):
    return listing(request, kind)


@ready
@require_safe
def booking_detail(request, pk):
    booking = get_object_or_404(Booking.objects.select_related("room", "owner"), pk=pk, owner=request.user)
    return render(request, "list.html", {"rows": [slot_row(booking, timezone.now())],
                                         "kind": "mine", "title": "جزئیات رزرو"})


@ready
@require_POST
def cancel(request, pk, action):
    target = "bookings" if action == "cancel_booking" else "waitlist"
    form = KeyForm(request.POST)
    if not form.is_valid():
        return render(request, "error.html", {"error": "شناسه درخواست معتبر نیست."}, status=400)
    try:
        services.execute(request.user, action, form.cleaned_data["key"], {"id": pk})
    except services.Conflict as exc:
        return render(request, "error.html", {"error": str(exc)}, status=409)
    messages.success(request, "لغو انجام شد.")
    return redirect(target)


@ready
@require_safe
def notifications(request):
    items = Notice.objects.filter(booking__owner=request.user).select_related("booking").order_by("-created_at", "-pk")
    page = Paginator(items, 25).get_page(request.GET.get("page"))
    titles = {"booked": "رزرو ثبت شد", "cancelled": "رزرو لغو شد", "promoted": "درخواست صف به رزرو قطعی تبدیل شد"}
    return render(request, "notices.html", {"page": page, "rows": [
        (notice, titles[notice.event], clock.label(notice.created_at)) for notice in page.object_list
    ]})


@ready
@require_POST
def read_notice(request, pk):
    notice = get_object_or_404(Notice, pk=pk, booking__owner=request.user)
    Notice.objects.filter(pk=notice.pk, read_at=None).update(read_at=timezone.now())
    return redirect("notifications")


@ready
@require_http_methods(["GET", "POST"])
def rooms_admin(request, pk=None):
    if not request.user.room_admin:
        raise PermissionDenied
    form = RoomForm(request.POST if request.method == "POST" and pk is None else None, initial={"key": uuid4()})
    error, status = None, 200
    if request.method == "POST":
        mutation = KeyForm(request.POST) if pk else form
        if mutation.is_valid():
            action, data = ("archive_room", {"id": pk}) if pk else ("add_room", {"name": form.cleaned_data["name"]})
            try:
                services.execute(request.user, action, mutation.cleaned_data["key"], data)
            except services.Conflict as exc:
                error, status = str(exc), 409
            else:
                messages.success(request, "اتاق بایگانی شد." if pk else "اتاق ایجاد شد.")
                return redirect("rooms")
        else:
            error, status = "اطلاعات فرم معتبر نیست.", 400
    rooms = [(room, uuid4()) for room in Room.objects.all().order_by("archived_at", "id")]
    return render(request, "rooms.html", {"form": form, "rooms": rooms, "error": error}, status=status)
