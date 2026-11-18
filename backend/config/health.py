from django.http import JsonResponse
from django.views.decorators.http import require_GET


@require_GET
def health(request):
    # Liveness only: do not expose configuration or keep Neon's compute awake
    # by querying the DB on every health check. DB readiness is tested separately.
    response = JsonResponse({"status": "ok"})
    response["Cache-Control"] = "no-store"
    return response
