"""Offline ``SpecificationNormalizer`` adapter (#736, ADR 0021)."""

from __future__ import annotations

import json
from typing import Any

from openapi_spec_validator import validate
from openapi_spec_validator.exceptions import OpenAPISpecValidatorError

from domain.contract_change.models import (
    ContractDocumentInput,
    NormalizationFailure,
    NormalizationFailureCode,
    NormalizationFidelity,
    NormalizationSuccess,
    NormalizedContractSpec,
)
from domain.knowledge import fingerprint_text
from infrastructure.contract_change.bundle import BundleError, bundle_document
from infrastructure.contract_change.convert_swagger import (
    SwaggerConversionError,
    convert_swagger2,
)
from infrastructure.contract_change.parse import (
    SpecParseError,
    decode_utf8,
    parse_document_text,
)


class OfflineSpecificationNormalizer:
    """Parse, bundle, convert, and validate contracts without network I/O."""

    def normalize(
        self, document: ContractDocumentInput
    ) -> NormalizationSuccess | NormalizationFailure:
        input_fp = document.content_fingerprint
        try:
            text = decode_utf8(document.raw_bytes)
        except SpecParseError as exc:
            return _failure(NormalizationFailureCode.PARSE_ERROR, str(exc), input_fp)

        try:
            parsed = parse_document_text(text, media_hint=document.media_hint)
        except SpecParseError as exc:
            return _failure(NormalizationFailureCode.PARSE_ERROR, str(exc), input_fp)

        if not isinstance(parsed, dict) or not parsed:
            return _failure(
                NormalizationFailureCode.INVALID_SPEC,
                "document root must be a non-empty object",
                input_fp,
            )

        mismatch = _format_mismatch(document, parsed)
        if mismatch is not None:
            return _failure(mismatch[0], mismatch[1], input_fp)

        ref_map = {ref.relative_path: ref.raw_bytes for ref in document.referenced_documents}
        try:
            bundled = bundle_document(
                parsed,
                ref_map,
                parse_bytes=lambda raw: parse_document_text(
                    decode_utf8(raw), media_hint="unknown"
                ),
            )
        except BundleError as exc:
            return _failure(_bundle_code(exc.reason), exc.message, input_fp)
        except SpecParseError as exc:
            return _failure(NormalizationFailureCode.PARSE_ERROR, str(exc), input_fp)
        except RecursionError:
            return _failure(
                NormalizationFailureCode.UNSUPPORTED_FEATURE,
                "document nesting depth exceeded",
                input_fp,
            )

        version_kind = _detect_version(bundled)
        if version_kind == "unsupported":
            return _failure(
                NormalizationFailureCode.UNSUPPORTED_VERSION,
                "unsupported OpenAPI/Swagger version",
                input_fp,
            )

        warnings: list[str] = []
        working = bundled
        converted = False
        if version_kind == "swagger_2":
            # Validate source before convert so repair assumptions cannot
            # silently invent responses / info (ADR 0021 D2 lossless).
            precheck = _validate_openapi(bundled)
            if precheck is not None:
                return _failure(
                    NormalizationFailureCode.INVALID_SPEC, precheck, input_fp
                )
            target = (
                "3.1.0" if document.declared_format == "openapi_3_1" else "3.0.3"
            )
            try:
                working = convert_swagger2(bundled, target_version=target)
            except SwaggerConversionError as exc:
                code = (
                    NormalizationFailureCode.NORMALIZATION_LOSS
                    if exc.reason == "normalization_loss"
                    else NormalizationFailureCode.INVALID_SPEC
                )
                return _failure(code, exc.message, input_fp)
            working.pop("__s2o_assumptions__", ())
            converted = True

        openapi_version = str(working.get("openapi", ""))
        normalized_format = _normalized_format(openapi_version)
        if normalized_format is None:
            return _failure(
                NormalizationFailureCode.UNSUPPORTED_VERSION,
                f"unsupported openapi version after convert: {openapi_version!r}",
                input_fp,
            )

        postcheck = _validate_openapi(working)
        if postcheck is not None:
            return _failure(
                NormalizationFailureCode.INVALID_SPEC, postcheck, input_fp
            )

        try:
            normalized_bytes = _canonical_json_bytes(working)
        except (TypeError, ValueError) as exc:
            return _failure(
                NormalizationFailureCode.PARSE_ERROR,
                f"canonical serialization failed: {exc}",
                input_fp,
            )

        normalized_fp = fingerprint_text(normalized_bytes.decode("utf-8"))
        original_text_fp = fingerprint_text(text)
        if converted:
            fidelity = NormalizationFidelity.EQUIVALENT
        elif normalized_fp == original_text_fp:
            fidelity = NormalizationFidelity.EXACT
        else:
            fidelity = NormalizationFidelity.EQUIVALENT

        return NormalizationSuccess(
            spec=NormalizedContractSpec(
                normalized_bytes=normalized_bytes,
                normalized_format=normalized_format,
                openapi_version=openapi_version,
                fidelity=fidelity,
                warnings=tuple(warnings),
                original=document,
                normalized_fingerprint=normalized_fp,
            )
        )


def _failure(
    code: NormalizationFailureCode, message: str, input_fp: str
) -> NormalizationFailure:
    return NormalizationFailure(code=code, message=message, input_fingerprint=input_fp)


def _canonical_json_bytes(document: dict[str, Any]) -> bytes:
    text = json.dumps(
        document,
        sort_keys=True,
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    )
    return (text.replace("\r\n", "\n").replace("\r", "\n") + "\n").encode("utf-8")


def _validate_openapi(document: dict[str, Any]) -> str | None:
    try:
        validate(document)
    except OpenAPISpecValidatorError as exc:
        return f"invalid OpenAPI document: {exc}"
    except Exception as exc:  # noqa: BLE001 — validator may raise other errors
        return f"invalid OpenAPI document: {exc}"
    return None


def _detect_version(document: dict[str, Any]) -> str:
    if "swagger" in document:
        swagger = str(document.get("swagger", ""))
        if swagger.startswith("2.0"):
            return "swagger_2"
        return "unsupported"
    openapi = str(document.get("openapi", ""))
    if openapi.startswith("3.0.") or openapi == "3.0":
        return "openapi_3_0"
    if openapi.startswith("3.1.") or openapi == "3.1":
        return "openapi_3_1"
    if openapi:
        return "unsupported"
    return "unsupported"


def _normalized_format(openapi_version: str) -> str | None:
    if openapi_version.startswith("3.0.") or openapi_version == "3.0":
        return "openapi_3_0"
    if openapi_version.startswith("3.1.") or openapi_version == "3.1":
        return "openapi_3_1"
    return None


def _format_mismatch(
    document: ContractDocumentInput, parsed: dict[str, Any]
) -> tuple[NormalizationFailureCode, str] | None:
    detected = _detect_version(parsed)
    declared = document.declared_format
    if declared == "unknown":
        return None
    if declared == "swagger_2" and detected != "swagger_2":
        return (
            NormalizationFailureCode.INVALID_SPEC,
            "declared_format swagger_2 does not match document",
        )
    if declared == "openapi_3_0" and detected not in {"openapi_3_0", "unsupported"}:
        if detected == "swagger_2":
            return (
                NormalizationFailureCode.INVALID_SPEC,
                "declared_format openapi_3_0 does not match swagger document",
            )
    if declared == "openapi_3_0" and detected == "openapi_3_1":
        return (
            NormalizationFailureCode.INVALID_SPEC,
            "declared_format openapi_3_0 does not match openapi 3.1 document",
        )
    if declared == "openapi_3_1" and detected == "openapi_3_0":
        return (
            NormalizationFailureCode.INVALID_SPEC,
            "declared_format openapi_3_1 does not match openapi 3.0 document",
        )
    if declared == "openapi_3_1" and detected == "swagger_2":
        return (
            NormalizationFailureCode.INVALID_SPEC,
            "declared_format openapi_3_1 does not match swagger document",
        )
    if document.media_hint == "json":
        stripped = document.raw_bytes.lstrip()[:1]
        if stripped and stripped not in b"{[":
            # YAML-looking payload with json hint
            if b":" in document.raw_bytes[:64] and not stripped.startswith(b"{"):
                return (
                    NormalizationFailureCode.PARSE_ERROR,
                    "media_hint json does not match YAML payload",
                )
    return None


def _bundle_code(reason: str) -> NormalizationFailureCode:
    mapping = {
        "remote_ref": NormalizationFailureCode.UNSUPPORTED_FEATURE,
        "escape_ref": NormalizationFailureCode.UNSUPPORTED_FEATURE,
        "depth_exceeded": NormalizationFailureCode.UNSUPPORTED_FEATURE,
        "fanout_exceeded": NormalizationFailureCode.UNSUPPORTED_FEATURE,
        "size_exceeded": NormalizationFailureCode.UNSUPPORTED_FEATURE,
        "unsupported_ref": NormalizationFailureCode.UNSUPPORTED_FEATURE,
        "nested_fragment_ref": NormalizationFailureCode.UNSUPPORTED_FEATURE,
        "missing_file": NormalizationFailureCode.PARSE_ERROR,
        "cycle": NormalizationFailureCode.INVALID_SPEC,
        "invalid_ref": NormalizationFailureCode.PARSE_ERROR,
    }
    return mapping.get(reason, NormalizationFailureCode.UNSUPPORTED_FEATURE)
