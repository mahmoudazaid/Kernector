"""Helpers for infrastructure normalization tests (#736)."""

from __future__ import annotations

import json

from domain.contract_change.models import (
    ContractDocumentInput,
    ContractDocumentProvenance,
    ReferencedContractDocument,
    fingerprint_contract_document,
)
from infrastructure.contract_change.spec_normalizer import OfflineSpecificationNormalizer


def make_input(
    payload: dict | bytes | str,
    *,
    media_hint: str = "json",
    declared_format: str = "openapi_3_0",
    referenced: tuple[ReferencedContractDocument, ...] = (),
) -> ContractDocumentInput:
    if isinstance(payload, dict):
        raw = (json.dumps(payload) + "\n").encode("utf-8")
        media_hint = "json"
    elif isinstance(payload, str):
        raw = payload.encode("utf-8")
    else:
        raw = payload
    return ContractDocumentInput(
        raw_bytes=raw,
        media_hint=media_hint,  # type: ignore[arg-type]
        declared_format=declared_format,  # type: ignore[arg-type]
        content_fingerprint=fingerprint_contract_document(raw, referenced),
        provenance=ContractDocumentProvenance(source_kind="synthetic_fixture"),
        referenced_documents=referenced,
    )


def normalizer() -> OfflineSpecificationNormalizer:
    return OfflineSpecificationNormalizer()


MIN_OAS30 = {
    "openapi": "3.0.3",
    "info": {"title": "t", "version": "1.0.0"},
    "paths": {
        "/ping": {
            "get": {
                "responses": {"200": {"description": "ok"}},
            }
        }
    },
}

MIN_OAS31 = {
    "openapi": "3.1.0",
    "info": {"title": "t", "version": "1.0.0"},
    "paths": {
        "/ping": {
            "get": {
                "responses": {"200": {"description": "ok"}},
            }
        }
    },
}

MIN_SWAGGER2 = {
    "swagger": "2.0",
    "info": {"title": "Demo", "version": "1.0.0"},
    "host": "example.com",
    "basePath": "/api",
    "schemes": ["https"],
    "paths": {
        "/pets": {
            "get": {
                "produces": ["application/json"],
                "parameters": [
                    {
                        "name": "tags",
                        "in": "query",
                        "type": "array",
                        "items": {"type": "string"},
                        "collectionFormat": "csv",
                    }
                ],
                "responses": {
                    "200": {
                        "description": "ok",
                        "schema": {"$ref": "#/definitions/Pet"},
                    }
                },
            },
            "post": {
                "consumes": ["application/json"],
                "parameters": [
                    {
                        "name": "body",
                        "in": "body",
                        "required": True,
                        "schema": {"$ref": "#/definitions/Pet"},
                    }
                ],
                "responses": {"201": {"description": "created"}},
            },
        }
    },
    "definitions": {
        "Pet": {
            "type": "object",
            "required": ["id"],
            "properties": {
                "id": {"type": "integer", "format": "int64"},
                "name": {"type": "string", "x-nullable": True},
            },
        }
    },
    "securityDefinitions": {
        "api_key": {"type": "apiKey", "name": "api_key", "in": "header"}
    },
}
