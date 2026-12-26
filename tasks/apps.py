from django.apps import AppConfig

from core.modules import Module


class TasksConfig(AppConfig):
    name = "tasks"
    assistant_module = Module(
        "tasks", "Aufgaben", "tasks:index", "tasks/", "tasks.urls", offline=False,
        agent_scopes=(
            ("tasks.create", "Private Aufgaben anlegen"),
            ("tasks.notify", "Private Benachrichtigungen senden"),
        ),
    )
