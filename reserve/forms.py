from datetime import timedelta

from django import forms

from . import clock


class KeyForm(forms.Form):
    key = forms.UUIDField(widget=forms.HiddenInput(), error_messages={"required": "درخواست را دوباره باز کنید."})


class RoomForm(KeyForm):
    name = forms.CharField(label="نام اتاق", max_length=100)


class PersianIntegerField(forms.IntegerField):
    widget = forms.TextInput(attrs={"inputmode": "numeric", "dir": "ltr"})

    def to_python(self, value):
        if isinstance(value, str):
            value = value.translate(clock.DIGITS)
        return super().to_python(value)


class SlotForm(KeyForm):
    room = forms.ChoiceField(label="اتاق")
    date = forms.CharField(label="تاریخ شروع (شمسی)", max_length=10)
    time = forms.CharField(label="ساعت شروع", max_length=5)
    mode = forms.ChoiceField(label="روش تعیین پایان", choices=[("end", "ساعت پایان"), ("duration", "مدت جلسه")])
    end_date = forms.CharField(label="تاریخ پایان (شمسی)", max_length=10, required=False)
    end_time = forms.CharField(label="ساعت پایان", max_length=5, required=False)
    duration = PersianIntegerField(label="مدت جلسه (دقیقه)", min_value=1, required=False)
    subject = forms.CharField(label="موضوع جلسه", max_length=200)
    headcount = PersianIntegerField(label="تعداد نفرات", min_value=1, max_value=2**63 - 1)

    def __init__(self, *args, rooms, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["room"].choices = [(r.pk, r.name) for r in rooms]
        for field in ("date", "time", "end_date", "end_time"):
            self.fields[field].widget.attrs["dir"] = "ltr"

    def clean(self):
        data = super().clean()
        if not data.get("date") or not data.get("time"):
            return data
        try:
            data["start"] = clock.parse(data["date"], data["time"])
        except ValueError:
            self.add_error("date", "تاریخ شمسی یا ساعت شروع معتبر نیست. نمونه ۱۴۰۵/۰۹/۰۴ و ۱۴:۳۰")
            return data
        if data.get("mode") == "duration":
            if not data.get("duration"):
                self.add_error("duration", "مدت جلسه را به دقیقه وارد کنید.")
                return data
            try:
                data["end"] = data["start"] + timedelta(minutes=data["duration"])
                clock.label(data["end"])
            except (OverflowError, ValueError):
                self.add_error("duration", "تاریخ پایان قابل نمایش نیست.")
                return data
        elif data.get("mode") == "end":
            try:
                data["end"] = clock.parse(data.get("end_date") or data["date"], data.get("end_time", ""))
            except ValueError:
                self.add_error("end_time", "تاریخ یا ساعت پایان معتبر نیست.")
                return data
        if "end" in data and data["end"] <= data["start"]:
            self.add_error("end_time" if data["mode"] == "end" else "duration",
                           "پایان باید بعد از شروع باشد.")
        return data
