from django import template

from core.models import AppConfiguration

register = template.Library()


@register.simple_tag
def esri_imagery_key():
    return AppConfiguration.current().esri_api_key
