"""Run with verify-adey scripts on PYTHONPATH, before auth_reset.py and with --bot after bots_create.py."""

import sys
from fnmatch import fnmatchcase
from pathlib import Path

from pw import API, WEB, api_get, api_login, expect, login, proof, run


PICTURE = Path(__file__).parents[1] / "public/adey_logo.png"


def retry_failed_save(page, out, button, endpoint, method, picture=False):
    url = f"{API}/api/v1/rag/chat/{endpoint}"
    page.route(url, lambda route: route.abort("connectionfailed"), times=1)
    button.click()
    dialog = page.get_by_role("dialog")
    expect(dialog.get_by_role("alert")).to_contain_text("Check your connection")
    expect(button).to_be_enabled()
    proof(page, out, "failed-save")
    if picture:
        dialog.locator("#file-input").set_input_files(PICTURE)
        expect(dialog.get_by_role("alert")).to_have_count(0)
        expect(button).to_be_enabled()
    with page.expect_response(lambda r: r.url == url and r.request.method == method) as saved:
        button.click()
    assert saved.value.ok
    expect(dialog).to_be_hidden()


def test_new_account(page, out):
    proof(page, out, "overview")
    for title in ("Integrations", "Documentation", "Sales Bots"):
        expect(page.get_by_text(title, exact=True)).to_have_count(0)
    page.get_by_role("button", name="reset@adey.test").click()
    expect(page.get_by_role("menuitem", name="Account settings")).to_have_count(0)
    page.keyboard.press("Escape")
    page.get_by_role("link", name="Create your first bot").click()
    expect(page.get_by_text("No bots yet")).to_be_visible(timeout=30000)
    page.get_by_role("link", name="Messages", exact=True).click()
    expect(page.get_by_text("No messages yet")).to_be_visible(timeout=30000)
    page.get_by_role("link", name="Create your first bot").click()
    page.goto(WEB + "/dashboard/bots/missing-bot")
    expect(page.locator("main [role=alert]")).to_contain_text("bot")
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("button", name="Toggle Sidebar").click()
    page.get_by_role("link", name="Bots", exact=True).click()
    expect(page.get_by_text("No bots yet")).to_be_visible()
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name="Create Bot").first.click()
    dialog = page.get_by_role("dialog")
    dialog.locator("#botName").fill("Test bot")
    dialog.locator("#assistantName").fill("Test assistant")
    submit = dialog.get_by_role("button", name="Create Bot")
    expect(dialog).to_contain_text("Business Name (required)")
    expect(submit).to_be_disabled()
    dialog.locator("#businessName").fill("Test business")
    expect(submit).to_be_disabled()
    dialog.locator("#description").fill("Sells coffee.")
    expect(submit).to_be_enabled()
    retry_failed_save(page, out, submit, "", "POST", picture=True)
    page.reload()
    expect(page.get_by_text("Test assistant", exact=True)).to_be_visible()


def test_install(page, out):
    page.get_by_role("link", name="Bots", exact=True).click()
    dialog = page.get_by_role("dialog")
    page.get_by_text("Selam", exact=True).first.click()
    expect(page.get_by_role("button", name="Edit Bot")).to_be_visible(timeout=30000)
    detail = page.url
    page.goto(detail + "/widget")
    expect(page).to_have_url(detail)
    proof(page, out, "installation")
    expect(page.get_by_text("Scheduler", exact=True)).to_have_count(0)
    expect(page.get_by_text("Coming Soon")).to_have_count(0)
    site = page.get_by_text("https://example.com/", exact=True)
    if not site.count():
        expect(page.get_by_text("No websites added yet", exact=False)).to_be_visible()
    expect(page.locator("body")).to_contain_text("Publish")
    page.context.grant_permissions(["clipboard-read", "clipboard-write"])
    buttons = page.get_by_role("button", name="Copy", exact=True)
    expect(buttons).to_have_count(3)
    for count, tag in enumerate(["adey_chat_id", "index.css", "index.js"], 1):
        buttons.first.click()
        expect(page.get_by_role("button", name="Copied")).to_have_count(count)
        assert tag in page.evaluate("navigator.clipboard.readText()")
    page.get_by_role("button", name="Edit Bot").click()
    page.locator("#urls").fill("invalid")
    expect(dialog.get_by_role("alert")).to_contain_text("https://example.com/")
    update = page.get_by_role("button", name="Update Bot")
    expect(update).to_be_disabled()
    page.locator("#urls").fill("https://example.com")
    slug = detail.rsplit("/", 1)[-1]
    retry_failed_save(page, out, update, f"{slug}/", "PATCH")
    page.reload()
    expect(site).to_be_visible()
    expect(page.get_by_text("https://example.com/*", exact=True)).to_be_visible()
    saved = api_get(f"rag/chats/{slug}/", api_login())["allowed_urls"]
    assert "https://example.com/" in saved
    for path in ("/about/", "/?utm_source=x"):
        assert any(fnmatchcase("https://example.com" + path, rule) for rule in saved)
    proof(page, out, "saved-site")

    edit = page.get_by_role("button", name="Edit Bot")
    edit.click()
    urls = page.locator("#urls")
    expect(urls).to_have_value("https://example.com/, https://example.com/*")
    urls.fill(urls.input_value() + ", https://example.com/help/")
    update.click()
    expect(dialog).to_be_hidden()
    page.reload()
    edit.click()
    page.locator("#description").fill("Updated business description.")
    expect(update).to_be_enabled()
    update.click()
    expect(dialog).to_be_hidden()
    page.reload()
    expect(site).to_be_visible()
    expect(page.get_by_text("https://example.com/*", exact=True)).to_be_visible()
    expect(page.get_by_text("https://example.com/help/", exact=True)).to_be_visible()
    expect(page.get_by_text("Updated business description.", exact=True)).to_be_visible()


if __name__ == "__main__":
    test = test_install if "--bot" in sys.argv else test_new_account
    with run(test.__name__) as (page, out):
        login(page, email="verify@adey.test" if test is test_install else "reset@adey.test")
        test(page, out)
