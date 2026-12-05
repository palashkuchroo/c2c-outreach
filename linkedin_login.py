"""
linkedin_login.py
Opens a headful browser so the operator can log in to LinkedIn once (spec 7.1).
When the home feed's global navigation shows, the cookies + local storage are saved to
session.json and the browser closes. Later scrapes run headless from that file.

Credentials from .env are typed into the form when present. Security prompts
(CAPTCHA, 2FA code, "tap Yes in the app") are completed by the operator in the window.
"""
import os

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

from db import SESSION_FILE, log

load_dotenv()

LOGIN_URL = "https://www.linkedin.com/login"
FEED_URL = "https://www.linkedin.com/feed/"
NAV_JS = """() => location.pathname.startsWith('/feed') &&
  !!document.querySelector('#global-nav, nav.global-nav, header nav, nav[aria-label], header a[href*="/feed"]')"""


def browser_channel():
    """Playwright Chromium by default. BROWSER_CHANNEL=chrome uses installed Google Chrome."""
    ch = os.getenv("BROWSER_CHANNEL", "").strip()
    return ch or None


def session_is_valid(headless=True, timeout_ms=30000):
    """Opens the feed with session.json and reports whether LinkedIn still accepts it."""
    if not os.path.exists(SESSION_FILE):
        return False
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless, channel=browser_channel())
        try:
            ctx = browser.new_context(storage_state=SESSION_FILE)
            page = ctx.new_page()
            page.goto(FEED_URL, wait_until="domcontentloaded", timeout=timeout_ms)
            try:
                page.wait_for_function(NAV_JS, timeout=15000)
                return True
            except PWTimeout:
                return False
        finally:
            browser.close()


def login(wait_minutes=15):
    """Headful login. Returns True when session.json was written."""
    email = os.getenv("LINKEDIN_EMAIL", "").strip()
    password = os.getenv("LINKEDIN_PASSWORD", "").strip()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, channel=browser_channel())
        try:
            kwargs = {"viewport": {"width": 1280, "height": 900}}
            if os.path.exists(SESSION_FILE):
                kwargs["storage_state"] = SESSION_FILE
            ctx = browser.new_context(**kwargs)
            page = ctx.new_page()
            page.goto(FEED_URL, wait_until="domcontentloaded")
            try:
                page.wait_for_function(NAV_JS, timeout=8000)
                log("Login", "Existing session is still valid.")
            except PWTimeout:
                page.goto(LOGIN_URL, wait_until="domcontentloaded")
                if email and password and page.locator("#username").count():
                    page.fill("#username", email)
                    page.fill("#password", password)
                    page.click("button[type='submit']")
                    log("Login", "Credentials filled from .env.")
                else:
                    log("Login", "Enter your LinkedIn credentials in the browser window.")
                log("Login", f"Complete any security check in the window. Waiting up to {wait_minutes} min...")
                try:
                    page.wait_for_function(NAV_JS, timeout=wait_minutes * 60 * 1000, polling=1000)
                except PWTimeout:
                    log("Login", "[red]Login was not completed in time. Nothing saved.[/red]")
                    return False
            ctx.storage_state(path=SESSION_FILE)
            log("Login", f"[green]Session saved to {os.path.basename(SESSION_FILE)}[/green]")
            return True
        finally:
            browser.close()


if __name__ == "__main__":
    login()
