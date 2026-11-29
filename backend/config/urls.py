"""
URL configuration for config project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from club.student_account_views import StudentAccountView, StudentPortalView
from accounts.views import LoginView, LogoutView, RoleAssignmentView, UserListView, AccountAccessView
from accounts.pending_registration_views import ActivationCodeReissueView, PendingAccountRegistrationView
from accounts.activation_views import AccountActivationView
from accounts.recovery_views import PasswordRecoveryView, RecoveryIssueView
from accounts.device_views import DeviceChallengeView, DeviceConfirmView, DeviceDisableView
from accounts.contact_views import GuardianContactView
from accounts.activation_page import activation_page
from config.health import health
from club.monthly_job import MonthlyJobView
from club.flow_recheck_job import FlowRecheckJobView
from club.notice_push_job import NoticePushJobView
from club.notice_read_views import NoticeUnreadView, NoticeReadView, NoticeOpenView
from club.charge_cancellations import ChargeCancellationView
from club.payment_refunds import PaymentRefundView
from club.flow_excess import ExcessCaseView, ExcessReviewView, ExcessRefundView
from club.charge_corrections import ChargeCorrectionView
from club.flow_views import FlowConnectionCheckView, FlowProductionConnectionCheckView
from club.bank_transfer_views import BankTransferCreateView, BankTransferDetailView
from club.payment_history_views import PaymentHistoryListView, PaymentHistoryDetailView
from club.flow_order_views import (FlowOrderCreateView,FlowOrderDetailView,FlowOrderVerifyView,FlowOrderListView,FlowConfirmationView,flow_return)

from club.guardianship_views import (
    CreateGuardianshipView,
    PrimaryGuardianshipView,
    RevokeGuardianshipView,
    UpdateGuardianshipView,
)
from club.teaching_assignment_views import (
    CreateTeachingAssignmentView,
    RevokeTeachingAssignmentView,
)
from club.student_registration_views import StudentRegistrationView
from club.student_history_views import StudentHistoryView
from club.group_period_views import StudentGroupPeriodsView
from club.training_session_views import TrainingSessionListView, TrainingSessionDetailView, TrainingSessionCancelView
from club.attendance_views import AttendanceView, AttendanceCorrectionView, AttendanceHistoryView
from club.evaluation_views import EvaluationListView, EvaluationDetailView, EvaluationCorrectionView, EvaluationHistoryView
from club.category_progress_views import CategoryProgressView
from club.student_progress_views import StudentProgressView
from club.absence_notice_views import AbsenceNoticeListView
from club.tariff_views import TariffListView, TariffOptionsView, TariffTargetView, TariffHistoryView
from club.monthly_charge_views import MonthlyChargeListView, MonthlyChargeOptionsView, MonthlyChargePreviewView, MonthlyChargeIssueView
from club.extraordinary_charge_views import ExtraordinaryChargeListView, EntrySuggestionView
from club.student_category_views import StudentInitialCategoryView
from club.student_withdrawal_views import StudentWithdrawalView
from club.student_reentry_views import StudentReentryView
from club.views import StudentDetailView, StudentListView
from club.notice_views import NoticeListView, NoticeDetailView, NoticeOptionsView, NoticeWithdrawView

urlpatterns = [
    path('api/alumna/mi-informacion/', StudentPortalView.as_view(), name='api-own-student-information'),
    path('api/alumnas/<int:student_id>/cuenta/', StudentAccountView.as_view(), name='api-student-account'),
    path('api/accounts/<int:user_id>/contacto/', GuardianContactView.as_view(), name='api-guardian-contact'),
    path('api/jobs/notificaciones/', NoticePushJobView.as_view(), name='api-notice-push-job'),
    path('api/auth/recover/',PasswordRecoveryView.as_view(),name='api-password-recovery'),
    path('api/accounts/<int:user_id>/recovery/',RecoveryIssueView.as_view(),name='api-recovery-issue'),
    path('api/cobros/<str:kind>/<uuid:charge_id>/anular/', ChargeCancellationView.as_view(), name='api-charge-cancel'),
    path('api/cobros/<str:kind>/<uuid:charge_id>/corregir/', ChargeCorrectionView.as_view(), name='api-charge-correct'),
    path('api/jobs/flow-reconsulta/',FlowRecheckJobView.as_view(),name='api-flow-recheck-job'),
    path('api/pagos/historial/',PaymentHistoryListView.as_view(),name='api-payment-history'),
    path('api/pagos/flow/<uuid:order_id>/devoluciones/',PaymentRefundView.as_view(),name='api-payment-refunds'),
    path('api/pagos/flow/<uuid:order_id>/conciliacion/',ExcessCaseView.as_view(),name='api-flow-excess-case'),
    path('api/pagos/flow/<uuid:order_id>/conciliacion/revisiones/',ExcessReviewView.as_view(),name='api-flow-excess-review'),
    path('api/pagos/flow/<uuid:order_id>/conciliacion/devoluciones/',ExcessRefundView.as_view(),name='api-flow-excess-refund'),
    path('api/pagos/historial/<str:source>/<uuid:payment_id>/',PaymentHistoryDetailView.as_view(),name='api-payment-history-detail'),
    path('api/cobros/<str:kind>/<uuid:charge_id>/transferencia/',BankTransferCreateView.as_view(),name='api-bank-transfer-create'),
    path('api/pagos/transferencias/<uuid:transfer_id>/',BankTransferDetailView.as_view(),name='api-bank-transfer-detail'),
    path('api/cobros/<str:kind>/<uuid:charge_id>/orden-flow/',FlowOrderCreateView.as_view(),name='api-flow-order-create'),
    path('api/pagos/flow/ordenes/<uuid:order_id>/',FlowOrderDetailView.as_view(),name='api-flow-order-detail'),
    path('api/pagos/flow/ordenes/',FlowOrderListView.as_view(),name='api-flow-order-list'),
    path('api/pagos/flow/ordenes/<uuid:order_id>/consultar/',FlowOrderVerifyView.as_view(),name='api-flow-order-verify'),
    path('api/pagos/flow/confirmacion/<uuid:order_id>/',FlowConfirmationView.as_view(),name='api-flow-confirmation'),
    path('pagos/flow/retorno/',flow_return,name='flow-return'),
    path('api/pagos/flow/comprobar/', FlowConnectionCheckView.as_view(), name='api-flow-connection-check'),
    path('api/pagos/flow/produccion/comprobar/', FlowProductionConnectionCheckView.as_view(), name='api-flow-production-check'),
    path('api/jobs/mensualidades/', MonthlyJobView.as_view(), name='api-monthly-job'),
    path('api/alumnas/<int:student_id>/cobros-extraordinarios/sugerencia/',EntrySuggestionView.as_view(),name='api-entry-charge-suggestion'),
    path('api/cobros-extraordinarios/',ExtraordinaryChargeListView.as_view(),name='api-extraordinary-charges'),
    path('api/mensualidades/', MonthlyChargeListView.as_view(), name='api-monthly-charges'),
    path('api/mensualidades/opciones/', MonthlyChargeOptionsView.as_view(), name='api-monthly-charge-options'),
    path('api/alumnas/<int:student_id>/mensualidades/vista-previa/', MonthlyChargePreviewView.as_view(), name='api-monthly-charge-preview'),
    path('api/alumnas/<int:student_id>/mensualidades/emitir/', MonthlyChargeIssueView.as_view(), name='api-monthly-charge-issue'),
    path("api/tarifas/", TariffListView.as_view(), name="api-tariffs"),
    path("api/tarifas/opciones/", TariffOptionsView.as_view(), name="api-tariff-options"),
    path("api/tarifas/destino/<str:kind>/<int:target_id>/", TariffTargetView.as_view(), name="api-tariff-target"),
    path("api/tarifas/<uuid:tariff_id>/historial/", TariffHistoryView.as_view(), name="api-tariff-history"),
    path("api/ausencias/", AbsenceNoticeListView.as_view(), name="api-absence-notices"),
    path("api/alumnas/<int:student_id>/progreso/", StudentProgressView.as_view(), name="api-student-progress"),
    path("api/alumnas/<int:student_id>/categoria/", CategoryProgressView.as_view(), name="api-student-category-progress"),
    path("api/alumnas/<int:student_id>/evaluaciones/", EvaluationListView.as_view(), name="api-student-evaluations"),
    path("api/evaluaciones/<uuid:evaluation_id>/", EvaluationDetailView.as_view(), name="api-evaluation-detail"),
    path("api/evaluaciones/<uuid:evaluation_id>/corregir/", EvaluationCorrectionView.as_view(), name="api-evaluation-correction"),
    path("api/evaluaciones/<uuid:evaluation_id>/historial/", EvaluationHistoryView.as_view(), name="api-evaluation-history"),
    path("api/entrenamientos/<uuid:session_id>/asistencia/", AttendanceView.as_view(), name="api-session-attendance"),
    path("api/asistencias/<uuid:record_id>/corregir/", AttendanceCorrectionView.as_view(), name="api-attendance-correction"),
    path("api/asistencias/<uuid:record_id>/historial/", AttendanceHistoryView.as_view(), name="api-attendance-history"),
    path("api/entrenamientos/", TrainingSessionListView.as_view(), name="api-training-sessions"),
    path("api/entrenamientos/<uuid:session_id>/", TrainingSessionDetailView.as_view(), name="api-training-session"),
    path("api/entrenamientos/<uuid:session_id>/cancelar/", TrainingSessionCancelView.as_view(), name="api-training-session-cancel"),
    path("api/avisos/", NoticeListView.as_view(), name="api-notices"),
    path('api/avisos/no-leidos/', NoticeUnreadView.as_view(), name='api-unread-notices'),
    path('api/avisos/notificaciones/<uuid:delivery_id>/', NoticeOpenView.as_view(), name='api-notification-notice'),
    path('api/avisos/<uuid:notice_id>/leer/', NoticeReadView.as_view(), name='api-read-notice'),
    path("api/avisos/opciones/", NoticeOptionsView.as_view(), name="api-notice-options"),
    path("api/avisos/<uuid:notice_id>/retirar/", NoticeWithdrawView.as_view(), name="api-notice-withdraw"),
    path("api/avisos/<uuid:notice_id>/", NoticeDetailView.as_view(), name="api-notice-detail"),
    path("healthz/", health, name="health"),
    path("activar/", activation_page, name="account-activation-page"),
    path("api/auth/activate/", AccountActivationView.as_view(), name="api-account-activate"),
    path("api/accounts/registro-pendiente/", PendingAccountRegistrationView.as_view(), name="api-pending-account-registration"),
    path("api/accounts/registro/", PendingAccountRegistrationView.as_view(), name="api-account-registration"),
    path("api/accounts/<int:user_id>/codigo-activacion/", ActivationCodeReissueView.as_view(), name="api-account-activation-code"),
    path("api/alumnas/<int:student_id>/historial/", StudentHistoryView.as_view(), name="api-student-history"),
    path("api/alumnas/<int:student_id>/periodos-grupo/", StudentGroupPeriodsView.as_view(), name="api-student-group-periods"),
    path("api/alumnas/<int:student_id>/categoria-inicial/", StudentInitialCategoryView.as_view(), name="api-student-initial-category"),
    path("api/alumnas/<int:student_id>/retirar/", StudentWithdrawalView.as_view(), name="api-student-withdrawal"),
    path("api/alumnas/<int:student_id>/reingreso/", StudentReentryView.as_view(), name="api-student-reentry"),
    path("api/alumnas/registro/", StudentRegistrationView.as_view(), name="api-student-registration"),
    path("api/accounts/<int:user_id>/access/", AccountAccessView.as_view(), name="api-account-access"),
    path("api/accounts/", UserListView.as_view(), name="api-accounts"),
    path(
        "api/alumnas/<int:student_id>/tutela-principal/",
        PrimaryGuardianshipView.as_view(),
        name="api-primary-guardianship",
    ),
    path(
        "api/asignaciones-docentes/",
        CreateTeachingAssignmentView.as_view(),
        name="api-teaching-assignment-create",
    ),
    path(
        "api/asignaciones-docentes/<int:assignment_id>/revocar/",
        RevokeTeachingAssignmentView.as_view(),
        name="api-teaching-assignment-revoke",
    ),
    path("api/tutelas/", CreateGuardianshipView.as_view(), name="api-guardianship-create"),
    path(
        "api/tutelas/<int:guardianship_id>/",
        UpdateGuardianshipView.as_view(),
        name="api-guardianship-update",
    ),
    path(
        "api/tutelas/<int:guardianship_id>/revocar/",
        RevokeGuardianshipView.as_view(),
        name="api-guardianship-revoke",
    ),
    path("api/alumnas/", StudentListView.as_view(), name="api-student-list"),
    path("api/alumnas/<int:student_id>/", StudentDetailView.as_view(), name="api-student-detail"),
    path('admin/', admin.site.urls),
    path("api/auth/login/", LoginView.as_view(), name="api-login"),
    path("api/auth/logout/", LogoutView.as_view(), name="api-logout"),
    path('api/notifications/device/challenge/', DeviceChallengeView.as_view(), name='api-device-challenge'),
    path('api/notifications/device/confirm/', DeviceConfirmView.as_view(), name='api-device-confirm'),
    path('api/notifications/device/disable/', DeviceDisableView.as_view(), name='api-device-disable'),
    path("api/accounts/<int:user_id>/role/", RoleAssignmentView.as_view(), name="api-account-role"),
]
