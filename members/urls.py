from django.urls import path

from . import views

app_name = "members"

urlpatterns = [
    path("members/<uuid:pk>/photo/", views.MemberPhotoView.as_view(), name="photo"),
    path("members/<uuid:pk>/player-photo/", views.MemberPhotoView.as_view(field="player_photo"), name="player_photo"),
    path("members/<uuid:pk>/profile-photo/", views.MemberPhotoView.as_view(field="profile_photo"), name="profile_photo"),
    path("members/<uuid:pk>/staff-photo/", views.MemberPhotoView.as_view(field="staff_photo"), name="staff_photo"),
    path("members/<uuid:pk>/roster-photo/", views.MemberPhotoView.as_view(field="roster"), name="roster_photo"),
    path("members/<uuid:pk>/staff-roster-photo/", views.MemberPhotoView.as_view(field="staff_roster"), name="staff_roster_photo"),
]
