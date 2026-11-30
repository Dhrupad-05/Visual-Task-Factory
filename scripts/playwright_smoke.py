"""Playwright smoke test and screenshot capture across all 9 frontend pages."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import httpx
from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
SCREENSHOT_DIR = REPO_ROOT / "docs" / "screenshots"

PAGES = [
    ("overview", "Multimodal chart failures"),
    ("explorer", "Task Explorer"),
    ("scorer", "Live Scorer"),
    ("results", "Evaluation Results"),
    ("failures", "Failure Lab"),
    ("pairs", "Minimal Pairs"),
    ("impact", "Decision Impact"),
    ("validation", "Validation & Quality Gates"),
    ("about", "About Visual Task Factory"),
]


def main() -> None:
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
    npm = shutil.which("npm") or "npm"
    env = dict(os.environ, VTF_API_PORT="8001")
    api = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "vtf.api:app", "--host", "127.0.0.1", "--port", "8001"],
        cwd=str(REPO_ROOT / "backend"),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    web = subprocess.Popen(
        [npm, "run", "dev", "--", "--host", "127.0.0.1", "--port", "5173"],
        cwd=str(REPO_ROOT / "frontend"),
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    console_errors: list[str] = []
    page_errors: list[str] = []

    try:
        for _ in range(40):
            try:
                r1 = httpx.get("http://127.0.0.1:8001/api/health", timeout=2.0)
                r2 = httpx.get("http://127.0.0.1:5173/", timeout=2.0)
                if r1.status_code == 200 and r2.status_code == 200:
                    break
            except Exception:
                time.sleep(0.5)
        else:
            raise RuntimeError("API or Vite server failed to start")

        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.on(
                "console",
                lambda msg: console_errors.append(f"{msg.type}: {msg.text}")
                if msg.type == "error"
                else None,
            )
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))

            for page_id, expected_text in PAGES:
                page.goto(f"http://127.0.0.1:5173/?page={page_id}", wait_until="networkidle")
                page.get_by_text(expected_text, exact=False).first.wait_for(timeout=10000)

                # Exercise interactive states on key pages before screenshotting.
                if page_id == "scorer":
                    page.get_by_role("button", name="Try Correct Answer").click()
                    page.get_by_text("VERDICT: CORRECT").wait_for(timeout=5000)
                elif page_id == "explorer":
                    first_card = page.locator("[data-testid='task-card']").first
                    first_card.wait_for(timeout=5000)
                    first_card.click()
                    page.get_by_role("dialog").wait_for(timeout=5000)
                    page.screenshot(path=str(SCREENSHOT_DIR / f"{page_id}_drawer.png"), full_page=False)
                    page.get_by_role("button", name="Close detail drawer").click()

                page.wait_for_timeout(300)
                page.screenshot(path=str(SCREENSHOT_DIR / f"{page_id}.png"), full_page=True)
                print(f"Verified & captured: {page_id}")

            # Verify Live Scorer separates right from wrong on the same task.
            page.goto("http://127.0.0.1:5173/?page=scorer", wait_until="networkidle")
            trap_btn = page.locator("button:has-text('Try Trap')").first
            if trap_btn.count() > 0:
                trap_btn.click()
                page.get_by_text("VERDICT: WRONG").wait_for(timeout=5000)
                print("Verified Live Scorer trap separation: VERDICT: WRONG")

            # Verify 360px mobile responsiveness on Overview.
            page.set_viewport_size({"width": 360, "height": 800})
            page.goto("http://127.0.0.1:5173/?page=overview", wait_until="networkidle")
            page.get_by_text("Multimodal chart failures").wait_for(timeout=5000)

            browser.close()

        if console_errors or page_errors:
            raise RuntimeError(f"Browser errors detected: console={console_errors} page={page_errors}")
        print("All 9 pages passed Playwright smoke checks with 0 console/page errors.")
    finally:
        api.terminate()
        web.terminate()
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(api.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(web.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


if __name__ == "__main__":
    main()
