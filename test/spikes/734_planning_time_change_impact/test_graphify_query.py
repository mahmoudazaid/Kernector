"""Graphify query construction from planning tickets."""

from __future__ import annotations

from poc.graphify_cli import build_graphify_query


def test_build_graphify_query_uses_title_and_forty_word_excerpt() -> None:
    ticket = {
        "title": "Stock Reservation Entry Monitoring List — Warehouse Coverage",
        "content": "User story notes about warehouse coverage and reservation counters.",
    }
    query = build_graphify_query(ticket)
    assert query.startswith("Stock Reservation Entry Monitoring List")
    assert "warehouse coverage" in query
    assert len(query) <= 240
