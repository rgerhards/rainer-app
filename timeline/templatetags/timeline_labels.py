from django import template

from timeline.forms import KIND_LABELS


register = template.Library()


@register.filter
def timeline_kind(kind):
    return KIND_LABELS.get(kind, kind)
