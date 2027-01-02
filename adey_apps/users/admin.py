from django.contrib import admin
from django.core.exceptions import ValidationError
from django.forms import BaseInlineFormSet
from adey_apps.users.models import User, Plan, Subscription, SubscriptionOrder, TokenGenerationLog, Workspace, WorkspaceInvite, WorkspaceMember
# Register your models here.

@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ("email", "is_staff", "is_superuser")

@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    list_display = ("identifier", "name", "period", "price")


class WorkspaceMemberFormSet(BaseInlineFormSet):
    def add_fields(self, form, index):
        super().add_fields(form, index)
        # replacing someone is a delete plus an add, so the old member's open dashboard is closed
        if form.instance.pk:
            form.fields["user"].disabled = True

    def _admin_forms(self):
        return [f for f in self.forms if f.cleaned_data.get("is_admin") and not f.cleaned_data.get("DELETE")]

    def clean(self):
        super().clean()
        # Django skips constraints on the parent's key in inline rows
        if len(self._admin_forms()) > 1:
            raise ValidationError("A workspace has one admin.")

    def save_existing_objects(self, commit=True):
        # rows are saved oldest first, and the database refuses a new admin while the old one is still there
        kept = [f.instance.pk for f in self._admin_forms() if f.instance.pk]
        self.instance.workspacemember_set.filter(is_admin=True).exclude(pk__in=kept).update(is_admin=False)
        return super().save_existing_objects(commit)


class WorkspaceMemberInline(admin.TabularInline):
    model = WorkspaceMember
    formset = WorkspaceMemberFormSet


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


@admin.register(WorkspaceInvite)
class WorkspaceInviteAdmin(admin.ModelAdmin):
    list_display = ("workspace", "email", "can_chat", "can_manage_bots", "created")


@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("workspace", "plan", "status", "end_at")


@admin.register(SubscriptionOrder)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = ("order_id", "workspace", "verified", "canceled")


@admin.register(TokenGenerationLog)
class TokenGenerationLogAdmin(admin.ModelAdmin):
    list_display = ("token_type", "ip_address")