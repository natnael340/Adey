import json
import time
from urllib.error import URLError

import jwt
import pytest
from allauth.socialaccount.models import SocialAccount, SocialApp
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.sites.models import Site
from jwt.algorithms import RSAAlgorithm

from adey_apps.users import google

URL = "/api/v1/auth/social/google"
KEY, OTHER_KEY = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in range(2))


@pytest.fixture(autouse=True)
def person(db, mocker, user_factory):
    app = SocialApp.objects.create(provider="google", name="Google", client_id="adey", secret="secret")
    app.sites.add(Site.objects.get_current())
    public_key = json.loads(RSAAlgorithm.to_jwk(KEY.public_key()))
    mocker.patch.object(google.google_keys, "fetch_data",
                        return_value={"keys": [public_key | {"kid": "1", "use": "sig"}]})
    user = user_factory()
    SocialAccount.objects.create(user=user, provider="google", uid="1")
    return user


def id_token(key=KEY, algorithm="RS256", **claims):
    now = int(time.time())
    return jwt.encode({
        "iss": "https://accounts.google.com", "aud": "adey", "sub": "1", "iat": now, "exp": now + 3600,
        "email": "google@example.com", "email_verified": True, **claims,
    }, key, algorithm, headers={"kid": "1"})


def sign_in(client, token):
    return client.post(URL, {"access_token": "a", "id_token": token})


def assert_refused(response):
    assert response.status_code == 400, response.content
    assert "Google sign-in failed. Try again." in response.content.decode()


def test_sign_in(client, person):
    response = sign_in(client, id_token(iat=int(time.time()) + 30))
    assert response.status_code == 200, response.content
    assert response.json()["user"]["email"] == person.email


@pytest.mark.parametrize("changes", [
    {"key": OTHER_KEY},
    {"key": None, "algorithm": "none"},
    {"key": "secret", "algorithm": "HS256"},
    {"aud": "another-app"},
    {"iss": "https://example.com"},
    {"exp": 1},
], ids=["another key", "no algorithm", "HS256", "audience", "issuer", "expired"])
def test_invalid_token_is_refused(client, changes):
    assert_refused(sign_in(client, id_token(**changes)))


def test_missing_token_is_refused(client):
    assert_refused(client.post(URL, {"access_token": "a"}))


@pytest.mark.parametrize("error", [URLError("down"), ConnectionResetError()], ids=["down", "dropped"])
def test_key_server_is_down(client, mocker, error):
    mocker.stopall()
    mocker.patch("urllib.request.urlopen", side_effect=error)
    assert_refused(sign_in(client, id_token()))
