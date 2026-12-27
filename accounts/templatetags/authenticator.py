import base64
from urllib.parse import quote, urlencode

from django import template
import qrcode
from qrcode.image.svg import SvgPathFillImage

from core.branding import APP_NAME

register = template.Library()


@register.simple_tag
def authenticator_qr(seed, username):
    issuer = APP_NAME
    label = quote(issuer + ":" + username, safe=":")
    query = urlencode({"secret": seed, "issuer": issuer, "algorithm": "SHA1", "digits": 6, "period": 30})
    qr = qrcode.make(f"otpauth://totp/{label}?{query}", image_factory=SvgPathFillImage)
    return "data:image/svg+xml;base64," + base64.b64encode(qr.to_string()).decode("ascii")
