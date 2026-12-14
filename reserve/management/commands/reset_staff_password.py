from getpass import getpass

from django.core.exceptions import ValidationError
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError

from reserve.models import User


class Command(BaseCommand):
    help = "تعیین رمز موقت برای حساب موجود"

    def add_arguments(self, parser):
        parser.add_argument("personnel_no")

    def handle(self, **options):
        try:
            user = User.objects.get(username=options["personnel_no"])
        except User.DoesNotExist as exc:
            raise CommandError("حساب پیدا نشد.") from exc
        password = getpass("Temporary password: ")
        if password != getpass("Repeat temporary password: "):
            raise CommandError("تکرار رمز یکسان نیست.")
        try:
            validate_password(password, user=user)
        except ValidationError as exc:
            raise CommandError(" ".join(exc.messages)) from exc
        user.set_password(password)
        user.must_change_password = True
        user.save(update_fields=["password", "must_change_password"])
        self.stdout.write("رمز موقت ثبت شد.")
