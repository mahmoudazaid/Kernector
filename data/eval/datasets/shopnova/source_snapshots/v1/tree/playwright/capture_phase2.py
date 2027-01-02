#!/usr/bin/env python3
"""Capture Phase-2 approval screenshots from running ShopNova ERPNext."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = json.loads((ROOT / "scenarios" / "phase2.json").read_text())
BASE_URL = os.environ.get("SHOPNOVA_URL", "http://127.0.0.1:8000")
USER = os.environ.get("SHOPNOVA_USER", "Administrator")
PASSWORD = os.environ.get("SHOPNOVA_PASSWORD", "admin")
OUT_ROOT = Path(
    os.environ.get(
        "SHOPNOVA_ATTACH_ROOT",
        "/Users/oie/development/Kernector/data/eval/spikes/599/attachments",
    )
)
VIEWPORT = {"width": 1440, "height": 900}


def login(page) -> None:
    page.goto(f"{BASE_URL}/login", wait_until="networkidle")
    page.fill('input[data-fieldname="usr"], input#login_email, input[name="usr"]', USER)
    page.fill(
        'input[data-fieldname="pwd"], input#login_password, input[name="pwd"]',
        PASSWORD,
    )
    page.click('button.btn-login, button[type="submit"]')
    # ERPNext v16 serves desk at /desk ( /app redirects ).
    page.wait_for_url(lambda url: "/desk" in url or "/app" in url, timeout=60000)
    page.wait_for_load_state("networkidle")
    if "setup-wizard" in page.url:
        # Wizard can flash briefly after login even when setup_complete=1.
        page.wait_for_timeout(2000)
        if "setup-wizard" in page.url:
            page.goto(f"{BASE_URL}/desk", wait_until="networkidle")
        if "setup-wizard" in page.url:
            raise RuntimeError(f"Setup wizard still active: {page.url}")


def open_first_list_doc(page) -> None:
    page.wait_for_selector(".list-row, .list-row-container", timeout=30000)
    page.locator(".list-row a, .list-row-container a").first.click()
    page.wait_for_load_state("networkidle")


def emphasize_blank_product(page) -> None:
    page.evaluate(
        """() => {
          document.body.classList.add('sn-qa-annotate');
          const rows = [...document.querySelectorAll('.list-row, .list-row-container')];
          for (const row of rows) {
            if ((row.textContent || '').includes('SKU-NOVA-BLANK')) {
              row.scrollIntoView({block: 'center'});
              row.style.outline = '2px solid #c53030';
              const cell = row.querySelector('.sn-item-cell--blank, .sn-blank-item-name');
              if (cell) {
                cell.style.border = '2px solid #c53030';
                cell.style.background = '#fff5f5';
              }
              break;
            }
          }
        }"""
    )
    page.wait_for_timeout(400)


def capture() -> list[dict]:
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport=VIEWPORT)
        page = context.new_page()
        login(page)
        for shot in SCENARIO["shots"]:
            route = shot["route"]
            page.goto(f"{BASE_URL}{route}", wait_until="networkidle")
            if shot.get("open_first"):
                open_first_list_doc(page)
            wait_for = shot.get("wait_for")
            if wait_for:
                try:
                    page.wait_for_selector(wait_for, timeout=45000)
                except Exception as exc:  # noqa: BLE001
                    print(f"WARN wait_for {wait_for}: {exc}", file=sys.stderr)
                    # Soft refresh once for async listview patches (SHN-185 counters).
                    if shot["ticket_id"] == "SHN-185":
                        page.reload(wait_until="networkidle")
                        try:
                            page.wait_for_selector(wait_for, timeout=30000)
                        except Exception as exc2:  # noqa: BLE001
                            print(f"WARN retry wait_for {wait_for}: {exc2}", file=sys.stderr)
            if shot.get("highlight_blank_product"):
                emphasize_blank_product(page)
            if shot["ticket_id"] == "SHN-563":
                page.evaluate(
                    """() => {
                      document.querySelectorAll('.section-head.collapsed, .collapsed').forEach(el => {
                        try { el.click(); } catch (e) {}
                      });
                    }"""
                )
            # Hide internal defect-simulation controls (retain actual defect UI).
            page.evaluate(
                """() => {
                  const hide = (sel) => document.querySelectorAll(sel).forEach(el => { el.style.display = 'none'; });
                  hide('[data-fieldname="hide_header_summary"]');
                  hide('[data-fieldname="custom_banner_mode"]');
                  hide('[data-fieldname="banner_mode"]');
                  hide('[data-fieldname="scenario_key"]');
                  document.querySelectorAll('.form-group, .frappe-control, .form-dashboard-section').forEach(el => {
                    const t = (el.textContent || '').toLowerCase();
                    if (t.includes('hide header summary') || t.includes('banner mode')
                        || t.includes('defect fixture') || t.includes('simulation')
                        || t.includes('scenario key')) {
                      el.style.display = 'none';
                    }
                  });
                }"""
            )
            page.wait_for_timeout(900)
            out_dir = OUT_ROOT / shot["ticket_id"]
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / shot["filename"]
            page.screenshot(path=str(out_path), full_page=False)
            results.append(
                {
                    "ticket_id": shot["ticket_id"],
                    "filename": shot["filename"],
                    "path": str(out_path),
                    "bytes": out_path.stat().st_size,
                    "source": "erpnext_shopnova_native_sre",
                    "route": route,
                }
            )
            print(f"OK {shot['ticket_id']} -> {out_path}")
        browser.close()
    return results


if __name__ == "__main__":
    rows = capture()
    print(json.dumps(rows, indent=2))
