import logging
from http.client import HTTPException

import jwt
from allauth.socialaccount.providers.google.views import GoogleOAuth2Adapter
from allauth.socialaccount.providers.oauth2.client import OAuth2Error
from rest_framework.exceptions import ValidationError

logger = logging.getLogger(__name__)

google_keys = jwt.PyJWKClient("https://www.googleapis.com/oauth2/v3/certs", timeout=10)


class VerifiedGoogleAdapter(GoogleOAuth2Adapter):
    def complete_login(self, request, app, token, response, **kwargs):
        try:
            id_token = response.get("id_token")
            jwt.decode(
                id_token,
                google_keys.get_signing_key_from_jwt(id_token).key,
                algorithms=["RS256"],
                audience=app.client_id,
                issuer=self.id_token_issuer,
                # a clock slightly behind Google's must not block sign-in
                options={"verify_iat": False, "verify_nbf": False},
            )
            return super().complete_login(request, app, token, response, **kwargs)
        # PyJWKClient lets a dropped connection or a reply that isn't JSON through as the last three
        except (jwt.PyJWTError, OAuth2Error, OSError, HTTPException, ValueError) as error:
            logger.warning("Google sign-in failed: %r", error)
            raise ValidationError({"non_field_errors": ["Google sign-in failed. Try again."]}, code="google_failed")
