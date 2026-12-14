from django.urls import path

from reserve import auth_views, views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("auth/login", auth_views.sign_in, name="login"),
    path("auth/logout", auth_views.sign_out, name="logout"),
    path("auth/password", auth_views.password_change, name="password"),
    path("bookings/new", views.slot_form, name="slot"),
    path("bookings/mine", views.history, name="bookings"),
    path("bookings/<int:pk>", views.booking_detail, name="booking_detail"),
    path("bookings/<int:pk>/cancel", views.cancel, {"action": "cancel_booking"}, name="cancel_booking"),
    path("waitlist/mine", views.history, {"kind": "wait"}, name="waitlist"),
    path("waitlist/<int:pk>/cancel", views.cancel, {"action": "cancel_wait"}, name="cancel_wait"),
    path("notifications", views.notifications, name="notifications"),
    path("notifications/<int:pk>/read", views.read_notice, name="read_notice"),
    path("rooms", views.rooms_admin, name="rooms"),
    path("rooms/<int:pk>/archive", views.rooms_admin, name="archive_room"),
    path("admin/bookings", views.history, {"kind": "all"}, name="all_bookings"),
]
