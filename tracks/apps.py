from django.apps import AppConfig

from core.modules import Module


class TracksConfig(AppConfig):
    name = "tracks"
    assistant_module = Module("tracks", "Tracks", "tracks:overview", "tracks/", "tracks.urls")
