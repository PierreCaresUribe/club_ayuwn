"""Un enlace y un QR para la misma invitación, sin persistir el secreto.

El fragmento no se envía en la petición HTTP de apertura. La página lo toma
en memoria y usa el mismo POST limitado de activación que Flutter. Escanear o
previsualizar el enlace no consume el código. Nunca usar Host del solicitante
para construir enlaces de activación.
"""
from base64 import b64encode
from io import BytesIO
from urllib.parse import urlencode, urlsplit, urlunsplit

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.views.decorators.debug import sensitive_variables
import qrcode
from qrcode.image.pure import PyPNGImage


def activation_base_url():
    base = settings.ACCOUNT_ACTIVATION_URL
    if not isinstance(base, str) or len(base) > 256 or any(char.isspace() or ord(char) < 32 for char in base):
        raise ImproperlyConfigured("Configura una URL de activación válida.")
    try:
        parts = urlsplit(base)
        port = parts.port
    except ValueError as error:
        raise ImproperlyConfigured("Configura una URL de activación válida.") from error
    local = parts.scheme == "http" and parts.hostname in {"10.0.2.2", "127.0.0.1", "localhost"}
    university_loopback = getattr(settings, 'LOCAL_DEMO', False) and local and parts.hostname in {'127.0.0.1', 'localhost'}
    if (
        not parts.hostname or parts.username is not None or parts.password is not None
        or parts.path != "/activar/" or parts.query or parts.fragment
        or (parts.scheme != "https" and not ((settings.DEBUG and local) or university_loopback))
        or (port is not None and port < 1)
    ):
        raise ImproperlyConfigured("La activación requiere HTTPS; HTTP local solo está permitido en desarrollo.")
    return base, local


@sensitive_variables()
def build_activation_invitation(username, code):
    base, local = activation_base_url()
    parts = urlsplit(base)
    link = urlunsplit(parts._replace(fragment=urlencode({"v": "1", "u": username, "c": code})))
    image = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=6, border=4)
    image.add_data(link)
    image.make(fit=True)
    output = BytesIO()
    image.make_image(image_factory=PyPNGImage).save(output)
    return {"version": 1, "url": link, "qr_png": b64encode(output.getvalue()).decode("ascii"), "local_only": local}
