from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from .import_staff import HEADERS


class Command(BaseCommand):
    help = "ساخت قالب اکسل خالی برای کارکنان"

    def add_arguments(self, parser):
        parser.add_argument("xlsx", type=Path)

    def handle(self, **options):
        path = options["xlsx"]
        if path.exists():
            raise CommandError("فایل مقصد از قبل وجود دارد.")
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "کارکنان"
        sheet.sheet_view.rightToLeft = True
        sheet.append(list(HEADERS))
        sheet.freeze_panes = "A2"
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="154B94")
        for column in "ABCD":
            sheet.column_dimensions[column].width = 26
        for row in range(2, 502):
            sheet[f"A{row}"].number_format = "@"
            sheet[f"C{row}"].number_format = "@"
        workbook.save(path)
