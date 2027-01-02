from django.urls import path

from rest_framework import routers
from rest_framework_simplejwt.views import TokenRefreshView
from adey_apps.users.views import ( 
    AdTokenObtainPairView,
    SignUpView, 
    GoogleLogin, 
    PlanViewSet, 
    SubscriptionApiView, 
    EmailVerificationRequestView,
    EmailVerificationView,
    PasswordResetView,
    PasswordResetConfirmView,
    UserDetailView,
    WorkspaceView,
    MemberViewSet,
    InviteViewSet,
    InviteView,
)


router = routers.DefaultRouter()

urlpatterns = [
    path("auth/login", AdTokenObtainPairView.as_view(), name="user_login"),
    path("auth/social/google", GoogleLogin.as_view(), name="google_login"),
    path("auth/signup", SignUpView.as_view(), name="user_signup"),
    path("auth/email/verification", EmailVerificationRequestView.as_view(), name="email_verification_request"),
    path("auth/email/verify/<token>", EmailVerificationView.as_view(), name="verify_email"),
    path("auth/password/reset", PasswordResetView.as_view(), name="password_reset_request"),
    path("auth/password/reset/<token>", PasswordResetConfirmView.as_view(), name="reset_password"),
    path("token/refresh/", TokenRefreshView.as_view(), name="token_refresh"),
    path("user/me", UserDetailView.as_view(), name="user_detail"),
    path("workspace", WorkspaceView.as_view(), name="workspace"),
    path("invites/<uuid:identifier>", InviteView.as_view(), name="invite"),
    path("user/subscription", SubscriptionApiView.as_view(), name="user_subscription"),
]

router.register("plans", PlanViewSet, "plans")
router.register("workspace/members", MemberViewSet, "workspace-member")
router.register("workspace/invites", InviteViewSet, "workspace-invite")

urlpatterns += router.urls