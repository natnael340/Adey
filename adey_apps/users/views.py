import logging

from datetime import datetime, timedelta

from django.db import transaction
from rest_framework import mixins, status
from rest_framework.generics import GenericAPIView, RetrieveAPIView, UpdateAPIView
from rest_framework.viewsets import GenericViewSet, ReadOnlyModelViewSet
from rest_framework.permissions import AllowAny, IsAuthenticated, IsAuthenticatedOrReadOnly
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView
from dj_rest_auth.registration.views import SocialLoginView
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Client
from django_filters import rest_framework as filters
from django.conf import settings
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from adey_apps.users.models import User, Plan, TokenGenerationLog, Workspace, WorkspaceMember
from adey_apps.users.serializers import AdTokenObtainPairSerializer, InviteSerializer, MemberSerializer, UserSerializer, PlanSerializer, SubscriptionSerializer, EmailVerificationSerializer, PasswordResetSerializer, UserReadSerializer, WorkspaceSerializer
from adey_apps.users.tasks import send_invite_email
from adey_apps.users.utils import AESCipher, send_email_verification_email, send_password_reset_email
from adey_apps.users.tokens import account_activation_token
from adey_apps.users.workspaces import (
    InviteGone, IsWorkspaceAdmin, accept_invite, create_workspace, open_invites, request_workspace
)


logger = logging.getLogger(__name__)


class AdTokenObtainPairView(TokenObtainPairView):
    serializer_class = AdTokenObtainPairSerializer


class SignUpView(GenericAPIView):
    serializer_class = UserSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.serializer_class(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = serializer.save()

        send_email_verification_email(user, request)

        return Response({"error": 0, "message": "Email Activation link is sent to your email."})


class EmailVerificationRequestView(GenericAPIView):
    serializer_class = EmailVerificationSerializer
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.serializer_class(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        ip_address = self.request.META.get('REMOTE_ADDR')

        try:
            user = User.objects.get(email=serializer.validated_data["email"])
            if user.is_verified:
                return Response({"error": 1, "message": "User already verified."})
        except User.DoesNotExist:
            logger.warning(f"IP: {ip_address}, Error: User with {serializer.validated_data['email']} doesn't exist.")
        else:
            recent_requests = TokenGenerationLog.objects.filter(
                ip_address=ip_address, created__gte=datetime.now() - timedelta(hours=1), token_type=TokenGenerationLog.EMAIL
            ).count()
            if recent_requests >= 3:
                return Response({"error": 1, "message": "Too many request. Please try again later."})
            
            send_email_verification_email(user, request)
            TokenGenerationLog.objects.create(ip_address=ip_address, token_type=TokenGenerationLog.EMAIL)

        return Response({
            "error": 0, 
            "message": "An activation link will be sent to your email shortly if you have an account with us."
        })


class EmailVerificationView(GenericAPIView):
    serializer_class = None
    permission_classes = [AllowAny]

    def get(self, request, token: str):
        token = token.replace("_", "/") 
        try:
            token_dec = AESCipher().decrypt(token)
        except Exception as e:
            logger.warning(e.__str__())
            return Response({"error": 1, "message": "Invalid token."}, status=status.HTTP_400_BAD_REQUEST)

        token, identifier = token_dec.split(":")
        user = User.objects.get(identifier=identifier)
        if not account_activation_token.check_token(user, token):
            return Response({"error": 1, "message": "Invalid or expired token."}, status=status.HTTP_400_BAD_REQUEST)
        
        user.is_verified = True
        user.save(update_fields=["is_verified"])

        return Response({
            "error": 0, 
            "message": "Your account has been successfully verified."
        })
    

class PasswordResetView(GenericAPIView):
    serializer_class = EmailVerificationSerializer
    permission_classes = [AllowAny]

    def post(self, request, *args, **kwargs):
        serializer = self.serializer_class(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        ip_address = self.request.META.get('REMOTE_ADDR')

        try:
            user = User.objects.get(email=serializer.validated_data["email"])
        except User.DoesNotExist:
            logger.warning(f"IP: {ip_address}, Error: User with {serializer.validated_data['email']} doesn't exist.")
        else:
            recent_requests = TokenGenerationLog.objects.filter(
                ip_address=ip_address, created__gte=datetime.now() - timedelta(hours=1), token_type=TokenGenerationLog.PASSWORD
            ).count()
            if recent_requests >= 3:
                return Response({"error": 1, "message": "Too many request. Please try again later."})
            
            send_password_reset_email(user, request)
            TokenGenerationLog.objects.create(ip_address=ip_address, token_type=TokenGenerationLog.PASSWORD)

        return Response({
            "error": 0, 
            "message": "A password reset link will be sent to your email shortly if you have an account with us."
        })


class PasswordResetConfirmView(GenericAPIView):
    serializer_class = PasswordResetSerializer
    permission_classes = [AllowAny]

    def post(self, request, token):
        token = token.replace("_", "/") 
        try:
            token_dec = AESCipher().decrypt(token)
        except Exception as e:
            logger.warning(e.__str__())
            return Response({"error": 1, "message": "Invalid token."}, status=status.HTTP_400_BAD_REQUEST)

        token, identifier = token_dec.split(":")
        user = User.objects.get(identifier=identifier)
        if not PasswordResetTokenGenerator().check_token(user, token):
            return Response({"error": 1, "message": "Invalid or expired token."}, status=status.HTTP_400_BAD_REQUEST)
        
        serializer = self.serializer_class(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(user=user)


        return Response({
            "error": 0, 
            "message": "A password reset successful."
        })

        
        

class GoogleLogin(SocialLoginView): 
    adapter_class = GoogleOAuth2Adapter
    callback_url = f"{'https' if settings.TLS_ENABLED else 'http'}://{settings.FRONTEND_DOMAIN}"
    client_class = OAuth2Client


class PlanViewSet(ReadOnlyModelViewSet):
    serializer_class = PlanSerializer
    permission_classes = (AllowAny,)
    filter_backends = (filters.DjangoFilterBackend,)
    filterset_fields = ('period',)
    queryset = Plan.objects.all().order_by("price")
    lookup_field = "identifier"
    lookup_url_kwarg = "identifier"

class SubscriptionApiView(RetrieveAPIView, GenericAPIView):
    permission_classes = (IsAuthenticated, IsWorkspaceAdmin)
    serializer_class = SubscriptionSerializer

    def get_object(self):
        return request_workspace(self.request).subscription
        

class UserDetailView(RetrieveAPIView, GenericAPIView):
    permission_classes = (IsAuthenticated,)
    serializer_class = UserReadSerializer

    def get_object(self):
        return self.request.user


class WorkspaceView(UpdateAPIView):
    permission_classes = (IsAuthenticated, IsWorkspaceAdmin)
    serializer_class = WorkspaceSerializer
    http_method_names = ["patch", "options"]

    def get_object(self):
        return request_workspace(self.request)


class MemberViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin, GenericViewSet):
    permission_classes = (IsAuthenticated, IsWorkspaceAdmin)
    serializer_class = MemberSerializer
    http_method_names = ["get", "patch", "delete"]

    def get_queryset(self):
        members = WorkspaceMember.objects.filter(
            workspace=request_workspace(self.request)
        ).select_related("user").order_by("id")
        if self.request.method == "GET":
            return members
        # locked, so saving a switch can't bring back someone removed meanwhile
        return members.filter(is_admin=False).select_for_update(of=("self",))

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @transaction.atomic
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    def perform_destroy(self, member):
        # locked, so two teams removing the same person can't both think the other still has them
        user = User.objects.select_for_update(no_key=True).get(pk=member.user_id)
        member.delete()
        if not user.workspacemember_set.exists():
            create_workspace(user)


class InviteViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin, GenericViewSet):
    permission_classes = (IsAuthenticated, IsWorkspaceAdmin)
    serializer_class = InviteSerializer
    http_method_names = ["get", "post", "delete"]
    lookup_field = "identifier"
    throttle_scope = "invite"

    def get_throttles(self):
        # the email carries a name the sender chose, so it must not become a way to send spam
        return [ScopedRateThrottle()] if self.request.method == "POST" else []

    def get_queryset(self):
        return open_invites().filter(workspace=request_workspace(self.request)).order_by("id")

    def perform_create(self, serializer):
        workspace = request_workspace(self.request)
        email = serializer.validated_data.get("email")
        with transaction.atomic():
            # inviting one address twice at once must still leave one invite
            Workspace.objects.select_for_update().get(pk=workspace.pk)
            if email:
                workspace.workspaceinvite_set.filter(email__iexact=email).delete()
            invite = serializer.save(workspace=workspace)
        if email:
            url = f"{'https' if settings.TLS_ENABLED else 'http'}://{settings.FRONTEND_DOMAIN}/invite/{invite.identifier}"
            try:
                send_invite_email.delay(email, url, workspace.name)
            except Exception:
                # the invite is saved, and the admin can still copy its link
                logger.exception("could not queue the email for invite %s", invite.pk)


class InviteView(APIView):
    permission_classes = (IsAuthenticatedOrReadOnly,)

    def get(self, request, identifier):
        invite = open_invites().filter(identifier=identifier).select_related("workspace").first()
        if invite is None:
            raise InviteGone()
        return Response({"workspace": invite.workspace.name})

    def post(self, request, identifier):
        return Response(WorkspaceSerializer(accept_invite(request.user, identifier)).data)
