from django.contrib import admin
from adey_apps.users.models import User, Plan, Subscription, SubscriptionOrder, TokenGenerationLog, Workspace, WorkspaceMember
# Register your models here.

@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("email", "is_staff", "is_superuser")

@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ("identifier", "name", "period", "price")


class WorkspaceMemberInline(admin.TabularInline):
    model = WorkspaceMember


class SubscriptionInline(admin.StackedInline):
    model = Subscription
    exclude = ("user",)
    # the dashboard needs a plan
    min_num = 1
    validate_min = True


@admin.register(Workspace)
class WorkspaceAdmin(admin.ModelAdmin):
    list_display = ("name", "identifier")
    inlines = (WorkspaceMemberInline, SubscriptionInline)


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("workspace", "plan", "status", "end_at")


@admin.register(SubscriptionOrder)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("order_id", "workspace", "verified", "canceled")


@admin.register(TokenGenerationLog)
class TokenGenerationLogAdmin(admin.ModelAdmin):
    list_display = ("token_type", "ip_address")