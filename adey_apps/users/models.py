from typing import Optional
from uuid import uuid4

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.core.exceptions import ValidationError
from django.db import models

from adey_apps.adey_commons.models import BaseModel


# Create your models here.

def get_default_subscription():
    return Subscription.objects.first().pk


class UserManager(BaseUserManager["User"]):
    def create_user(self, email: str, password: Optional[str] = None) -> "User":
        if not email:
            raise ValidationError("Email can't be empty.")
        email = self.normalize_email(email)
        user = self.model(email=email)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: Optional[str] = None) -> "User":
        if not email:
            raise ValidationError("Email can't be empty.")

        email = self.normalize_email(email)
        user = self.model(email=email)
        user.is_superuser = True
        user.is_staff = True
        user.set_password(password)
        user.save(using=self._db)
        return user


class User(AbstractBaseUser, PermissionsMixin):
    identifier = models.UUIDField(
        "Identifier", unique=True, db_index=True, editable=False, default=uuid4
    )
    email = models.EmailField("Email", max_length=255, unique=True)
    is_verified = models.BooleanField("IsVerified", default=False)
    is_staff = models.BooleanField("IsStaff", default=False)
    is_superuser = models.BooleanField("IsSuperuser", default=False)
    dashboard_seen_at = models.DateTimeField("Dashboard seen at", null=True, blank=True)
    
    objects = UserManager()

    USERNAME_FIELD = "email"

    class Meta:
        verbose_name = "user"
        verbose_name_plural = "users"

    def __str__(self) -> str:
        return self.email



class Plan(BaseModel):
    YEARLY, MONTHLY = "yearly", "monthly"
    PERIOD_OPTIONS = ((YEARLY, YEARLY), (MONTHLY, MONTHLY))

    identifier = models.UUIDField(
        "Identifier", unique=True, db_index=True, editable=False, default=uuid4
    )
    name = models.CharField("Plan Name", max_length=256)
    period = models.CharField("Plan Period", choices=PERIOD_OPTIONS)
    max_chatbot = models.IntegerField()
    max_webapp_per_bot = models.IntegerField()
    max_request_per_month = models.IntegerField()
    max_user_session = models.IntegerField()
    price = models.DecimalField(decimal_places=2, max_digits=5)
    stripe_price_id = models.CharField("Stripe price id", max_length=256, blank=True, null=True)
    paypal_price_id = models.CharField("Paypal price id", max_length=256, blank=True, null=True)

    def __str__(self):
        return f"{self.name} - {self.period}"
    
    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("name", "period"), name="unique_together_name_period",
            )
        ]


class Workspace(BaseModel):
    identifier = models.UUIDField(
        "Identifier", unique=True, db_index=True, editable=False, default=uuid4
    )
    name = models.CharField(max_length=256, blank=True, default="")
    members = models.ManyToManyField(User, through="WorkspaceMember", related_name="workspaces")

    def __str__(self) -> str:
        return self.name or str(self.identifier)


class WorkspaceMember(BaseModel):
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    dashboard_seen_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("workspace", "user"), name="unique_together_workspace_and_user"
            )
        ]


class Subscription(BaseModel):
    CANCELED, ACTIVE = "canceled", "active"
    PLAN_OPTIONS = ((CANCELED, CANCELED), (ACTIVE, ACTIVE))

    workspace = models.OneToOneField(Workspace, related_name="subscription", on_delete=models.CASCADE)
    user = models.OneToOneField(User, related_name="subscription", on_delete=models.SET_NULL, null=True, blank=True)
    plan = models.ForeignKey(verbose_name="Plan", to=Plan, on_delete=models.CASCADE)
    end_at = models.DateTimeField(blank=True, null=True)
    usage_warning_key = models.CharField(max_length=32, default="", editable=False)
    limit_reached_key = models.CharField(max_length=32, default="", editable=False)
    status = models.CharField(max_length=8, choices=PLAN_OPTIONS, default=ACTIVE)
    paypal_order_id = models.CharField(max_length=256, blank=True, null=True)

    def __str__(self) -> str:
        return f"{self.workspace} : {self.plan}"


class SubscriptionOrder(BaseModel):
    order_id = models.CharField(max_length=256, unique=True)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE)
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    verified = models.BooleanField(default=False)
    canceled = models.BooleanField(default=False)


class TokenGenerationLog(BaseModel):
    EMAIL, PASSWORD = "email-verification", "password-reset"
    TOKEN_TYPE_OPTIONS = ((EMAIL, "email-verification",), (PASSWORD, "password-reset"),)

    ip_address = models.GenericIPAddressField()
    token_type = models.CharField(max_length=18, choices=TOKEN_TYPE_OPTIONS, default=EMAIL)

