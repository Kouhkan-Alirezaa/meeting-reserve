from django.db import migrations


def protect_calendar(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")
        editor.execute("""
            ALTER TABLE reserve_booking ADD CONSTRAINT no_room_booking_overlap
            EXCLUDE USING gist (
                room_id WITH =, tstzrange("start", "end", '[)') WITH &&
            ) WHERE (cancelled_at IS NULL)
        """)


def unprotect_calendar(apps, editor):
    if editor.connection.vendor == "postgresql":
        editor.execute("ALTER TABLE reserve_booking DROP CONSTRAINT no_room_booking_overlap")


def seed_room(apps, editor):
    apps.get_model("reserve", "Room").objects.using(editor.connection.alias).get_or_create(name="اتاق جلسه", archived_at=None)


class Migration(migrations.Migration):
    dependencies = [("reserve", "0001_initial")]
    operations = [
        migrations.RunPython(protect_calendar, unprotect_calendar),
        migrations.RunPython(seed_room, migrations.RunPython.noop),
    ]
