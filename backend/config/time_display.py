from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone


def club_timezone():
    return ZoneInfo(settings.CLUB_TIME_ZONE)


def format_club_datetime(value):
    if value is None:
        return None
    local = timezone.localtime(value, club_timezone())
    return local.strftime("%d/%m/%Y %H:%M:%S")


def time_context(now=None):
    now = now if now is not None else timezone.now()
    local = timezone.localtime(now, club_timezone())
    return {
        "server_time": now.isoformat(),
        "server_time_local": local.replace(tzinfo=None).isoformat(),
        "time_zone": settings.CLUB_TIME_ZONE,
        "time_zone_label": settings.CLUB_TIME_ZONE_LABEL,
    }
