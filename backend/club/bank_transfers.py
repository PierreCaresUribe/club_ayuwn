"""Read-only compatibility for transfers recorded before app-only payments."""
from config.time_display import format_club_datetime


def transfer_data(row):
    credit = row.credit
    return {'id':str(row.pk), 'amount':row.amount, 'currency':'CLP',
        'reference':row.reference, 'received_on':row.received_on.isoformat(),
        'verified_at_display':format_club_datetime(row.verified_at),
        'verified_by_name':'Administración', 'verified_by_id':row.verified_by_id,
        'is_test':True, 'method':'bank_transfer',
        'kind':'monthly' if credit.monthly_charge_id else 'extraordinary',
        'charge_id':str(credit.monthly_charge_id or credit.extraordinary_charge_id)}
