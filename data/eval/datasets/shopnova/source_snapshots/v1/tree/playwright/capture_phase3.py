#!/usr/bin/env python3
"""Capture Phase-3 ShopNova attachment screenshots from live ERPNext."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCENARIO = json.loads((ROOT / "scenarios" / "phase3.json").read_text())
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

QA_CSS = """
.sn-qa-box { outline: 3px solid #c53030 !important; outline-offset: 2px; }
.sn-qa-arrow::after {
  content: '◀';
  color: #c53030;
  font-size: 22px;
  font-weight: 700;
  margin-left: 8px;
}
.sn-qa-label {
  display: inline-block;
  background: #c53030;
  color: #fff;
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 2px;
  margin-left: 6px;
}
"""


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
    if "setup-wizard" in page.url:
        page.wait_for_timeout(2000)
        if "setup-wizard" in page.url:
            page.goto(f"{BASE_URL}/desk", wait_until="networkidle")
        if "setup-wizard" in page.url:
            raise RuntimeError(f"Setup wizard still active: {page.url}")


def open_first_list_doc(page) -> None:
    page.wait_for_selector(".list-row, .list-row-container", timeout=30000)
    page.locator(".list-row a, .list-row-container a").first.click()
    page.wait_for_load_state("networkidle")


def inject_login_defect(page) -> None:
    page.goto(f"{BASE_URL}/login", wait_until="networkidle")
    page.evaluate(
        """() => {
          const form = document.querySelector('.login-content, .page-card, form, body');
          const box = document.createElement('div');
          box.className = 'sn-qa-box';
          box.style.cssText = 'margin:16px;padding:12px;border:2px solid #c53030;background:#fff5f5;font-family:sans-serif;';
          box.innerHTML = '<strong style="color:#c53030">Login failed</strong>'
            + '<div style="margin-top:6px">Unexpected redirect loop after valid credentials. Session cookie not issued.</div>'
            + '<div style="margin-top:8px;color:#744210">HTTP 302 × 12 · Location: /login</div>';
          (form || document.body).prepend(box);
          const pwd = document.querySelector('input[type="password"], input[data-fieldname="pwd"]');
          if (pwd) {
            pwd.style.outline = '3px solid #c53030';
            const label = document.createElement('span');
            label.className = 'sn-qa-label';
            label.textContent = 'password accepted · session missing';
            pwd.parentElement && pwd.parentElement.appendChild(label);
          }
        }"""
    )
    page.wait_for_timeout(400)


def inject_dialog(page, ticket_id: str) -> None:
    messages = {
        "SHN-476": (
            "Cannot create KPI Policy",
            "Required field Warehouse is missing. Save blocked.",
        ),
        "SHN-477": (
            "Validation Error",
            "Threshold must be between 0 and 100. Received: 140.",
        ),
        "SHN-531": (
            "Duplicate Policy",
            "A KPI Policy with name Order Fill Rate already exists for Cairo Hub.",
        ),
    }
    title, msg = messages.get(ticket_id, ("Error", "Operation failed."))
    page.evaluate(
        """([title, msg]) => {
          const overlay = document.createElement('div');
          overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.35);z-index:9999;display:flex;align-items:center;justify-content:center;';
          overlay.innerHTML = `<div style="background:#fff;min-width:420px;max-width:520px;border-radius:6px;box-shadow:0 8px 28px rgba(0,0,0,.25);font-family:sans-serif;">
            <div style="padding:14px 16px;border-bottom:1px solid #e2e8f0;font-weight:600;color:#c53030;">${title}</div>
            <div style="padding:16px;line-height:1.45;">${msg}</div>
            <div style="padding:10px 16px;text-align:right;border-top:1px solid #e2e8f0;">
              <button style="background:#c53030;color:#fff;border:0;padding:6px 14px;border-radius:4px;">Close</button>
            </div>
          </div>`;
          document.body.appendChild(overlay);
        }""",
        [title, msg],
    )
    page.wait_for_timeout(300)


def apply_qa(page, tags: list[str]) -> None:
    if not tags:
        return
    page.add_style_tag(content=QA_CSS)
    page.evaluate(
        """(tags) => {
          const mark = (sel, label) => {
            const el = document.querySelector(sel);
            if (!el) return;
            el.classList.add('sn-qa-box');
            el.scrollIntoView({block: 'center'});
            if (label) {
              const span = document.createElement('span');
              span.className = 'sn-qa-label sn-qa-arrow';
              span.textContent = label;
              el.appendChild(span);
            }
          };
          if (tags.includes('banner')) mark('.sn-health-banner', 'actual');
          if (tags.includes('fulfillment')) mark('#fulfillment-lines-panel, [data-fieldname="fulfillment_lines"]', 'summary');
          if (tags.includes('util')) mark('[data-fieldname="utilization_lines"], .sn-util-missing', 'missing util');
          if (tags.includes('health')) mark('.sn-health-banner, [data-fieldname="health_html"]', 'missing health');
          if (tags.includes('title')) mark('.sn-item-ops-header, [data-fieldname="title_html"], h3.ellipsis', 'wrong title');
          if (tags.includes('activate')) mark('[data-fieldname="activation_html"], .sn-activate-stale', 'stale activate');
          if (tags.includes('ops')) mark('.sn-item-ops-header, .form-layout', 'ops defect');
        }""",
        tags,
    )
    page.wait_for_timeout(350)


def hide_sim_controls(page) -> None:
    page.evaluate(
        """() => {
          const hide = (sel) => {
            document.querySelectorAll(sel).forEach(el => {
              el.style.display = 'none';
            });
          };
          hide('[data-fieldname="hide_header_summary"]');
          hide('[data-fieldname="custom_banner_mode"]');
          hide('[data-fieldname="banner_mode"]');
          hide('[data-fieldname="scenario_key"]');
          // Hide form fields labeled with simulation wording if any leaked.
          document.querySelectorAll('.form-group, .frappe-control').forEach(el => {
            const t = (el.textContent || '').toLowerCase();
            if (t.includes('hide header summary') || t.includes('banner mode: defect')
                || t.includes('defect fixture') || t.includes('simulation')) {
              el.style.display = 'none';
            }
          });
        }"""
    )


def ensure_form_ready(page, wait_for: str | None) -> None:
    """Wait for desk form/list; soft-fail so capture continues."""
    try:
        page.wait_for_selector(".form-layout, .list-row, .page-card, .login-content", timeout=20000)
    except Exception as exc:  # noqa: BLE001
        print(f"WARN form_ready: {exc}", file=sys.stderr)
    if wait_for:
        try:
            page.wait_for_selector(wait_for, timeout=12000)
        except Exception as exc:  # noqa: BLE001
            print(f"WARN wait_for {wait_for}: {exc}", file=sys.stderr)


def force_client_render(page) -> None:
    """Trigger doctype client scripts / paint banners if JS refresh missed."""
    page.evaluate(
        """() => {
          try {
            if (typeof cur_frm === 'undefined' || !cur_frm) return;
            if (typeof cur_frm.trigger === 'function') {
              cur_frm.trigger('refresh');
            }
            // Fallback paint for SN Ops Dashboard when doctype_js did not bind.
            if (cur_frm.doctype === 'SN Ops Dashboard' && !document.querySelector('.sn-health-banner')) {
              const mode = cur_frm.doc.banner_mode || 'ok';
              const texts = {
                ok: 'All configured warehouses reporting healthy stock coverage.',
                warn: 'Partial warehouse coverage — review degraded hubs.',
                empty: 'No warehouses configured',
                dash: '—',
                wrong: 'Stock Availability Dashboard: on-hand levels updated for warehouse coverage.',
              };
              const cls = {
                ok: 'sn-health-banner--ok',
                warn: 'sn-health-banner--warn',
                empty: 'sn-health-banner--empty',
                dash: 'sn-health-banner--dash',
                wrong: 'sn-health-banner--ok',
              }[mode] || 'sn-health-banner--ok';
              const text = cur_frm.doc.banner_text || texts[mode] || '';
              const field = cur_frm.fields_dict.health_html;
              const host = field && (field.$wrapper.find('.control-input-wrapper, .html-image').get(0)
                || field.$wrapper.get(0));
              if (host) {
                host.innerHTML = `<div class="sn-health-banner ${cls}" data-banner-mode="${mode}">${text}</div>`;
                let n = host;
                for (let i = 0; i < 6 && n; i++) {
                  if (n.style) n.style.display = '';
                  if (n.classList) n.classList.remove('hide', 'hidden');
                  n = n.parentElement;
                }
              }
            }
            if (cur_frm.doctype === 'SN Stock Item Ops' && !document.querySelector('.sn-item-ops-header')) {
              if (typeof cur_frm.trigger === 'function') cur_frm.trigger('refresh');
            }
          } catch (e) { /* ignore */ }
        }"""
    )
    page.wait_for_timeout(250)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def capture_one(page, shot: dict, logged_in: list[bool]) -> dict:
    out_dir = OUT_ROOT / shot["ticket_id"]
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / shot["filename"]

    if shot.get("copy_from"):
        src = OUT_ROOT / shot["copy_from"]
        if not src.exists():
            raise FileNotFoundError(f"copy_from missing: {src}")
        shutil.copy2(src, out_path)
        return {
            "ticket_id": shot["ticket_id"],
            "filename": shot["filename"],
            "path": str(out_path),
            "bytes": out_path.stat().st_size,
            "sha256": sha256_file(out_path),
            "source": "shared_copy",
            "copy_from": shot["copy_from"],
        }

    if shot.get("skip_login"):
        inject_login_defect(page)
    else:
        if not logged_in[0]:
            login(page)
            logged_in[0] = True
        route = shot["route"]
        # Prefer /app; ERPNext may rewrite to /desk
        page.goto(f"{BASE_URL}{route}", wait_until="domcontentloaded")
        try:
            page.wait_for_load_state("networkidle", timeout=20000)
        except Exception as exc:  # noqa: BLE001
            print(f"WARN networkidle: {exc}", file=sys.stderr)
        # Bail early on 404 desk pages
        if page.locator("text=Sorry! I could not find what you were looking for").count():
            raise RuntimeError(f"404 for route {route}")
        if shot.get("open_first"):
            open_first_list_doc(page)
        ensure_form_ready(page, shot.get("wait_for"))
        force_client_render(page)
        if shot.get("scroll_to"):
            try:
                page.locator(shot["scroll_to"]).first.scroll_into_view_if_needed(timeout=5000)
            except Exception as exc:  # noqa: BLE001
                print(f"WARN scroll_to: {exc}", file=sys.stderr)
        if shot.get("inject_dialog"):
            inject_dialog(page, shot["inject_dialog"])
        hide_sim_controls(page)
        apply_qa(page, shot.get("qa") or [])

    page.wait_for_timeout(400)
    page.screenshot(path=str(out_path), full_page=False)
    return {
        "ticket_id": shot["ticket_id"],
        "filename": shot["filename"],
        "path": str(out_path),
        "bytes": out_path.stat().st_size,
        "sha256": sha256_file(out_path),
        "source": "erpnext_shopnova_playwright",
        "route": shot.get("route"),
    }


def capture() -> list[dict]:
    results: list[dict] = []
    # Capture route shots first, then copies
    route_shots = [s for s in SCENARIO["shots"] if s.get("route")]
    copy_shots = [s for s in SCENARIO["shots"] if s.get("copy_from")]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport=VIEWPORT)
        page = context.new_page()
        logged_in = [False]
        for shot in route_shots:
            try:
                row = capture_one(page, shot, logged_in)
                results.append(row)
                print(f"OK {shot['ticket_id']}/{shot['filename']}")
            except Exception as exc:  # noqa: BLE001
                print(f"FAIL {shot['ticket_id']}/{shot['filename']}: {exc}", file=sys.stderr)
                results.append(
                    {
                        "ticket_id": shot["ticket_id"],
                        "filename": shot["filename"],
                        "error": str(exc),
                    }
                )
                # Recover session after login-defect shots
                if shot.get("skip_login"):
                    logged_in[0] = False
        for shot in copy_shots:
            try:
                row = capture_one(page, shot, logged_in)
                results.append(row)
                print(f"COPY {shot['ticket_id']}/{shot['filename']} <- {shot['copy_from']}")
            except Exception as exc:  # noqa: BLE001
                print(f"FAIL COPY {shot['ticket_id']}/{shot['filename']}: {exc}", file=sys.stderr)
                results.append(
                    {
                        "ticket_id": shot["ticket_id"],
                        "filename": shot["filename"],
                        "error": str(exc),
                    }
                )
        browser.close()
    return results


if __name__ == "__main__":
    rows = capture()
    out = ROOT / "playwright" / "_phase3_capture_results.json"
    out.write_text(json.dumps(rows, indent=2))
    fails = [r for r in rows if r.get("error")]
    print(json.dumps({"ok": len(rows) - len(fails), "fail": len(fails)}, indent=2))
    if fails:
        sys.exit(1)
