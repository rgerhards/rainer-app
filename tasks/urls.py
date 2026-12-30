from django.urls import path

from . import agent, mobile, views, voice


app_name = "tasks"
urlpatterns = [
    path("sprachtest/", voice.voice, name="voice"),
    path("", views.index, name="index"),
    path("tagesvorschau/", views.day_preview, name="day_preview"),
    path("aufgabe/<int:pk>/", views.edit, name="edit"),
    path("aufgabe/<int:pk>/aktion/", views.task_action, name="task_action"),
    path("posteingang/", views.inbox, name="inbox"),
    path("posteingang/faellig/", views.due_summary, name="due_summary"),
    path("posteingang/<int:pk>/aktion/", views.notification_action, name="notification_action"),
    path("mobile/", mobile.mobile, name="mobile"),
    path("agent/tasks/", agent.create_task, name="agent_task"),
    path("agent/notifications/", agent.create_notification, name="agent_notification"),
]
