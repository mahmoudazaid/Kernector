"""Standalone HTML renderer for the #733 comparative dashboard.

Server-renders every section into HTML. JavaScript is optional for navigation,
filtering, and selectors. Missing measurements render as N/A — never as zero.
JavaScript-disabled browsers keep every page visible with working anchors.
"""

from __future__ import annotations

import json
from html import escape
from typing import Any

SECTIONS: tuple[tuple[str, str], ...] = (
    ("sec-exec", "Executive summary and latest execution status"),
    ("sec-config", "Complete configuration comparison"),
    ("sec-datasets", "Dataset comparison"),
    ("sec-graphify-standalone", "Graphify standalone evaluation"),
    ("sec-graphify", "Graphify incremental value"),
    ("sec-graphify-rca", "Graphify root-cause analysis"),
    ("sec-oasdiff-standalone", "oasdiff standalone evaluation"),
    ("sec-openapi", "OpenAPI normalization results"),
    ("sec-oasdiff-class", "oasdiff classification results"),
    ("sec-oasdiff", "oasdiff incremental value"),
    ("sec-combined", "Combined Graphify and oasdiff evaluation"),
    ("sec-cite", "Citation grounding improvements"),
    ("sec-history", "Before-versus-after comparison"),
    ("sec-scenarios", "Scenario-level results"),
    ("sec-prf", "Precision, Recall, F1 and confidence intervals"),
    ("sec-cost", "Latency, cost and resource consumption"),
    ("sec-heatmap", "Competitor comparison F1–F13"),
    ("sec-saas", "SaaS and Open Source implications"),
    ("sec-arch", "Architecture decisions"),
    ("sec-blockers", "Remaining blockers and acceptance status"),
)
TABS: tuple[tuple[str, str], ...] = (
    ("overview", "Overview"),
    ("configurations", "Configurations"),
    ("graphify", "Graphify"),
    ("oasdiff", "oasdiff"),
    ("competitors", "Competitors"),
    ("datasets", "Datasets"),
    ("history", "History"),
    ("decision", "Decision"),
)
PAGE_SECTIONS: dict[str, tuple[str, ...]] = {
    "overview": ("sec-exec",),
    "configurations": ("sec-config", "sec-prf", "sec-cite", "sec-scenarios", "sec-cost"),
    "graphify": ("sec-graphify-standalone", "sec-graphify", "sec-graphify-rca"),
    "oasdiff": (
        "sec-oasdiff-standalone",
        "sec-openapi",
        "sec-oasdiff-class",
        "sec-oasdiff",
    ),
    "competitors": ("sec-heatmap", "sec-saas"),
    "datasets": ("sec-datasets",),
    "history": ("sec-history",),
    "decision": ("sec-arch", "sec-blockers", "sec-combined"),
}
SHORT_NAMES = {
    "A": "Kernector RAG",
    "B": "RAG + Graphify",
    "C": "Graphify-primary retrieval",
    "D": "Standalone oasdiff",
    "E": "RAG + oasdiff",
    "F": "Competitor baselines",
    "G": "External toolchain",
    "G+oasdiff": "External toolchain + oasdiff",
    "H1": "RAG + Graphify + oasdiff",
    "H2": "Graphify-primary + oasdiff",
}

_CSS = """
:root{--paper:#f4f7fa;--ink:#1b2430;--muted:#5b6775;--line:#d5dee8;--panel:#ffffff;
--teal:#0f6e6b;--ok:#1f8a4c;--bad:#b42318;--warn:#b45309;--info:#1d4ed8;--gray:#6b7280}
*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);
font:15px/1.55 "Segoe UI",Roboto,Helvetica,Arial,sans-serif}
header,main,footer,nav{padding:1rem 1.4rem}header{background:var(--panel);border-bottom:1px solid var(--line)}
h1{margin:0;font:1.45rem/1.2 Georgia,"Times New Roman",serif;color:var(--teal)}
.brand{display:flex;justify-content:space-between;gap:1rem;flex-wrap:wrap;align-items:flex-start}
.meta{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:.4rem .8rem;margin-top:.7rem}
.meta>div{min-width:0}.meta>div>div{overflow-wrap:anywhere;word-break:break-word}
a.kpi{color:inherit;text-decoration:none;display:block}
.sub,.note,.na,.idtag{color:var(--muted)}.na{font-style:italic}
nav{display:flex;gap:.45rem;flex-wrap:wrap;position:sticky;top:0;background:#eef3f7;border-bottom:1px solid var(--line);z-index:5}
nav a{color:var(--ink);text-decoration:none;font-size:.86rem;padding:.25rem .55rem;border-radius:999px;border:1px solid transparent}
nav a:hover,nav a:focus{border-color:var(--teal);color:var(--teal)}
.page{display:block}html.js .page{display:none}html.js .page.active{display:block}
section{margin:1.2rem 0}h2{font-size:1.08rem;border-left:3px solid var(--teal);padding-left:.55rem}
h3{font-size:.95rem;margin:.2rem 0 .4rem}
.panel,.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:.8rem 1rem;margin:.6rem 0}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:.6rem}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:.7rem .8rem}
.kpi strong{display:block;font-size:1.15rem;color:var(--info)}
.ok{color:var(--ok)}.bad{color:var(--bad)}.warn{color:var(--warn)}.info{color:var(--info)}.gray{color:var(--gray)}
.controls{display:flex;gap:.6rem;flex-wrap:wrap;margin:.4rem 0;align-items:end}
input,select,button{background:#fff;color:var(--ink);border:1px solid var(--line);border-radius:6px;padding:.35rem .55rem}
button{cursor:pointer}
table{border-collapse:collapse;width:100%;font-size:.8rem}th,td{border-bottom:1px solid var(--line);padding:.35rem .5rem;text-align:left;vertical-align:top}
.bars .row{display:grid;grid-template-columns:minmax(220px,34%) 1fr 5rem;gap:.4rem;align-items:center;margin:.25rem 0}
.track{background:#e6edf3;height:.8rem;border-radius:4px}.fill{background:var(--teal);height:100%}
.heat{overflow:auto;max-height:70vh}.heat table{min-width:1400px}
.heat th,.heat td{white-space:nowrap}.heat th:first-child,.heat td:first-child{position:sticky;left:0;background:var(--panel);z-index:2}
.heat thead th{position:sticky;top:0;background:#eef3f7;z-index:3}
.badge{border:1px solid currentColor;border-radius:999px;padding:.05rem .4rem;font-size:.68rem}
.measured{color:var(--ok)}.documented{color:var(--info)}
dl.glossary{display:grid;grid-template-columns:10rem 1fr;gap:.35rem .8rem;margin:0}
dl.glossary dt{font-weight:600}dl.glossary dd{margin:0;color:var(--muted)}
.kv td:first-child{width:28%;color:var(--muted)}
pre{white-space:pre-wrap;word-break:break-word;font-size:.82rem;color:var(--ink)}
.diagram{display:grid;grid-template-columns:1fr 1fr;gap:.8rem}
.diagram .box{border:1px dashed var(--teal);border-radius:10px;padding:.8rem;background:#f7fbfb}
.diagram .box.recommended{border-style:solid;background:#eef8f6}
.pager{display:flex;justify-content:space-between;gap:.6rem;margin:1rem 0}
@media(max-width:800px){.diagram{grid-template-columns:1fr}.bars .row{grid-template-columns:1fr}}
"""


def _json_payload(data: dict[str, Any]) -> str:
    """Serialize embedded dashboard data with script-safe escaping."""
    return json.dumps(data, ensure_ascii=False, sort_keys=True).replace("</", "<\\/")


def _na(value: Any, *, reason: str = "Measurement unavailable for this configuration.") -> str:
    if value is None or value == "":
        return f'<span class="na" title="{escape(reason)}">N/A</span>'
    return escape(str(value))


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _label(cfg: dict[str, Any]) -> str:
    ident = str(cfg.get("id") or "")
    short = SHORT_NAMES.get(ident)
    display = str(cfg.get("display_name") or cfg.get("name") or ident)
    if short and short not in display:
        return f"{display} ({short})"
    return display


def _list_field(value: Any) -> str:
    if isinstance(value, list):
        if not value:
            return '<p class="na">N/A — no items recorded.</p>'
        return "<ul>" + "".join(f"<li>{escape(str(v))}</li>" for v in value) + "</ul>"
    if value is None or value == "":
        return '<p class="na">N/A</p>'
    return f"<p>{escape(str(value))}</p>"


def _table(headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in rows
    )
    if not rows:
        body = (
            f'<tr><td colspan="{len(headers)}" class="na">'
            "N/A — no rows available for this table.</td></tr>"
        )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _bars(items: list[dict[str, Any]]) -> str:
    rows = []
    table_rows: list[list[str]] = []
    for item in items:
        label = escape(str(item.get("label") or ""))
        title = escape(str(item.get("title") or item.get("label") or ""))
        value = item.get("value")
        if not _is_num(value):
            rows.append(
                f'<div class="row" title="{title}"><span>{label}</span>'
                f'<span class="track"></span><span class="na">N/A</span></div>'
            )
            table_rows.append([label, "N/A"])
            continue
        numeric = float(value)
        width = max(2, min(100, round(numeric * 100 if numeric <= 1 else numeric)))
        rows.append(
            f'<div class="row" title="{title}"><span>{label}</span>'
            f'<span class="track"><span class="fill" style="width:{width}%"></span></span>'
            f"<span>{escape(str(value))}</span></div>"
        )
        table_rows.append([label, escape(str(value))])
    if not rows:
        return '<p class="na">N/A — no chart values available.</p>'
    return (
        '<div class="bars">'
        + "".join(rows)
        + "</div>"
        + "<h3>Chart values</h3>"
        + _table(["Metric", "Value"], table_rows)
    )


def _render_value(value: Any) -> str:
    """Render a dashboard value as readable HTML instead of a JSON dump."""
    if value is None:
        return '<p class="na">N/A — metric not produced for this report.</p>'
    if isinstance(value, bool):
        return f"<p>{'true' if value else 'false'}</p>"
    if isinstance(value, (int, float)):
        return f"<p>{escape(str(value))}</p>"
    if isinstance(value, str):
        if not value.strip():
            return '<p class="na">N/A — empty string recorded.</p>'
        if "\n" in value:
            return f"<pre>{escape(value)}</pre>"
        return f"<p>{escape(value)}</p>"
    if isinstance(value, list):
        if not value:
            return '<p class="na">N/A — no items recorded.</p>'
        if all(isinstance(item, str) for item in value):
            return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in value) + "</ul>"
        if all(isinstance(item, dict) for item in value):
            keys: list[str] = []
            for item in value:
                for key in item:
                    if key not in keys:
                        keys.append(str(key))
            rows = [[_render_value(item.get(key)) for key in keys] for item in value]
            return _table(keys, rows)
        return "<ul>" + "".join(f"<li>{_render_value(item)}</li>" for item in value) + "</ul>"
    if isinstance(value, dict):
        if not value:
            return '<p class="na">N/A — no fields recorded.</p>'
        rows = [[escape(str(key)), _render_value(item)] for key, item in value.items()]
        return '<div class="kv">' + _table(["Field", "Value"], rows) + "</div>"
    return f"<p>{escape(str(value))}</p>"


def _render_overview(data: dict[str, Any]) -> str:
    items = data.get("configuration_overview") or []
    if not items:
        return '<p class="na">N/A — configuration overview missing from report payload.</p>'
    cards = []
    for item in items:
        cards.append(
            "<article class=\"card\">"
            f"<h3>{escape(str(item.get('display_name') or item.get('id')))}</h3>"
            f"<p class=\"idtag\">Configuration ID {escape(str(item.get('id')))} · "
            f"{escape(str(SHORT_NAMES.get(str(item.get('id')), '')))}</p>"
            f"<p><strong>Purpose:</strong> {escape(str(item.get('purpose') or 'N/A'))}</p>"
            "<p><strong>Technologies:</strong></p>"
            f"{_list_field(item.get('technologies'))}"
            f"<p><strong>How it works:</strong> {escape(str(item.get('how_it_works') or 'N/A'))}</p>"
            f"<p><strong>Difference from baseline:</strong> "
            f"{escape(str(item.get('difference_from_baseline') or 'N/A'))}</p>"
            "<p><strong>Capabilities evaluated:</strong></p>"
            f"{_list_field(item.get('capabilities_evaluated'))}"
            "</article>"
        )
    note = (
        "<h3>What Are We Comparing?</h3>"
        '<p class="note">This dashboard compares planning-time change-impact approaches. '
        "Each card names the configuration, how it works, and what is being evaluated. "
        "Missing measurements stay N/A.</p>"
    )
    return note + "".join(cards)


def _render_glossary(data: dict[str, Any]) -> str:
    rows = data.get("glossary") or []
    if not rows:
        return '<p class="na">N/A — glossary not supplied.</p>'
    body = "".join(
        f"<dt>{escape(str(e.get('term')))}</dt><dd>{escape(str(e.get('definition')))}</dd>"
        for e in rows
    )
    return f'<div class="panel"><dl class="glossary">{body}</dl></div>'


def _configs(data: dict[str, Any]) -> list[dict[str, Any]]:
    comparison = data.get("configuration_comparison") or {}
    configs = comparison.get("configurations") or {}
    if isinstance(configs, dict):
        return list(configs.values())
    return list(configs or [])


def _render_config(data: dict[str, Any]) -> str:
    rows = []
    details = []
    for cfg in _configs(data):
        ident = str(cfg.get("id") or "")
        rows.append(
            [
                escape(_label(cfg)),
                escape(str(cfg.get("status") or "")),
                _na(cfg.get("precision"), reason="P/R/F1 require frozen dual-reviewed ground truth."),
                _na(cfg.get("recall"), reason="P/R/F1 require frozen dual-reviewed ground truth."),
                _na(cfg.get("f1"), reason="P/R/F1 require frozen dual-reviewed ground truth."),
                _na(cfg.get("ci95_precision")),
                _na(cfg.get("ci95_recall")),
                _na(cfg.get("citation_accuracy")),
                _na(cfg.get("sample_size")),
                _na(cfg.get("latency_p50_ms")),
                _na(cfg.get("cost_per_analysis_usd")),
                escape(str(cfg.get("blocker") or "")),
            ]
        )
        details.append(
            f'<details data-dataset="shopnova" class="cfg-detail" data-config="{escape(ident)}">'
            f"<summary>{escape(_label(cfg))} scenario-level results</summary>"
            f"<p>Architecture: {escape(_label(cfg))}</p>"
            f"<p>Execution status: {escape(str(cfg.get('status') or 'N/A'))}</p>"
            f"<p>Dataset: ShopNova exploratory results for applicable configurations</p>"
            f"<p>Sample size: {_na(cfg.get('sample_size'))}</p>"
            f"<p>Precision: {_na(cfg.get('precision'))}</p>"
            f"<p>Recall: {_na(cfg.get('recall'))}</p>"
            f"<p>F1: {_na(cfg.get('f1'))}</p>"
            f"<p>Confidence intervals: {_na(cfg.get('ci95_precision'))} / "
            f"{_na(cfg.get('ci95_recall'))}</p>"
            f"<p>Citation validity: {_na(cfg.get('citation_accuracy'))}</p>"
            f"<p>Semantic evidence support: "
            f"{_na(cfg.get('semantic_evidence_support'))}</p>"
            f"<p>False positives: {_na(cfg.get('false_positive'))}</p>"
            f"<p>False negatives: {_na(cfg.get('false_negative'))}</p>"
            f"<p>Abstention rate: {_na(cfg.get('abstention_rate'))}</p>"
            f"<p>Latency p50: {_na(cfg.get('latency_p50_ms'))}</p>"
            f"<p>Token consumption: {_na(cfg.get('total_tokens'))}</p>"
            f"<p>Cost: {_na(cfg.get('cost_per_analysis_usd'))}</p>"
            f"<p>Evidence quality: exploratory; not acceptance-grade</p>"
            f"<p>Current recommendation: "
            f"{escape(str(cfg.get('recommendation') or 'INCONCLUSIVE'))}</p>"
            f"<p>Blocker: {escape(str(cfg.get('blocker') or 'N/A'))}</p>"
            "</details>"
        )
    note = (
        "<p class=\"note\">Precision is the share of reported impacts that are correct. "
        "Recall is the share of actual impacts that were found. F1 balances those two scores. "
        "Acceptance-grade P/R/F1 appear only against frozen independently reviewed ground truth. "
        "Citation validity is not impact-detection accuracy.</p>"
    )
    return (
        '<div data-dataset="shopnova">'
        + note
        + _table(
            [
                "Configuration",
                "Status",
                "Precision",
                "Recall",
                "F1 score",
                "CI95 Precision",
                "CI95 Recall",
                "Citation validity",
                "Sample size",
                "Latency p50 (ms)",
                "Cost",
                "Blocker",
            ],
            rows,
        )
        + "".join(details)
        + "</div>"
    )


def _render_prf(data: dict[str, Any]) -> str:
    cfgs = _configs(data)
    note = (
        '<p class="note">Missing measurements are N/A, never zero. Precision, Recall, and F1 '
        "appear only after frozen dual-reviewed ground truth. Confidence intervals and sample "
        "sizes stay N/A until those labels exist.</p>"
    )
    return (
        note
        + _bars(
            [
                {
                    "label": f"{_label(c)} — Precision",
                    "title": f"{_label(c)} Precision",
                    "value": c.get("precision"),
                }
                for c in cfgs
            ]
        )
        + _bars(
            [
                {
                    "label": f"{_label(c)} — Recall",
                    "title": f"{_label(c)} Recall",
                    "value": c.get("recall"),
                }
                for c in cfgs
            ]
        )
        + _bars(
            [
                {
                    "label": f"{_label(c)} — F1 score",
                    "title": f"{_label(c)} F1",
                    "value": c.get("f1"),
                }
                for c in cfgs
            ]
        )
        + _render_ci(data)
    )


def _render_ci(data: dict[str, Any]) -> str:
    rows = [
        [
            escape(_label(c)),
            _na(c.get("ci95_precision")),
            _na(c.get("ci95_recall")),
            _na(c.get("sample_size")),
        ]
        for c in _configs(data)
    ]
    return (
        "<h3>Confidence intervals and sample sizes</h3>"
        '<p class="note">CI95 is the 95% confidence interval around a measured score.</p>'
        + _table(["Configuration", "CI95 Precision", "CI95 Recall", "Sample size"], rows)
    )


def _render_cost(data: dict[str, Any]) -> str:
    return (
        "<h3>Cost versus accuracy comparison</h3>"
        + _bars(
            [
                {
                    "label": f"{_label(c)} — cost per analysis (USD)",
                    "title": f"{_label(c)} cost",
                    "value": c.get("cost_per_analysis_usd"),
                }
                for c in _configs(data)
            ]
        )
    )


def _render_latency(data: dict[str, Any]) -> str:
    return (
        "<h3>Latency versus accuracy comparison</h3>"
        + _bars(
            [
                {
                    "label": f"{_label(c)} — latency p50 (ms)",
                    "title": f"{_label(c)} median latency",
                    "value": c.get("latency_p50_ms"),
                }
                for c in _configs(data)
            ]
        )
    )


def _render_heatmap(data: dict[str, Any]) -> str:
    heat = data.get("heatmap") or {}
    caps = heat.get("capabilities") or []
    comps = heat.get("competitors") or []
    if not caps or not comps:
        return '<p class="na">N/A — competitor heatmap not available in this payload.</p>'
    head = "<th>Competitor</th>" + "".join(
        f"<th>{escape(str(c))}</th>" for c in caps
    )
    body_rows = []
    evidence_blocks = []
    for comp in comps:
        cells = []
        for cap in caps:
            cell = (comp.get("cells") or {}).get(cap) or {}
            kind = cell.get("evidence_kind") or "documented"
            status = cell.get("status") or "UNKNOWN"
            cells.append(
                f'<td><span class="badge {escape(str(kind))}">{escape(str(status))}</span></td>'
            )
        ident = escape(str(comp.get("id") or ""))
        name = escape(str(comp.get("name") or ident))
        body_rows.append(f"<tr data-competitor=\"{ident}\"><td>{name} ({ident})</td>{''.join(cells)}</tr>")
        details = []
        for cap in caps:
            cell = (comp.get("cells") or {}).get(cap) or {}
            source = cell.get("source_url") or cell.get("notes") or "N/A"
            details.append(
                f"<li>{escape(str(cap))}: {escape(str(cell.get('status') or 'UNKNOWN'))} — "
                f"{escape(str(source))}</li>"
            )
        evidence_blocks.append(
            f'<details class="heat-evidence" data-competitor="{ident}">'
            f"<summary>{name} evidence details</summary><ul>{''.join(details)}</ul></details>"
        )
    return (
        '<div class="heat heatmap"><table><thead><tr>'
        + head
        + "</tr></thead><tbody>"
        + "".join(body_rows)
        + "</tbody></table></div>"
        + "".join(evidence_blocks)
        + '<p class="note"><span class="documented">documented</span> claims are not '
        '<span class="measured">measured</span> results. UNKNOWN is never converted to unsupported.</p>'
    )


def _section_bodies(data: dict[str, Any]) -> dict[str, str]:
    return {
        "sec-exec": _render_value(data.get("executive_summary"))
        + _render_value(data.get("latest_execution_status"))
        + "<h3>Ground-truth evaluation</h3>"
        + _render_value(data.get("ground_truth_evaluation")),
        "sec-config": _render_config(data)
        + "<h3>A/B/C/D/E/H1/H2 comparison</h3>"
        + _render_value(data.get("config_rerun_status")),
        "sec-datasets": _render_value(data.get("dataset_specific_comparisons"))
        + _render_datasets(data),
        "sec-graphify-standalone": _render_value(data.get("graphify_standalone_evaluation"))
        + "<h3>Historical Graphify variant comparison</h3>"
        + _render_value(data.get("graphify_variant_comparison"))
        + "<h3>Historical Graphify versus deterministic dependency extraction</h3>"
        + _render_value(data.get("graphify_versus_deterministic"))
        + _render_graphify_experiments(data),
        "sec-graphify": "<h3>Graphify incremental value</h3>"
        + _render_value(data.get("graphify_incremental_value"))
        + "<h3>Historical Official Graphify versus Kernector usage</h3>"
        + "<p>Historical t76u capability investigation. Current t143u Graphify "
        "file-retrieval scores are in the current diagnostics section.</p>"
        + _render_value(data.get("graphify_capability_comparison"))
        + "<h3>Historical native workflow investigation</h3>"
        + _render_value(data.get("graphify_native_investigation"))
        + "<h3>t143u current Graphify diagnostics</h3>"
        + _render_value(data.get("graphify_t143u_current"))
        + "<h3>t153u current evidence-contract diagnostics</h3>"
        + "<p>t153u diagnostics are separated from historical and t143u "
        "file-retrieval measurements. L2 code-dependency success is not L3 "
        "planning-time capability.</p>"
        + _render_value(data.get("t153u_evidence_diagnostics"))
        + "<h3>Graphify truncation analysis</h3>"
        + _render_value(data.get("graphify_truncation_analysis")),
        "sec-graphify-rca": _render_value(data.get("graphify_rca")),
        "sec-oasdiff-standalone": '<div data-dataset="public_openapi">'
        + _render_value(data.get("oasdiff_standalone_evaluation"))
        + "<h3>Historical D/E/H1/H2 comparison</h3>"
        + "<p>Historical 2-case hybrid runtime probes. These are not current "
        "30-case LLM runs.</p>"
        + _render_value(data.get("deh_comparison"))
        + "<h3>Historical native oasdiff versus Kernector integration</h3>"
        + _render_value(data.get("oasdiff_variant_comparison"))
        + "<h3>t143u current oasdiff evaluation overlay</h3>"
        + _render_value(data.get("t143u_oasdiff_current"))
        + "</div>",
        "sec-openapi": '<div data-dataset="public_openapi">'
        + _render_value(data.get("openapi_normalization"))
        + "</div>",
        "sec-oasdiff-class": '<div data-dataset="public_openapi">'
        + _render_value(data.get("oasdiff_classification"))
        + "<h3>oasdiff classification improvements</h3>"
        + _render_value(data.get("oasdiff_classification_improvements"))
        + "</div>",
        "sec-oasdiff": '<div data-dataset="public_openapi">'
        + _render_value(data.get("oasdiff_incremental_value"))
        + "<h3>oasdiff root-cause analysis</h3>"
        + _render_value(data.get("oasdiff_rca"))
        + _render_oasdiff_pipeline(data)
        + "</div>"
        + _render_oasdiff_scenarios(data),
        "sec-combined": "<h3>Combined integration value</h3>"
        + _render_value(data.get("combined_incremental_value")),
        "sec-cite": '<div data-dataset="shopnova">'
        + "<h3>Citation-grounding diagnostics</h3>"
        + _render_value(data.get("citation_grounding_diagnostics"))
        + "<h3>t153u current evidence-contract diagnostics</h3>"
        + _render_value(data.get("t153u_evidence_diagnostics"))
        + _render_value(data.get("citation_grounding_replay"))
        + _render_value(data.get("citation_grounding_prompt_only_a"))
        + _render_value(data.get("citation_grounding_catalog_a"))
        + _render_value(data.get("citation_grounding_sole_target_a"))
        + _render_value(data.get("citation_grounding_sole_target_b"))
        + _render_value(data.get("citation_grounding_sole_target_c"))
        + _render_value(data.get("citation_quality"))
        + "</div>",
        "sec-history": _render_value(data.get("historical_regression"))
        + "<h3>Previous versus current results</h3>"
        + _render_value(data.get("previous_versus_current"))
        + "<h3>t81u remaining Graphify validation</h3>"
        + _render_value(data.get("graphify_t81u_validation"))
        + "<h3>t103u DeepSeek OpenRouter rerun</h3>"
        + _render_value(data.get("graphify_t103u_validation"))
        + "<h3>t137u post-merge DeepSeek OpenRouter rerun</h3>"
        + _render_value(data.get("graphify_t137u_validation"))
        + "<h3>t137u independent oasdiff diagnostics</h3>"
        + _render_value(data.get("t137u_oasdiff_diagnostics"))
        + "<h3>t137u competitor execution status</h3>"
        + _render_value(
            (data.get("graphify_t137u_validation") or {}).get("competitors")
        )
        + "<h3>t143u targeted Graphify diagnostics</h3>"
        + "<p>t143u file-retrieval diagnostics are historical relative to "
        "t153u evidence-contract diagnostics.</p>"
        + _render_value(data.get("graphify_t143u_current"))
        + _render_history(data),
        "sec-scenarios": '<div data-dataset="shopnova">'
        + _render_value(data.get("scenario_level_results"))
        + "</div>",
        "sec-prf": '<div data-dataset="shopnova">'
        + _render_prf(data)
        + "<h3>Diagnostic Precision, Recall and F1</h3>"
        + _render_value(data.get("diagnostic_prf"))
        + "</div>",
        "sec-cost": '<div data-dataset="shopnova">'
        + _render_latency(data)
        + _render_cost(data)
        + "</div>"
        + '<div data-dataset="graphify_dependency">'
        + "<h3>Graphify and oasdiff resource consumption</h3>"
        + _render_value(data.get("resource_consumption"))
        + "</div>",
        "sec-heatmap": "<h3>Competitor capability heatmap</h3>"
        + "<h3>Full feature matrix</h3>"
        + _render_heatmap(data)
        + "<h3>Competitor runtime probes</h3>"
        + _render_value(
            {
                "accuracy_status": "not_executed",
                "F6": "limited measured runtime probe; not a competitive accuracy score",
                "F13": "limited measured runtime probe; not a competitive accuracy score",
                "attempted_successful_failed_blocked": (
                    "Recorded separately from accuracy. Historical t137u "
                    "competitor execution status is on the History tab."
                ),
            }
        )
        + "<h3>Cross-source impact detection</h3>"
        + _render_value(data.get("cross_source_impact"))
        + _render_value(data.get("competitive_differentiation"))
        + _render_competitor_overview(data),
        "sec-saas": _render_value(data.get("saas_vs_oss_consulting")),
        "sec-arch": "<h3>Architectural complexity</h3>"
        + _render_value(data.get("architectural_complexity"))
        + "<h3>Architecture decision matrix</h3>"
        + _render_value(data.get("architecture_decision_matrix"))
        + "<h3>Recommended architecture</h3>"
        + _render_value(data.get("roadmap"))
        + "<h3>Evidence coverage</h3>"
        + _render_value(data.get("evidence_coverage"))
        + _render_value(data.get("evidence_separation"))
        + _render_decisions(data),
        "sec-blockers": _render_value(data.get("exact_blockers"))
        + "<h3>Failure analysis</h3>"
        + _render_value(data.get("failure_analysis")),
    }


def _kpi_cards(data: dict[str, Any]) -> str:
    kpis = data.get("kpis") or {}
    cards = [
        ("Configurations", kpis.get("configuration_count"), "#configurations"),
        ("Competitors", kpis.get("competitor_count"), "#competitors"),
        ("Executed scenarios", kpis.get("executed_scenarios"), "#configurations"),
        ("Acceptance-eligible cases", kpis.get("acceptance_eligible_cases"), "#datasets"),
        (
            "Best citation validity",
            kpis.get("best_citation_validity_label") or kpis.get("best_citation_validity"),
            "#configurations",
        ),
        ("Best measured impact-detection F1", kpis.get("best_impact_detection_f1"), "#decision"),
    ]
    html = []
    for label, value, href in cards:
        html.append(
            f'<a class="kpi" href="{href}"><span class="note">{escape(label)}</span>'
            f"<strong>{_na(value)}</strong></a>"
        )
    note = escape(
        str(
            kpis.get("citation_versus_impact_note")
            or "Citation validity is not impact-detection accuracy."
        )
    )
    return (
        f'<div class="kpis" data-dataset="all">{"".join(html)}</div>'
        f'<p class="note">{note}</p>'
    )


def _technology_cards() -> str:
    """Return clickable technology summary cards for the overview page.

    Returns:
        str: Graphify, oasdiff, and competitor summary cards.
    """
    cards = (
        ("#graphify", "Graphify", "Dedicated retrieval evaluation"),
        ("#oasdiff", "oasdiff", "API compatibility evaluation"),
        ("#competitors", "Competitors", "F1–F13 feature matrix"),
        ("#decision", "Decision", "Architecture recommendations"),
    )
    html = []
    for href, title, note in cards:
        html.append(
            f'<a class="kpi" href="{href}"><span class="note">{escape(note)}</span>'
            f"<strong>{escape(title)}</strong></a>"
        )
    return f'<div class="kpis" data-dataset="all">{"".join(html)}</div>'


def _render_incremental(data: dict[str, Any]) -> str:
    rows = []
    for item in data.get("incremental_comparisons") or []:
        rows.append(
            [
                escape(str(item.get("pair"))),
                _na(item.get("f1_left")),
                _na(item.get("f1_right")),
                _na(item.get("citation_left")),
                _na(item.get("citation_right")),
                _na(item.get("latency_left")),
                _na(item.get("latency_right")),
                escape(str(item.get("applicable_note") or "")),
            ]
        )
    return (
        '<div data-dataset="shopnova">'
        "<h3>Incremental comparisons</h3>"
        + _table(
            [
                "Pair",
                "F1 left",
                "F1 right",
                "Citation left",
                "Citation right",
                "Latency left",
                "Latency right",
                "Applicability",
            ],
            rows,
        )
        + "</div>"
    )


def _render_graphify_experiments(data: dict[str, Any]) -> str:
    rows = []
    for item in data.get("graphify_experiments") or []:
        rows.append(
            [
                escape(str(item.get("id"))),
                escape(str(item.get("title"))),
                _na(item.get("precision")),
                _na(item.get("recall")),
                _na(item.get("f1")),
                _na(item.get("selected_f1")),
                _na(item.get("false_positive")),
                _na(item.get("false_negative")),
                _na(item.get("mean_elapsed_ms") or item.get("latency_p50_ms")),
            ]
        )
    bars = _bars(
        [
            {
                "label": f"{item.get('id')} retrieval F1",
                "title": str(item.get("title")),
                "value": item.get("f1"),
            }
            for item in data.get("graphify_experiments") or []
        ]
    )
    return (
        '<div data-dataset="graphify_dependency">'
        "<h3>Graphify experiments</h3>"
        + _table(
            [
                "ID",
                "Experiment",
                "Precision",
                "Recall",
                "F1",
                "Selected F1",
                "FP",
                "FN",
                "Latency",
            ],
            rows,
        )
        + bars
        + "</div>"
    )


def _render_oasdiff_pipeline(data: dict[str, Any]) -> str:
    rows = []
    for item in data.get("oasdiff_pipeline") or []:
        rows.append(
            [
                escape(str(item.get("stage"))),
                escape(str(item.get("status") or "N/A")),
                _na(item.get("successful") or item.get("successful_pairs") or item.get("matched_expected")),
                _na(item.get("failed") or item.get("pair_count") or item.get("executed")),
            ]
        )
    return (
        '<div data-dataset="public_openapi">'
        "<h3>Integration pipeline</h3>"
        "<p>OpenAPI normalization → Revision persistence → oasdiff execution → "
        "Compatibility classification → Downstream impact analysis.</p>"
        + _table(["Stage", "Status", "Successful / matched", "Failed / total"], rows)
        + "</div>"
    )


def _render_oasdiff_scenarios(data: dict[str, Any]) -> str:
    rows = []
    for item in data.get("oasdiff_scenarios") or []:
        dataset = str(item.get("dataset") or "real_private_apis")
        rows.append(
            [
                escape(str(item.get("variant"))),
                escape(str(item.get("scenario_id") or "N/A")),
                escape(str(item.get("expected_change") or "N/A")),
                escape(str(item.get("raw_oasdiff_classification") or "N/A")),
                escape(str(item.get("kernector_classification") or "N/A")),
                escape(str(item.get("expected_compatibility_classification") or "N/A")),
                escape(str(item.get("pass_fail") or "N/A")),
            ]
        )
        _ = dataset
    table = _table(
        [
            "Variant",
            "Scenario",
            "Expected change",
            "Raw oasdiff classification",
            "Kernector classification",
            "Expected compatibility",
            "Pass/fail",
        ],
        rows[:80],
    )
    extra = (
        f'<p class="note">{len(rows)} scenario rows loaded from execution artifacts. '
        "Specification bodies are omitted.</p>"
        if len(rows) > 80
        else ""
    )
    return (
        '<div data-dataset="real_private_apis">'
        "<h3>Scenario details</h3>"
        + table
        + extra
        + '<p class="note">Restricted-data notice: private specification bodies are omitted.</p>'
        "</div>"
    )


def _render_competitor_overview(data: dict[str, Any]) -> str:
    rows = []
    for item in data.get("competitor_overview") or []:
        rows.append(
            [
                escape(str(item.get("id"))),
                escape(str(item.get("name") or "")),
                escape(str(item.get("product_category") or "UNKNOWN")),
                escape(", ".join(item.get("target_customers") or ["UNKNOWN"])),
                escape(str(item.get("deployment_model") or "UNKNOWN")),
                escape(str(item.get("licensing") or "UNKNOWN")),
                escape(str(item.get("pricing_evidence") or "UNKNOWN")),
                escape(str(item.get("competition") or "UNKNOWN")),
                escape(str(item.get("verification_date") or "UNKNOWN")),
                escape(str(item.get("hands_on_status") or "not_executed")),
            ]
        )
    return (
        "<h3>Competitor overview</h3>"
        + _table(
            [
                "ID",
                "Competitor",
                "Category",
                "Target customers",
                "Deployment",
                "Licensing",
                "Pricing evidence",
                "Competition",
                "Verified",
                "Hands-on",
            ],
            rows,
        )
    )


def _render_datasets(data: dict[str, Any]) -> str:
    blocks = []
    for item in data.get("datasets") or []:
        ident = str(item.get("id"))
        restricted = (
            '<p class="warn">Restricted-data notice: private source bodies are omitted.</p>'
            if item.get("restricted")
            else ""
        )
        blocks.append(
            f'<article class="card" data-dataset="{escape(ident)}">'
            f"<h3>{escape(str(item.get('name')))}</h3>"
            f"<p>Version: {escape(str(item.get('version')))}</p>"
            f"<p>Dataset hash: {_na(item.get('dataset_hash'))}</p>"
            f"<p>Source provenance: {_na(item.get('source_provenance'))}</p>"
            f"<p>Documents: {_na(item.get('document_count'))}</p>"
            f"<p>Scenarios: {_na(item.get('scenario_count'))}</p>"
            f"<p>Applicable configurations: "
            f"{escape(', '.join(item.get('applicable_configurations') or []))}</p>"
            f"<p>Approved Ground Truth cases: {_na(item.get('approved_ground_truth_cases'))}</p>"
            f"<p>Pending reviews: {_na(item.get('pending_reviews'))}</p>"
            f"<p>Approval status: {_na(item.get('approval_status'))}</p>"
            f"<p>Evidence cutoff: {_na(item.get('evidence_cutoff'))}</p>"
            f"<p>Data quality limitations: {_na(item.get('limitations'))}</p>"
            f"<p>Acceptance eligibility: {escape(str(item.get('acceptance_eligibility')))}</p>"
            f"{restricted}</article>"
        )
    return (
        "<h3>Ground Truth readiness summary</h3>"
        + _render_value((data.get("manifest") or {}).get("acceptance_status"))
        + "".join(blocks)
    )


def _history_metric(item: dict[str, Any], key: str) -> Any:
    metrics = item.get("metrics") or {}
    if key in metrics:
        return metrics.get(key)
    return item.get(key)


def _render_history(data: dict[str, Any]) -> str:
    history = data.get("history") or {}
    runs = list(history.get("runs") or [])
    rows = []
    for item in runs:
        configs = item.get("configurations_executed")
        if isinstance(configs, list):
            configs_label = ", ".join(str(value) for value in configs)
        else:
            configs_label = configs
        rows.append(
            [
                escape(str(item.get("run_id"))),
                _na(item.get("timestamp")),
                _na(item.get("commit_sha")),
                _na(item.get("dataset_version")),
                escape(str(item.get("model_and_prompt_versions") or "N/A")),
                escape(str(item.get("validator_version") or "N/A")),
                escape(str(item.get("changes_introduced") or "N/A")),
                _na(configs_label),
                _na(_history_metric(item, "citation_label") or _history_metric(item, "citation_accuracy")),
                _na(_history_metric(item, "f1")),
                _na(_history_metric(item, "latency_p50_ms")),
                _na(item.get("failures")),
                _na(item.get("remaining_blockers")),
                escape("historical reference" if item.get("historical_reference") else "current"),
            ]
        )
    options = "".join(
        f'<option value="{escape(str(item.get("run_id")))}">{escape(str(item.get("run_id")))}</option>'
        for item in runs
    )
    default = history.get("default_comparison") or {}
    left_id = default.get("left")
    right_id = default.get("right")
    left = next((item for item in runs if item.get("run_id") == left_id), runs[0] if runs else {})
    right = next((item for item in runs if item.get("run_id") == right_id), runs[-1] if runs else {})
    comparison_rows = []
    for label, key in (
        ("Citation accuracy", "citation_accuracy"),
        ("Citation counts", "citation_label"),
        ("Impact-detection F1", "f1"),
        ("Latency p50 (ms)", "latency_p50_ms"),
        ("Dataset hash", "dataset_version"),
        ("Commit SHA", "commit_sha"),
    ):
        left_value = left.get(key) if key in left else _history_metric(left, key)
        right_value = right.get(key) if key in right else _history_metric(right, key)
        delta = "N/A"
        status = "gray"
        if isinstance(left_value, (int, float)) and isinstance(right_value, (int, float)):
            change = right_value - left_value
            delta = str(change)
            if key == "latency_p50_ms":
                status = "ok" if change < 0 else ("bad" if change > 0 else "info")
            else:
                status = "ok" if change > 0 else ("bad" if change < 0 else "info")
        comparison_rows.append(
            [
                escape(label),
                _na(left_value),
                _na(right_value),
                f'<span class="{status}">{escape(delta)}</span>',
            ]
        )
    trend_blocks = []
    for name, series in (history.get("trends") or {}).items():
        trend_blocks.append(f"<h3>Trend: {escape(str(name))}</h3>")
        trend_blocks.append(
            _bars(
                [
                    {
                        "label": str(point.get("run_id")),
                        "title": f"{name} {point.get('run_id')}",
                        "value": point.get("value"),
                    }
                    for point in series or []
                ]
            )
        )
    flags = history.get("comparability_flags") or []
    comparable = "comparable"
    if not left.get("dataset_version") or not right.get("dataset_version"):
        comparable = "non-comparable: dataset hash unavailable"
    elif left.get("dataset_version") != right.get("dataset_version"):
        comparable = "non-comparable dataset hashes"
    elif (
        left.get("commit_sha")
        and right.get("commit_sha")
        and left.get("commit_sha") != right.get("commit_sha")
    ):
        comparable = "non-comparable commit SHA"
    elif (
        left.get("validator_version")
        and right.get("validator_version")
        and left.get("validator_version") != right.get("validator_version")
    ) or (
        left.get("model_and_prompt_versions")
        and right.get("model_and_prompt_versions")
        and left.get("model_and_prompt_versions") != right.get("model_and_prompt_versions")
    ):
        comparable = "non-comparable validator or prompt versions"
    return (
        "<h3>Execution history</h3>"
        + _table(
            [
                "Run ID",
                "Timestamp",
                "Commit SHA",
                "Dataset version",
                "Model / prompt",
                "Validator",
                "Changes",
                "Configurations",
                "Citation metric",
                "F1",
                "Latency p50",
                "Failures",
                "Remaining blockers",
                "Role",
            ],
            rows,
        )
        + "<h3>Compare any two runs</h3>"
        + '<div class="controls">'
        + f'<label>Left run <select id="compare-run-left" aria-label="Left comparison run">{options}</select></label>'
        + f'<label>Right run <select id="compare-run-right" aria-label="Right comparison run">{options}</select></label>'
        + "</div>"
        + f'<p class="note" id="compare-status">Default comparison: '
        f'{escape(str(left.get("run_id") or "N/A"))} versus '
        f'{escape(str(right.get("run_id") or "N/A"))}. Status: {escape(comparable)}. '
        "Historical metrics stay labeled historical and are not substituted for current results.</p>"
        + '<div id="compare-table">'
        + _table(["Metric", "Left", "Right", "Delta"], comparison_rows)
        + "</div>"
        + _list_field(flags)
        + "".join(trend_blocks)
    )


def _render_decisions(data: dict[str, Any]) -> str:
    decisions = data.get("decisions") or {}
    cards = []
    for key, item in decisions.items():
        cards.append(
            f'<article class="card"><h3>{escape(key.replace("_", " "))}</h3>'
            f"<p><strong>Decision:</strong> {escape(str(item.get('decision')))}</p>"
            f"<p><strong>Supporting evidence:</strong> {_na(item.get('supporting_evidence'))}</p>"
            f"<p><strong>Measured incremental value:</strong> {_na(item.get('measured_incremental_value'))}</p>"
            f"<p><strong>Remaining limitations:</strong> {_na(item.get('remaining_limitations'))}</p>"
            f"<p><strong>Integration complexity:</strong> {_na(item.get('integration_complexity'))}</p>"
            f"<p><strong>Maintenance cost:</strong> {_na(item.get('maintenance_cost'))}</p>"
            f"<p><strong>Performance impact:</strong> {_na(item.get('performance_impact'))}</p>"
            f"<p><strong>Evidence confidence:</strong> {_na(item.get('evidence_confidence'))}</p>"
            f"<p><strong>Required next actions:</strong> {_na(item.get('required_next_actions'))}</p>"
            "</article>"
        )
    guard = escape(
        str(
            data.get("adoption_guardrail")
            or "Do not automatically recommend adoption when acceptance evidence is unavailable."
        )
    )
    return f"<h3>Decision center</h3><p class=\"warn\">{guard}</p>{''.join(cards)}"


def _diagrams(data: dict[str, Any]) -> str:
    matrix = data.get("architecture_decision_matrix") or {}
    current = (
        "Implemented architecture: Config A Kernector RAG remains the production "
        "planning-time path. Graphify and oasdiff stay evaluation-only."
    )
    recommended = escape(str(matrix.get("minimum_architecture") or "Retain existing RAG."))
    return (
        '<div class="diagram">'
        f'<div class="box"><h3>Current architecture</h3><p>{escape(current)}</p></div>'
        f'<div class="box recommended"><h3>Recommended architecture</h3><p>{recommended}</p></div>'
        "</div>"
    )


_OPTIONAL_JS = r"""
(function(){
  document.documentElement.classList.add('js');
  const tabs=['overview','configurations','graphify','oasdiff','competitors','datasets','history','decision'];
  function show(id){
    if(tabs.indexOf(id)<0) id='overview';
    document.querySelectorAll('.page').forEach(p=>p.classList.toggle('active', p.id===id));
  }
  function current(){return (location.hash||'#overview').slice(1);}
  show(current());
  window.addEventListener('hashchange',()=>show(current()));
  const prev=document.getElementById('prev-tab');
  const next=document.getElementById('next-tab');
  function step(delta){
    const i=Math.max(0,tabs.indexOf(current()));
    const n=Math.min(tabs.length-1,Math.max(0,i+delta));
    location.hash=tabs[n];
  }
  if(prev) prev.addEventListener('click',()=>step(-1));
  if(next) next.addEventListener('click',()=>step(1));
  const dataset=document.getElementById('dataset-selector');
  function applyDataset(){
    const id=(dataset&&dataset.value)||'all';
    document.querySelectorAll('[data-dataset]').forEach(el=>{
      const tag=el.getAttribute('data-dataset');
      el.hidden=!(id==='all'||tag===id);
    });
    const selectedNote=document.getElementById('dataset-filter-note');
    if(selectedNote){
      selectedNote.hidden=id==='all';
      selectedNote.textContent=id==='all'?'':('Showing dataset-specific results for '+id+'. Aggregate metrics are hidden.');
    }
  }
  if(dataset){dataset.addEventListener('change',applyDataset); applyDataset();}
  const run=document.getElementById('run-selector');
  const banner=document.getElementById('history-banner');
  function applyRun(){
    if(!run||!banner||!window.DATA) return;
    const currentRun=DATA.header&&DATA.header.run_id;
    if(!run.value||run.value===currentRun){banner.hidden=true; return;}
    banner.hidden=false;
    banner.textContent='Historical reference run '+run.value+' — current metrics remain from '+currentRun+' and are not substituted.';
  }
  if(run){run.addEventListener('change',applyRun); applyRun();}
  const leftSel=document.getElementById('compare-run-left');
  const rightSel=document.getElementById('compare-run-right');
  function runById(id){
    const runs=((window.DATA||{}).history||{}).runs||[];
    return runs.find(item=>item.run_id===id)||{};
  }
  function metricOf(item,key){
    if(item[key]!==undefined && item[key]!==null) return item[key];
    const metrics=item.metrics||{};
    return metrics[key];
  }
  function renderCompare(){
    if(!leftSel||!rightSel||!window.DATA) return;
    const left=runById(leftSel.value);
    const right=runById(rightSel.value);
    const status=document.getElementById('compare-status');
    let comparable='comparable';
    if(!left.dataset_version||!right.dataset_version) comparable='non-comparable: dataset hash unavailable';
    else if(left.dataset_version!==right.dataset_version) comparable='non-comparable dataset hashes';
    else if(left.commit_sha && right.commit_sha && left.commit_sha!==right.commit_sha)
      comparable='non-comparable commit SHA';
    else if((left.validator_version&&right.validator_version&&left.validator_version!==right.validator_version)
      || (left.model_and_prompt_versions&&right.model_and_prompt_versions&&left.model_and_prompt_versions!==right.model_and_prompt_versions))
      comparable='non-comparable validator or prompt versions';
    if(status){
      status.textContent='Comparing '+leftSel.value+' versus '+rightSel.value+'. Status: '+comparable+
        '. Historical metrics stay labeled historical and are not substituted for current results.';
    }
    const rows=[
      ['Citation accuracy','citation_accuracy'],
      ['Citation counts','citation_label'],
      ['Impact-detection F1','f1'],
      ['Latency p50 (ms)','latency_p50_ms'],
      ['Dataset hash','dataset_version'],
      ['Commit SHA','commit_sha']
    ];
    const body=rows.map(([label,key])=>{
      const lv=metricOf(left,key);
      const rv=metricOf(right,key);
      let delta='N/A';
      let cls='gray';
      if(typeof lv==='number' && typeof rv==='number'){
        const change=rv-lv;
        delta=String(change);
        if(key==='latency_p50_ms') cls=change<0?'ok':(change>0?'bad':'info');
        else cls=change>0?'ok':(change<0?'bad':'info');
      }
      const show=v=> (v===null||v===undefined||v==='')?'N/A':String(v);
      return '<tr><td>'+label+'</td><td>'+show(lv)+'</td><td>'+show(rv)+'</td><td class="'+cls+'">'+delta+'</td></tr>';
    }).join('');
    const table=document.getElementById('compare-table');
    if(table) table.innerHTML='<table><thead><tr><th>Metric</th><th>Left</th><th>Right</th><th>Delta</th></tr></thead><tbody>'+body+'</tbody></table>';
  }
  if(leftSel&&rightSel){
    const def=((window.DATA||{}).history||{}).default_comparison||{};
    if(def.left) leftSel.value=def.left;
    if(def.right) rightSel.value=def.right;
    leftSel.addEventListener('change',renderCompare);
    rightSel.addEventListener('change',renderCompare);
    renderCompare();
  }
  const cfg=document.getElementById('cfg-filter');
  const heat=document.getElementById('heat-filter');
  const cap=document.getElementById('cap-filter');
  const competitor=document.getElementById('competitor-select');
  function filterTable(input, rootId){
    if(!input) return;
    input.addEventListener('input',()=>{
      const q=(input.value||'').toLowerCase();
      const root=document.getElementById(rootId);
      if(!root) return;
      root.querySelectorAll('tbody tr').forEach(tr=>{
        tr.style.display=!q||tr.textContent.toLowerCase().includes(q)?'':'none';
      });
    });
  }
  filterTable(cfg,'body-sec-config');
  filterTable(heat,'body-sec-heatmap');
  if(cap){
    cap.addEventListener('input',()=>{
      const q=(cap.value||'').toLowerCase();
      document.querySelectorAll('.heat thead th').forEach((th,idx)=>{
        if(idx===0) return;
        const showCol=!q||th.textContent.toLowerCase().includes(q);
        document.querySelectorAll('.heat tr').forEach(tr=>{
          const cell=tr.children[idx];
          if(cell) cell.style.display=showCol?'':'none';
        });
      });
    });
  }
  if(competitor){
    competitor.addEventListener('change',()=>{
      const id=competitor.value;
      document.querySelectorAll('.heat tbody tr').forEach(tr=>{
        tr.style.display=!id||id==='all'||tr.getAttribute('data-competitor')===id||tr.getAttribute('data-competitor')==='Kernector'?'':'none';
      });
    });
  }
})();
"""


def render_html(
    data: dict[str, Any], *, title: str = "Kernector Comparative Benchmark Dashboard"
) -> str:
    """Return a single portable HTML document for the #733 dashboard.

    All essential section content is rendered into HTML at generation time so
    the dashboard remains readable with JavaScript disabled.

    Args:
        data (dict[str, Any]): Sanitized dashboard payload.
        title (str): Document title. Dataset-specific dashboards override this.

    Returns:
        str: Complete HTML document with embedded CSS, data, and optional JS.
    """
    bodies = _section_bodies(data)
    header = data.get("header") or {}
    empty_fallback = '<p class="na">N/A</p>'
    nav = "".join(
        f'<a href="#{tab}">{escape(label)}</a>' for tab, label in TABS
    )
    section_titles = dict(SECTIONS)
    pages = []
    for tab, label in TABS:
        extras = ""
        if tab == "overview":
            extras = (
                _kpi_cards(data)
                + _technology_cards()
                + _diagrams(data)
                + _render_overview(data)
                + _render_glossary(data)
            )
        elif tab == "configurations":
            extras = _render_incremental(data)
        elif tab == "graphify":
            extras = (
                '<p><a href="#graphify">Graphify evaluation summary</a></p>'
            )
        elif tab == "oasdiff":
            extras = '<p><a href="#oasdiff">oasdiff evaluation summary</a></p>'
        sections = []
        for sid in PAGE_SECTIONS[tab]:
            idx = [item[0] for item in SECTIONS].index(sid) + 1
            sections.append(
                f'<section id="{sid}"><h2>{idx}. {escape(section_titles[sid])}</h2>'
                f'<div id="body-{sid}">{bodies.get(sid, empty_fallback)}</div></section>'
            )
        page_dataset = {
            "configurations": "shopnova",
            "graphify": "graphify_dependency",
        }.get(tab)
        inner = extras + "".join(sections)
        if page_dataset:
            inner = f'<div data-dataset="{page_dataset}">{inner}</div>'
        pages.append(
            f'<div class="page" id="{tab}"><h2>{escape(label)}</h2>{inner}</div>'
        )
    dataset_options = ['<option value="all">All datasets</option>'] + [
        f'<option value="{escape(str(item.get("id")))}">{escape(str(item.get("name")))}</option>'
        for item in data.get("datasets") or []
    ]
    run_options = []
    for item in (data.get("history") or {}).get("runs") or []:
        run_id = str(item.get("run_id"))
        selected = " selected" if run_id == header.get("run_id") else ""
        run_options.append(f'<option value="{escape(run_id)}"{selected}>{escape(run_id)}</option>')
    competitor_options = ['<option value="all">All competitors</option>', '<option value="Kernector">Kernector</option>'] + [
        f'<option value="F{i}">F{i}</option>' for i in range(1, 14)
    ]
    phase = escape(str(data.get("phase")))
    version = escape(str(data.get("report_version")))
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>{escape(title)}</title>
<style>{_CSS}</style>
</head>
<body>
<header>
  <div class="brand">
    <div>
      <h1>Kernector</h1>
      <p class="sub">Architecture &amp; Competitive Intelligence</p>
      <p class="sub">{escape(title)}</p>
    </div>
    <div class="controls">
      <label>Dataset
        <select id="dataset-selector" aria-label="Dataset selector">{''.join(dataset_options)}</select>
      </label>
      <label>Run
        <select id="run-selector" aria-label="Run selector">{''.join(run_options) or '<option>N/A</option>'}</select>
      </label>
    </div>
  </div>
  <div class="meta">
    <div><span class="note">Issue</span><div>#{escape(str(header.get("issue") or 733))}</div></div>
    <div><span class="note">Latest run ID</span><div>{_na(header.get("run_id"))}</div></div>
    <div><span class="note">Execution timestamp</span><div>{_na(header.get("timestamp"))}</div></div>
    <div><span class="note">Commit SHA</span><div>{_na(header.get("commit_sha"))}</div></div>
    <div><span class="note">Overall evaluation status</span><div class="warn">{escape(str(header.get("overall_status") or "INCONCLUSIVE"))}</div></div>
  </div>
  <div class="sub">A planning-time change-impact comparison · Phase {phase} · report version {version} · Missing measurements are shown as N/A and never zero-filled · Documented claims are labeled separately from measured results · Static HTML (readable with JavaScript disabled)</div>
  <p id="history-banner" class="warn" hidden>Historical reference results are labeled separately from the current run.</p>
  <p id="dataset-filter-note" class="note" hidden>Showing dataset-specific results.</p>
</header>
<nav aria-label="Dashboard pages">{nav}</nav>
<main>
  <div class="panel controls">
    <label>Filter configurations <input id="cfg-filter" type="search" aria-label="Filter configurations"/></label>
    <label>Filter competitor heatmap <input id="heat-filter" type="search" aria-label="Filter competitor heatmap"/></label>
    <label>Filter capabilities <input id="cap-filter" type="search" aria-label="Filter capabilities"/></label>
    <label>Compare competitor <select id="competitor-select" aria-label="Competitor selection">{''.join(competitor_options)}</select></label>
    <p class="note">Filters require JavaScript. All tables and metrics above remain visible without it.</p>
  </div>
  <div data-dataset="all">
    <p class="note">Aggregate metrics are shown only when All datasets is selected. A selected dataset hides these aggregates.</p>
  </div>
  <div data-dataset="shopnova">
    <p class="note">ShopNova dataset-specific exploratory metrics. Acceptance P/R/F1 remain N/A.</p>
  </div>
  <div data-dataset="private_corpus">
    <p class="warn">Restricted-data notice: private corpus source bodies are omitted from this report.</p>
  </div>
  <div data-dataset="real_private_apis">
    <p class="warn">Restricted-data notice: real private API specification bodies are omitted from this report.</p>
  </div>
  <div data-dataset="public_openapi">
    <p class="note">Public OpenAPI revision metrics for the selected dataset.</p>
  </div>
  <div data-dataset="graphify_dependency">
    <p class="note">Graphify dependency-scenario metrics for the selected dataset.</p>
  </div>
  {''.join(pages)}
  <div class="pager">
    <button type="button" id="prev-tab">Previous</button>
    <button type="button" id="next-tab">Next</button>
  </div>
</main>
<footer>Standalone dashboard — generated by generate_733_report.py — no external requests. Embedded DATA is for optional client tooling only.</footer>
<script>
const DATA = {_json_payload(data)};
window.DATA = DATA;
{_OPTIONAL_JS}
</script>
</body>
</html>
"""
