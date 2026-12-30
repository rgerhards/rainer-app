from django.urls import path

from . import portfolio


urlpatterns = [
    path("<int:pk>/dokumente/neu/", portfolio.document_upload, name="document_upload"),
    path("<int:pk>/dokumente/<int:document_pk>/", portfolio.document_download,
         name="document_download"),
    path("<int:pk>/dokumente/<int:document_pk>/loeschen/", portfolio.document_delete,
         name="document_delete"),
    path("<int:pk>/aufgaben/neu/", portfolio.task_edit, name="planning_task_add"),
    path("<int:pk>/aufgaben/<int:task_pk>/", portfolio.task_edit, name="planning_task_edit"),
    path("<int:pk>/aufgaben/<int:task_pk>/status/", portfolio.task_done, name="planning_task_done"),
    path("<int:pk>/aufgaben/<int:task_pk>/loeschen/", portfolio.task_delete,
         name="planning_task_delete"),
]
