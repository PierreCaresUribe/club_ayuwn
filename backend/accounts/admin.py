from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import AccessDenialEvent, User, UserRole

admin.site.register(User, UserAdmin)


@admin.register(AccessDenialEvent)
class AccessDenialEventAdmin(admin.ModelAdmin):
    list_display = ('occurred_at', 'actor', 'status', 'method', 'endpoint')
    list_filter = ('status', 'method')
    search_fields = ('actor__username', 'endpoint')
    readonly_fields = ('id', 'occurred_at', 'actor', 'status', 'method', 'endpoint', 'route', 'resource_refs')
    actions = None

    def has_module_permission(self, request):
        return bool(request.user.is_active and request.user.is_staff
                    and request.user.role == UserRole.SUPER_ADMIN)

    def has_view_permission(self, request, obj=None):
        return self.has_module_permission(request)

    def get_queryset(self, request):
        rows = super().get_queryset(request).select_related('actor')
        return rows if self.has_view_permission(request) else rows.none()

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
