"""Observe final denials outside view transactions, without changing the response."""
import logging
from uuid import UUID, uuid4

from django.db import DatabaseError, transaction

from .security_models import AccessDenialEvent

logger = logging.getLogger('club.security_audit')
AUDITED_STATUSES = frozenset((401, 403, 404, 429))
METHODS = frozenset(('GET', 'HEAD', 'POST', 'PUT', 'PATCH', 'DELETE', 'OPTIONS', 'TRACE'))


class AccessDenialAuditMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        match = getattr(request, 'resolver_match', None)
        if response.status_code not in AUDITED_STATUSES or match is None:
            return response
        route = match.route or ''
        is_api = route.startswith('api/')
        is_admin = match.app_name == 'admin'
        if not (is_api or is_admin):
            return response

        # This private marker is set only after JWT, session and subject validation.
        # Neither unverified claims nor client-supplied identity headers are used.
        actor_id = getattr(request, '_verified_security_actor_id', None) if is_api else None
        if is_admin:
            user = getattr(request, 'user', None)
            if user is not None and user.is_authenticated:
                actor_id = user.pk
        refs = {key: str(value) for key, value in match.kwargs.items()
                if isinstance(value, UUID) or type(value) is int}
        event_id = uuid4()
        try:
            # A savepoint also protects callers/tests that have an outer transaction.
            with transaction.atomic():
                AccessDenialEvent.objects.create(id=event_id, actor_id=actor_id,
                    status=response.status_code,
                    method=request.method if request.method in METHODS else 'OTHER',
                    endpoint=match.view_name[:120], route=route[:200], resource_refs=refs)
        except DatabaseError:
            # Failures must remain denied. Never log SQL, exception text, URL,
            # query parameters, request bodies, Authorization or cookies here.
            logger.error('access_denial_audit_unavailable event=%s status=%s',
                         event_id, response.status_code)
        return response
