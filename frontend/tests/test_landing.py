"""Run against verify-adey with WEB_URL and API_URL from its env command."""

import json
import os
import re
from decimal import Decimal
from urllib.request import urlopen


def page_text(path):
    with urlopen(os.environ["WEB_URL"] + path, timeout=60) as response:
        html = response.read().decode().replace("<!-- -->", "")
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
    assert "per assistant" not in text
    assert "upgrade" not in text.lower()


def test_public_claims():
    home = page_text("/")
    assert "take over" in home.lower()
    for page in (home, page_text("/features")):
        for claim in (
            "Track an order",
            "Talk to a person",
            "Book a repair",
            "Asked 6 times",
            "offers a person",
            "Every answer links",
            "Paste two lines",
            "Appointment Scheduler",
            "Auto-escalates",
            "API Retriever",
        ):
            assert claim not in page, claim


if __name__ == "__main__":
    test_signup_plan()
    test_public_claims()
