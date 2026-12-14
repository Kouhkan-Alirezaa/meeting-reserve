from pathlib import Path
from zipfile import BadZipFile

from django.contrib.auth.hashers import make_password
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from reserve.models import User


HEADERS = {
    "شماره پرسنلی": "personnel_no", "نام نمایشی": "display_name",
    "رمز اولیه": "initial_password", "نقش": "role",
}
REQUIRED = {"personnel_no", "display_name", "initial_password"}
ROLES = {"": False, "employee": False, "کارمند": False, "admin": True, "ادمین": True}


def read_rows(file, allow_admin):
    try:
        workbook = load_workbook(file, read_only=True)
    except (OSError, BadZipFile, InvalidFileException, ValueError, KeyError) as exc:
        raise CommandError("خواندن فایل XLSX ممکن نبود.") from exc
    try:
        rows = workbook.active.iter_rows(values_only=True)
        headers = [str(cell).strip() if cell is not None else "" for cell in next(rows, ())]
        headers = [HEADERS.get(value, value) for value in headers]
        if not REQUIRED.issubset(headers) or any(headers.count(name) > 1 for name in REQUIRED | {"role"}):
            raise CommandError("ستون‌های ضروری مفقود یا تکراری هستند.")
        valid, errors, seen = [], [], set()
        for row, values in enumerate(rows, 2):
            if all(value is None or value == "" for value in values):
                continue
            data = dict(zip(headers, values))
            error = validate_row(data, seen, allow_admin)
            if error:
                errors.append(f"ردیف {row} — {error}")
            else:
                valid.append(data)
        if errors:
            raise CommandError("\n".join(errors))
        return valid
    finally:
        workbook.close()


def validate_row(data, seen, allow_admin):
    personnel = data.get("personnel_no")
    name = data.get("display_name")
    password = data.get("initial_password")
    role = data.get("role")
    if not isinstance(personnel, str) or not personnel.strip() or len(personnel.strip()) > 150 or personnel.startswith("="):
        return "شماره پرسنلی باید متن معتبر باشد."
    personnel = personnel.strip()
    if personnel in seen:
        return "شماره پرسنلی در فایل تکراری است."
    seen.add(personnel)
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 150 or name.startswith("="):
        return "نام نمایشی معتبر نیست."
    if not isinstance(password, str) or not 8 <= len(password) <= 256 or not password.strip() or password.startswith("="):
        return "رمز اولیه باید متن ۸ تا ۲۵۶ کاراکتری باشد."
    role = str(role).strip().casefold() if role is not None else ""
    if role not in ROLES:
        return "نقش باید کارمند یا ادمین باشد."
    if ROLES[role] and not allow_admin:
        return "برای واردسازی ادمین، گزینه --allow-admin لازم است."
    data.update(personnel_no=personnel, display_name=name.strip(), room_admin=ROLES[role])
    return None


class Command(BaseCommand):
    help = "اعتبارسنجی و واردسازی کارکنان از فایل اکسل"

    def add_arguments(self, parser):
        parser.add_argument("xlsx", type=Path)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--allow-admin", action="store_true")

    def handle(self, **options):
        rows = read_rows(options["xlsx"], options["allow_admin"])
        numbers = [row["personnel_no"] for row in rows]
        existing = set(User.objects.filter(username__in=numbers).values_list("username", flat=True))
        if not options["apply"]:
            self.stdout.write(f"حساب جدید: {len(rows) - len(existing)} | موجود: {len(existing)}")
            return
        inserted = 0
        with transaction.atomic():
            for row in rows:
                number = row["personnel_no"]
                if number in existing:
                    continue
                _, created = User.objects.get_or_create(username=number, defaults={
                    "display_name": row["display_name"], "room_admin": row["room_admin"],
                    "password": make_password(row["initial_password"]),
                })
                inserted += created
        self.stdout.write(f"حساب ایجادشده: {inserted} | حساب موجود و بدون تغییر: {len(rows) - inserted}")
