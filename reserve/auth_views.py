import hashlib
from datetime import timedelta

from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm, SetPasswordForm
from django.db import transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .models import LoginAttempt


def throttle_keys(request, username):
    address = request.META.get("REMOTE_ADDR", "")
    return sorted(hashlib.sha256(value.encode()).hexdigest()
                  for value in ("ip:" + address, "account:" + username.casefold()))


@require_http_methods(["GET", "POST"])
def sign_in(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        username = request.POST.get("username", "").strip()
        password = request.POST.get("password", "")
        now = timezone.now()
        with transaction.atomic():
            attempts = []
            for key in throttle_keys(request, username):
                attempt, _ = LoginAttempt.objects.select_for_update().get_or_create(
                    key=key, defaults={"since": now},
                )
                if attempt.since <= now - timedelta(minutes=10):
                    attempt.since, attempt.count = now, 0
                attempts.append(attempt)
            if any(attempt.count >= 15 for attempt in attempts):
                return render(request, "login.html", {"error": "تعداد تلاش‌ها زیاد است. بعداً دوباره تلاش کنید."}, status=429)
            user = authenticate(request, username=username, password=password)
            for attempt in attempts:
                if user is None:
                    attempt.count += 1
                attempt.save(update_fields=["since", "count"])
        if user is not None:
            login(request, user)
            return redirect("dashboard")
        return render(request, "login.html", {"error": "شماره پرسنلی یا رمز عبور معتبر نیست."}, status=401)
    return render(request, "login.html")


@require_POST
@login_required
def sign_out(request):
    logout(request)
    return redirect("login")


@login_required
@require_http_methods(["GET", "POST"])
def password_change(request):
    form_class = SetPasswordForm if request.user.must_change_password else PasswordChangeForm
    form = form_class(request.user, request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        user.must_change_password = False
        user.save(update_fields=["password", "must_change_password"])
        update_session_auth_hash(request, user)
        return redirect("dashboard")
    return render(request, "password.html", {"form": form})
