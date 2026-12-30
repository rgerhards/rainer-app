from django.db import models


class TravelDocumentQuerySet(models.QuerySet):
    def listed(self):
        return self.defer("content")


class TravelDocument(models.Model):
    draft = models.ForeignKey("PlanningDraft", on_delete=models.CASCADE, related_name="documents")
    filename = models.CharField(max_length=255)
    content = models.BinaryField()

    objects = TravelDocumentQuerySet.as_manager()

    class Meta:
        ordering = ["filename", "pk"]


class PlanningTask(models.Model):
    draft = models.ForeignKey("PlanningDraft", on_delete=models.CASCADE, related_name="planning_tasks")
    title = models.CharField("Aufgabe", max_length=180)
    due = models.DateField("Fällig am", blank=True, null=True)
    done = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["done", models.F("due").asc(nulls_last=True), "pk"]
