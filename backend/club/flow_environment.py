"""Server-selected environment; explicit $351 demo type or legacy allowlist."""
from uuid import UUID
from django.conf import settings
from .flow_client import FlowError


MAX_PRODUCTION_DEMO_CHARGES = 10


def production_charge_ids():
    """Keep the legacy single ID and accept up to ten distinct configured IDs."""
    try:
        single = settings.FLOW_PRODUCTION_CHARGE_ID.strip()
        multiple = settings.FLOW_PRODUCTION_CHARGE_IDS.strip()
        values = ([single] if single else []) + (multiple.split(',') if multiple else [])
        targets = {UUID(value.strip()) for value in values}
        if len(targets) > MAX_PRODUCTION_DEMO_CHARGES:
            raise ValueError('Too many demonstration charges')
        return targets
    except (ValueError, TypeError, AttributeError):
        raise FlowError('production_not_configured') from None


def creation_environment(kind, charge_id, *, correction_root_id=None, real_demo=False):
    # The persisted purpose is set by Administration, never by a payment request.
    # Keep its classification when payments are paused; never fall back to Sandbox.
    if kind == 'extraordinary' and real_demo:
        return 'production'
    targets = production_charge_ids()
    if kind != 'extraordinary' or not targets:
        return 'sandbox'
    try:
        selected = UUID(str(charge_id)) in targets or (
            correction_root_id is not None and UUID(str(correction_root_id)) in targets)
    except (ValueError, TypeError, AttributeError):
        raise FlowError('production_not_configured') from None
    return 'production' if selected else 'sandbox'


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


def checkout_policy(kind, charge_id, amount, *, correction_root_id=None, real_demo=False):
    try:
        environment = creation_environment(kind, charge_id, correction_root_id=correction_root_id, real_demo=real_demo)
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


def automatic_demo_available():
    """Configuration-only check; does not contact Flow or create an order."""
    if not settings.FLOW_ENABLED or settings.FLOW_ENVIRONMENT != 'sandbox':
        return False
    try:
        production_merchant(351)
        from .flow_client import FlowProductionClient
        FlowProductionClient.from_settings()
    except FlowError:
        return False
    return True
