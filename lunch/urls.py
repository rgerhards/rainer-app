from django.contrib.auth.decorators import login_required
from django.urls import path
from django.views.decorators.http import require_safe
from django.views.generic import TemplateView

from .apps import LunchConfig


app_name = "lunch"
overview = TemplateView.as_view(
    template_name="module_landing.html",
    extra_context={"module_title": LunchConfig.assistant_module.title},
)
urlpatterns = [path("", login_required(require_safe(overview)), name="overview")]
