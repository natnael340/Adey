"""Run against verify-adey with WEB_URL and API_URL from its env command."""

import json
import os
import re
from decimal import Decimal
from urllib.request import urlopen


def page_html(path):
    with urlopen(os.environ["WEB_URL"] + path, timeout=60) as response:
        return response.read().decode()


def page_text(path):
    html = page_html(path).replace("<!-- -->", "")
    html = re.sub(r"<script\b.*?</script>", "", html, flags=re.DOTALL)
    return " ".join(re.sub("<[^>]+>", " ", html).split())


def test_signup_plan():
    with urlopen(os.environ["API_URL"] + "/api/v1/plans/?period=yearly", timeout=10) as response:
        plans = json.load(response)
    if isinstance(plans, dict):
        plans = plans["results"]
    plan = next(p for p in plans if p["name"] == "Basic")
    text = page_text("/")
    price = format(Decimal(str(plan["price"])), ",.2f").rstrip("0").rstrip(".")
    assert f"Basic ${price} / year" in text
    assert f'{plan["max_request_per_month"]:,} incoming messages per calendar month' in text
    assert "saves new messages and hands the chat to your team" in text
    assert "per assistant" not in text
    assert "upgrade" not in text.lower()


def test_public_claims():
    home = page_text("/")
    assert "take over" in home.lower()
    assert "Allowed URLs" in home and "subdomains" in home
    assert "Waiting for a person" in home
    assert "someone will join" in home and "nobody is available" in home
    assert "clearly angry" in home and "twice in a row" in home
    for page in (home, page_text("/features")):
        assert "ask for a person" in page
        assert "email address or phone number" in page
        assert "email alert" in page and "take over" in page.lower()
        for claim in (
            "Track an order",
            "Book a repair",
            "Asked 6 times",
            "Every answer links",
            "Paste two lines",
            "Appointment Scheduler",
            "API Retriever",
        ):
            assert claim not in page, claim


def test_features_footer():
    footer = page_html("/features").split("<footer", 1)[1].split("</footer>", 1)[0]
    links = set(re.findall(r'href="([^"]+)"', footer))
    assert links == {"/features", "/#pricing", "/tos", "/privacy"}, links
    assert 'id="pricing"' in page_html("/")
    assert "<button" not in footer and "<input" not in footer


if __name__ == "__main__":
    test_features_footer()
    test_signup_plan()
    test_public_claims()
