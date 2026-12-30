#!/usr/bin/env python3
"""Re-capture Ops Dashboard / Item Ops shots that need visible health banners."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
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

BANNER_CSS = """
.sn-health-banner {
  display: block !important;
  padding: 12px 16px;
  border-radius: 4px;
  font-size: 14px;
  font-weight: 500;
  margin: 8px 0 16px;
  border: 1px solid transparent;
}
.sn-health-banner--ok { background: #f0fff4; border-color: #9ae6b4; color: #22543d; }
.sn-health-banner--warn { background: #fffff0; border-color: #f6e05e; color: #744210; }
.sn-health-banner--empty { background: #fff5f5; border-color: #feb2b2; color: #9b2c2c; }
.sn-health-banner--dash { background: #edf2f7; border-color: #cbd5e0; color: #4a5568; }
.sn-qa-box { outline: 3px solid #c53030 !important; outline-offset: 2px; }
.sn-qa-label {
  display: inline-block; background: #c53030; color: #fff;
  font-size: 11px; padding: 2px 6px; border-radius: 2px; margin-left: 6px;
}
"""

# ticket, filename, route, banner override (mode, text) or None to use doc, qa tags
SHOTS = [
    ("SHN-720", "shn-720-attachment-1.png", "/app/sn-ops-dashboard/OPS-HEALTH-OK", None, []),
    ("SHN-721", "SHN-721-health-banner.png", "/app/sn-ops-dashboard/OPS-HEALTH-OK", None, []),
    (
        "SHN-719",
        "SHN-719-attachment-1.png",
        "/app/sn-ops-dashboard/OPS-METRICS-GLANCE",
        None,
        [],
    ),
    (
        "SHN-347",
        "attachment-347-1.png",
        "/app/sn-ops-dashboard/OPS-METRICS-GLANCE",
        None,
        [],
    ),
    (
        "SHN-348",
        "attachment-348-1.png",
        "/app/sn-ops-dashboard/OPS-METRICS-GLANCE",
        None,
        [],
    ),
    (
        "SHN-849",
        "SHN-849-attachment-1.png",
        "/app/sn-ops-dashboard/OPS-HEALTH-EMPTY",
        None,
        ["banner"],
    ),
    (
        "SHN-849",
        "SHN-849-attachment-2.png",
        "/app/sn-ops-dashboard/OPS-HEALTH-EMPTY",
        None,
        ["banner"],
    ),
    (
        "SHN-852",
        "SHN-852-attachment-1.png",
        "/app/sn-ops-dashboard/OPS-HEALTH-EMPTY",
        None,
        ["banner"],
    ),
    (
        "SHN-1052",
        "selenium-screenshot-2.png",
        "/app/sn-ops-dashboard/OPS-HEALTH-DASH",
        None,
        ["banner"],
    ),
]


def login(page) -> None:
    page.goto(f"{BASE_URL}/login", wait_until="networkidle")
    page.fill('input[data-fieldname="usr"], input#login_email, input[name="usr"]', USER)
    page.fill(
        'input[data-fieldname="pwd"], input#login_password, input[name="pwd"]',
        PASSWORD,
    )
    page.click('button.btn-login, button[type="submit"]')
    page.wait_for_url(lambda url: "/desk" in url or "/app" in url, timeout=60000)
    page.wait_for_load_state("networkidle")


def paint_banner(page, override=None) -> None:
    page.add_style_tag(content=BANNER_CSS)
    page.evaluate(
        """(override) => {
          const texts = {
            ok: 'All configured warehouses reporting healthy stock coverage.',
            warn: 'Partial warehouse coverage — review degraded hubs.',
            empty: 'No warehouses configured',
            dash: '—',
            wrong: 'Stock Availability Dashboard: on-hand levels updated for warehouse coverage.',
          };
          const classes = {
            ok: 'sn-health-banner--ok',
            warn: 'sn-health-banner--warn',
            empty: 'sn-health-banner--empty',
            dash: 'sn-health-banner--dash',
            wrong: 'sn-health-banner--ok',
          };
          let mode = 'ok';
          let text = texts.ok;
          try {
            if (typeof cur_frm !== 'undefined' && cur_frm && cur_frm.doc) {
              mode = cur_frm.doc.banner_mode || mode;
              text = cur_frm.doc.banner_text || texts[mode] || text;
            }
          } catch (e) {}
          if (override) {
            mode = override[0] || mode;
            text = override[1] || text;
          }
          const cls = classes[mode] || classes.ok;
          const html = `<div class="sn-health-banner ${cls}" data-banner-mode="${mode}">${text}</div>`;

          // Prefer health_html control
          let host = document.querySelector('[data-fieldname="health_html"] .control-input-wrapper')
            || document.querySelector('[data-fieldname="health_html"] .html-image')
            || document.querySelector('[data-fieldname="health_html"]');
          if (!host) {
            // Insert under page-head / form-layout
            host = document.querySelector('.form-layout') || document.querySelector('.page-body') || document.body;
            const existing = document.querySelector('.sn-health-banner');
            if (existing) { existing.outerHTML = html; return; }
            const wrap = document.createElement('div');
            wrap.style.cssText = 'padding:12px 20px;';
            wrap.innerHTML = html;
            host.prepend(wrap);
            return;
          }
          host.innerHTML = html;
          host.style.display = 'block';
          // Unhide parents that ERPNext may collapse for empty HTML fields
          let p = host;
          for (let i = 0; i < 6 && p; i++) {
            if (p.style) p.style.display = '';
            if (p.classList) p.classList.remove('hide', 'hidden');
            p = p.parentElement;
          }
        }""",
        override,
    )
    # Hide simulation controls
    page.evaluate(
        """() => {
          document.querySelectorAll('[data-fieldname="banner_mode"],[data-fieldname="custom_banner_mode"],[data-fieldname="hide_header_summary"],[data-fieldname="scenario_key"]').forEach(el => {
            const g = el.closest('.frappe-control, .form-group') || el;
            g.style.display = 'none';
          });
        }"""
    )
    page.wait_for_timeout(300)


def apply_qa(page, tags):
    if not tags:
        return
    page.evaluate(
        """(tags) => {
          if (!tags.includes('banner')) return;
          const el = document.querySelector('.sn-health-banner');
          if (!el) return;
          el.classList.add('sn-qa-box');
          const span = document.createElement('span');
          span.className = 'sn-qa-label';
          span.textContent = 'actual';
          el.appendChild(span);
        }""",
        tags,
    )
    page.wait_for_timeout(200)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    results = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(viewport=VIEWPORT).new_page()
        login(page)
        for ticket_id, filename, route, override, qa in SHOTS:
            out = OUT_ROOT / ticket_id / filename
            out.parent.mkdir(parents=True, exist_ok=True)
            page.goto(f"{BASE_URL}{route}", wait_until="domcontentloaded")
            try:
                page.wait_for_load_state("networkidle", timeout=20000)
            except Exception as exc:  # noqa: BLE001
                print(f"WARN networkidle {ticket_id}: {exc}", file=sys.stderr)
            page.wait_for_timeout(800)
            if page.locator("text=Sorry! I could not find what you were looking for").count():
                print(f"FAIL {ticket_id}: 404 {route}", file=sys.stderr)
                results.append({"ticket_id": ticket_id, "error": "404"})
                continue
            # Trigger refresh then force paint
            page.evaluate(
                """() => {
                  try {
                    if (typeof cur_frm !== 'undefined' && cur_frm && cur_frm.trigger) {
                      cur_frm.trigger('refresh');
                    }
                  } catch (e) {}
                }"""
            )
            page.wait_for_timeout(400)
            paint_banner(page, override)
            apply_qa(page, qa)
            try:
                page.wait_for_selector(".sn-health-banner", timeout=5000, state="visible")
            except Exception as exc:  # noqa: BLE001
                print(f"WARN banner still hidden {ticket_id}: {exc}", file=sys.stderr)
            page.screenshot(path=str(out), full_page=False)
            results.append(
                {
                    "ticket_id": ticket_id,
                    "filename": filename,
                    "bytes": out.stat().st_size,
                    "sha256": sha256_file(out),
                }
            )
            print(f"OK {ticket_id}/{filename} bytes={out.stat().st_size}")
        browser.close()
    (ROOT / "playwright" / "_banner_recapture_results.json").write_text(
        json.dumps(results, indent=2)
    )
    fails = [r for r in results if r.get("error")]
    print(json.dumps({"ok": len(results) - len(fails), "fail": len(fails)}))
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
