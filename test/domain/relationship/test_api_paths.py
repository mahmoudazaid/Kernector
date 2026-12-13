"""API path normalization for matcher identities (#675)."""

from domain.relationship.api_paths import normalize_api_path, normalize_method_path


def test_normalize_api_path_strips_trailing_punctuation() -> None:
    assert normalize_api_path("/orders/{id}/refund.") == "/orders/{}/refund"
    assert normalize_method_path("POST", "/orders/{id}/cancel.") == (
        "POST /orders/{}/cancel"
    )


def test_normalize_api_path_still_prefixes_missing_slash() -> None:
    assert normalize_api_path("orders/{id}") == "/orders/{}"
