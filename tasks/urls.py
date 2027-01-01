from django.urls import path

from . import agent, mobile, views, voice, voice_mobile


app_name = "tasks"
urlpatterns = [
    path("sprachtest/", voice.voice, name="voice"),
    path("", views.index, name="index"),
    path("tagesvorschau/", views.day_preview, name="day_preview"),
    path("aufgabe/<int:pk>/", views.edit, name="edit"),
    path("aufgabe/<int:pk>/aktion/", views.task_action, name="task_action"),
    path("posteingang/", views.inbox, name="inbox"),
    path("posteingang/archiv/", views.notification_archive, name="notification_archive"),
    path("posteingang/gelesene-erledigen/", views.archive_read_notifications, name="archive_read_notifications"),
    path("posteingang/faellig/", views.due_summary, name="due_summary"),
    path("posteingang/<int:pk>/aktion/", views.notification_action, name="notification_action"),
    path("mobile/", mobile.mobile, name="mobile"),
    path("mobile/voice/", voice_mobile.voice_mobile, name="voice_mobile"),
    path("mobile/voice/save/", voice_mobile.voice_mobile_save, name="voice_mobile_save"),
    path("agent/tasks/", agent.create_task, name="agent_task"),
    path("agent/notifications/", agent.create_notification, name="agent_notification"),
]
