"""Evidence rows are append-only for the application login, not the schema owner.

Mutable operational state (users, enrollments, marks, orders, delivery retries)
is deliberately separate from immutable evidence and command receipts.
"""

APPEND_ONLY_TABLES = (
    'accounts_accessdenialevent',
    'club_studentaccount',
    'accounts_rolechange', 'accounts_accountaccesschange', 'accounts_accountregistration',
    'accounts_recoveryevent', 'accounts_accountcontactchange',
    'club_studentregistration', 'club_studentchange', 'club_enrollmentchange',
    'club_reentryconfirmation', 'club_guardianshipchange', 'club_teachingassignmentchange',
    'club_trainingsessionchange', 'club_trainingsessioncommand', 'club_cancellationrecipient',
    'club_attendancesubmission', 'club_attendancechange', 'club_evaluationchange',
    'club_evaluationcommand', 'club_categorychangecommand',
    'club_absencenotice', 'club_absencenoticeevent', 'club_tariffchange',
    'club_monthlychargeevent', 'club_extraordinarychargeevent', 'club_floworderevent',
    'club_banktransfer', 'club_banktransferevent', 'club_paymentcredit',
    'club_chargecancellation', 'club_paymentrefund', 'club_paymentrefundevent', 'club_noticeread',
    'club_flowexcessreviewevent',
)

PERIOD_TABLE = 'club_studentgroupperiod'
PERIOD_CLOSE_COLUMNS = ('ends_at', 'closed_by_id', 'end_reason')
PERIOD_TRIGGER = 'club_group_period_close_only'
