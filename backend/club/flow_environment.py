"""Server-selected environment; production is one explicitly named demo charge."""
from uuid import UUID
from django.conf import settings
from .flow_client import FlowError


def creation_environment(kind, charge_id):
    configured = settings.FLOW_PRODUCTION_CHARGE_ID
    if not configured:
        return 'sandbox'
    try:
        target = UUID(str(configured))
    except (ValueError, TypeError, AttributeError):
        raise FlowError('production_not_configured') from None
    return 'production' if kind == 'extraordinary' and str(charge_id) == str(target) else 'sandbox'


def production_merchant(amount):
    if not settings.FLOW_PRODUCTION_ENABLED:
        raise FlowError('production_disabled')
    try:
        expected = int(settings.FLOW_PRODUCTION_DEMO_AMOUNT)
    except (ValueError, TypeError):
        raise FlowError('production_not_configured') from None
    name = settings.FLOW_PRODUCTION_MERCHANT_NAME
    if (not 351 <= expected <= 1000 or amount != expected or not isinstance(name, str)
            or not name.strip() or len(name) > 150 or any(ord(c) < 32 for c in name)):
        raise FlowError('production_demo_scope')
    return name.strip()


def checkout_policy(kind, charge_id, amount):
    try:
        environment = creation_environment(kind, charge_id)
    except FlowError:
        return {'flow_environment':'sandbox','flow_merchant_name':'Flow Sandbox','flow_creation_enabled':False}
    enabled = settings.FLOW_ENABLED and settings.FLOW_ENVIRONMENT == 'sandbox'
    merchant = 'Flow Sandbox'
    if environment == 'production':
        merchant = ''
        try:
            merchant = production_merchant(amount)
            from .flow_client import FlowProductionClient
            FlowProductionClient.from_settings()
        except FlowError:
            enabled = False
    return {'flow_environment': environment, 'flow_merchant_name': merchant,
            'flow_creation_enabled': bool(enabled)}
