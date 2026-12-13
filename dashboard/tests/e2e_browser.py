"""Browser walk-through of both pages, with screenshots.

    fraud-dashboard &                                        # live: http://localhost:8800
    python dashboard/tests/e2e_browser.py [OUT_DIR]

    python dashboard/scripts/build_static.py site            # static preview (GitHub Pages)
    python -m http.server 8801 -d site &
    python dashboard/tests/e2e_browser.py OUT_DIR --url http://127.0.0.1:8801 --static

Uses the installed Google Chrome through Playwright. Fails loudly if any step
doesn't show what a user should see, or if the browser logs an error.
"""

import argparse
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument("out", nargs="?", default="var/screenshots")
ap.add_argument("--url", default="http://127.0.0.1:8800")
ap.add_argument("--static", action="store_true", help="the target is the static preview")
args = ap.parse_args()
URL = args.url
OUT = Path(args.out)
OUT.mkdir(parents=True, exist_ok=True)


def shot(page, name, full=False):
    page.wait_for_timeout(450)  # let transitions settle
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)
    print("  saved", name)


with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: m.type == "error" and errors.append(m.text))

    print("decision page")
    page.goto(URL + "/#decision")
    expect(page.locator(".txn")).to_have_count(5)
    if args.static:
        expect(page.locator("#static-banner")).to_contain_text("Static preview")
    shot(page, "01-decision-home")

    page.click("[data-example=coffee]")
    expect(page.locator(".outcome.on")).to_have_text("Approved")
    expect(page.locator("#policy")).to_contain_text("No rule fired")

    page.click("[data-example=car]")
    expect(page.locator(".outcome.on")).to_have_text("Review")
    expect(page.locator(".check-row.fired")).to_have_count(1)
    expect(page.locator(".check-row.fired")).to_contain_text("Large transaction amount")
    expect(page.locator(".check-row.fired .cond.pass")).to_contain_text("saw 15,000")
    page.locator(".flow").scroll_into_view_if_needed()
    page.evaluate("window.scrollTo(0, document.querySelector('.flow').offsetTop - 20)")
    shot(page, "02-car-rules-and-checks")

    page.click("[data-example=far-away]")
    expect(page.locator(".outcome.on")).to_have_text("Decline")
    expect(page.locator("#reasons")).to_contain_text("sanctioned country")

    page.click("[data-example=new-account]")
    expect(page.locator(".outcome.on")).to_have_text("Review")
    expect(page.locator(".check-row.fired")).to_contain_text("New account, large transfer")
    page.locator("#result-card").scroll_into_view_if_needed()
    shot(page, "03-new-account-decision")
    page.click("[data-outcome=charged_back]")
    page.click("[data-label=fraud]")
    expect(page.locator(".tl")).to_have_count(3)
    page.locator("#story").scroll_into_view_if_needed()
    shot(page, "04-case-timeline")

    page.locator("#builder summary").click()
    page.locator("#amount").fill("90")
    page.select_option("#country", "KP")
    page.click("[data-how=shop]")
    page.locator("#builder").scroll_into_view_if_needed()
    shot(page, "05-custom-transaction")
    page.click("#check-own")
    expect(page.locator(".outcome.on")).to_have_text("Decline")
    expect(page.locator(".hist")).to_have_count(5)

    page.click("#try-broken")
    expect(page.locator("#broken-result")).to_contain_text("SANCTIONED_CUNTRY")
    expect(page.locator("#broken-result")).to_contain_text("v1")
    expect(page.locator("#rules tr")).to_have_count(7)
    page.locator("#rules-card").scroll_into_view_if_needed()
    shot(page, "06-rule-set-broken-upload")

    page.locator(".switch").click()
    expect(page.locator("#memory-help")).to_contain_text("Fallback policy active")
    expect(page.locator("#side-status")).to_contain_text("offline")
    page.click("[data-example=laptop]")
    expect(page.locator(".outcome.on")).to_have_text("Review")
    expect(page.locator(".badge-safe")).to_be_visible()
    expect(page.locator(".cond.nodata").first).to_be_visible()
    page.evaluate("window.scrollTo(0, document.querySelector('.flow').offsetTop - 20)")
    shot(page, "07-feature-store-offline")
    page.locator(".switch").click()
    expect(page.locator("#side-status")).to_contain_text("online")
    shot(page, "08-decision-full", full=True)

    print("generator page")
    page.click("[data-page=generator]")
    expect(page.locator(".trick")).to_have_count(4)
    shot(page, "09-generator-home")
    page.click("#make")
    expect(page.locator("#gen-kpis .kpi")).to_have_count(4, timeout=60000)
    expect(page.locator("#make")).to_have_text("Generate dataset", timeout=60000)
    shot(page, "10-generator-dataset")
    page.locator("#suspects-card").scroll_into_view_if_needed()
    expect(page.locator(".suspect").first).to_be_visible()
    shot(page, "11-fan-in")
    page.locator(".suspect.sudden").first.click()
    expect(page.locator(".detail .headline")).to_contain_text("distinct payers")
    shot(page, "12-fan-in-detail")
    page.click("#send")
    expect(page.locator(".catch")).to_contain_text("Fraud caught", timeout=60000)
    page.locator("#send-card").scroll_into_view_if_needed()
    shot(page, "13-replay")
    page.check("#only-bad")
    page.click("#send")
    expect(page.locator(".catch")).to_contain_text("of 364", timeout=60000)
    shot(page, "14-replay-fraud-only")
    shot(page, "15-generator-full", full=True)

    print("phone width")
    phone = browser.new_page(viewport={"width": 390, "height": 844})
    phone.on("pageerror", lambda e: errors.append(str(e)))
    phone.goto(URL + "/#decision")
    phone.click("[data-example=car]")
    expect(phone.locator(".outcome.on")).to_be_visible()
    shot(phone, "16-phone-decision")

    browser.close()
    if errors:
        raise SystemExit("browser errors:\n" + "\n".join(errors))
    print("all steps passed")
