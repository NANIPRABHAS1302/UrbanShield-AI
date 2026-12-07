"""Automated Playwright screenshot capture for UrbanShield-National visual results.

Boots the local FastAPI application on an ephemeral localhost port, renders key
pages in high-DPI headless Chromium, waits for Leaflet tiles/H3 overlays and live
API telemetry to settle, and writes PNG outputs into ``assets/results/``.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from playwright.sync_api import Page, sync_playwright

REPO_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = REPO_ROOT / "assets" / "results"
MIN_PNG_BYTES = 20_000


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def wait_for_health(
    base_url: str,
    proc: subprocess.Popen[bytes],
    err_log_path: Path,
    timeout_sec: float = 25.0,
) -> None:
    deadline = time.monotonic() + timeout_sec
    last_info: str = "no response"
    with httpx.Client(timeout=2.0, trust_env=False) as client:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                stderr = err_log_path.read_text(encoding="utf-8", errors="replace") if err_log_path.exists() else ""
                raise RuntimeError(f"Uvicorn exited early (code {proc.returncode}): {stderr}")
            try:
                resp = client.get(f"{base_url}/api/health")
                if resp.status_code == 200:
                    return
                last_info = f"HTTP {resp.status_code}: {resp.text[:120]}"
            except Exception as exc:
                last_info = repr(exc)
            time.sleep(0.3)
    raise RuntimeError(f"Timed out waiting for {base_url}/api/health ({last_info})")


def wait_for_leaflet_ready(page: Page, map_selector: str, wait_ms: int = 2200) -> None:
    page.wait_for_selector(map_selector, state="visible", timeout=15_000)
    try:
        page.wait_for_load_state("networkidle", timeout=12_000)
    except Exception:
        pass
    # Wait briefly for tile fade-in and canvas/SVG vector overlays
    page.wait_for_timeout(wait_ms)


def set_theme_and_place(page: Page, theme: str, state_iso: str = "", place_slug: str = "") -> None:
    page.add_init_script(
        f"""
        localStorage.setItem("theme", {theme!r});
        if ({state_iso!r}) localStorage.setItem("urbanshield_state", {state_iso!r});
        if ({place_slug!r}) localStorage.setItem("urbanshield_place", {place_slug!r});
        """
    )


def capture_all(base_url: str) -> list[Path]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    captured: list[Path] = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)

        # 1. Dashboard Dark Mode — Bengaluru H3 6-Zone Overlay
        ctx1 = browser.new_context(
            viewport={"width": 1440, "height": 960},
            device_scale_factor=2,
            color_scheme="dark",
        )
        page1 = ctx1.new_page()
        set_theme_and_place(page1, "dark", "IN-KA", "bengaluru")
        page1.goto(f"{base_url}/pages/dashboard.html", wait_until="domcontentloaded")
        page1.wait_for_selector("#indiaStateSelect option", state="attached", timeout=15_000)
        page1.select_option("#indiaStateSelect", "IN-KA")
        page1.select_option("#indiaPlaceSelect", "bengaluru")
        page1.wait_for_function(
            "() => document.querySelectorAll('#safetyMap path.leaflet-interactive').length >= 100",
            timeout=15_000,
        )
        wait_for_leaflet_ready(page1, "#safetyMap", wait_ms=2600)
        out1 = RESULTS_DIR / "01_dashboard_dark.png"
        page1.screenshot(path=str(out1), full_page=True)
        captured.append(out1)
        ctx1.close()

        # 2. Dashboard Light Mode — All-India Switcher on Hyderabad
        ctx2 = browser.new_context(
            viewport={"width": 1440, "height": 960},
            device_scale_factor=2,
            color_scheme="light",
        )
        page2 = ctx2.new_page()
        set_theme_and_place(page2, "light", "IN-TG", "hyderabad")
        page2.goto(f"{base_url}/pages/dashboard.html", wait_until="domcontentloaded")
        page2.wait_for_selector("#indiaStateSelect option", state="attached", timeout=15_000)
        page2.select_option("#indiaStateSelect", "IN-TG")
        page2.select_option("#indiaPlaceSelect", "hyderabad")
        page2.wait_for_function(
            "() => document.querySelectorAll('#safetyMap path.leaflet-interactive').length >= 100",
            timeout=15_000,
        )
        wait_for_leaflet_ready(page2, "#safetyMap", wait_ms=2600)
        out2 = RESULTS_DIR / "02_dashboard_light.png"
        page2.screenshot(path=str(out2), full_page=True)
        captured.append(out2)
        ctx2.close()

        # 3. Route Analysis + Probabilistic P50/P90 Fleet Breakdown
        ctx3 = browser.new_context(
            viewport={"width": 1440, "height": 1120},
            device_scale_factor=2,
            color_scheme="dark",
        )
        page3 = ctx3.new_page()
        set_theme_and_place(page3, "dark")
        page3.goto(f"{base_url}/pages/route_analysis.html", wait_until="domcontentloaded")
        page3.wait_for_selector("#fleetComparisonTable tbody tr", timeout=15_000)
        page3.select_option("#fleetProfileSelect", "ambulance")
        page3.wait_for_timeout(900)
        wait_for_leaflet_ready(page3, "#routeMap", wait_ms=2400)
        out3 = RESULTS_DIR / "03_route_analysis_fleet.png"
        page3.screenshot(path=str(out3), full_page=True)
        captured.append(out3)
        ctx3.close()

        # 4. Live System Architecture Telemetry Page
        ctx4 = browser.new_context(
            viewport={"width": 1440, "height": 1080},
            device_scale_factor=2,
            color_scheme="dark",
        )
        page4 = ctx4.new_page()
        set_theme_and_place(page4, "dark")
        page4.goto(f"{base_url}/pages/live_architecture.html", wait_until="domcontentloaded")
        page4.wait_for_selector("#archLayersList .list-item", timeout=15_000)
        page4.wait_for_selector("#archSvgViewer", state="visible", timeout=15_000)
        page4.wait_for_timeout(1200)
        out4 = RESULTS_DIR / "04_live_architecture.png"
        page4.screenshot(path=str(out4), full_page=True)
        captured.append(out4)
        ctx4.close()

        # 5. Guardian Circle & SOS Control Hub
        ctx5 = browser.new_context(
            viewport={"width": 1440, "height": 1020},
            device_scale_factor=2,
            color_scheme="dark",
        )
        page5 = ctx5.new_page()
        set_theme_and_place(page5, "dark")
        page5.goto(f"{base_url}/pages/guardian_dashboard.html", wait_until="domcontentloaded")
        page5.wait_for_selector("#guardianMap", state="visible", timeout=15_000)
        page5.click("#btnRunHaversineCheck")
        page5.wait_for_selector("#circleDeviationResult .list-item", timeout=10_000)
        wait_for_leaflet_ready(page5, "#guardianMap", wait_ms=2200)
        out5 = RESULTS_DIR / "05_guardian_sos.png"
        page5.screenshot(path=str(out5), full_page=False)
        captured.append(out5)
        ctx5.close()

        browser.close()

    return captured


def main() -> int:
    port = find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT)

    with tempfile.TemporaryDirectory() as tmpdir:
        err_log_path = Path(tmpdir) / "uvicorn_capture.log"
        with err_log_path.open("wb") as err_file:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "backend.app:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--log-level",
                    "warning",
                ],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=err_file,
            )

            try:
                wait_for_health(base_url, proc, err_log_path)
                files = capture_all(base_url)
                for path in files:
                    size = path.stat().st_size
                    header = path.read_bytes()[:8]
                    if header != b"\x89PNG\r\n\x1a\n":
                        raise RuntimeError(f"Invalid PNG header in {path}")
                    if size < MIN_PNG_BYTES:
                        raise RuntimeError(f"Captured PNG too small ({size} bytes): {path}")
                    print(f"CAPTURED {path.relative_to(REPO_ROOT)} ({size:,} bytes)")
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
