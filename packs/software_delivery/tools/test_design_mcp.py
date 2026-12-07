"""MCP-facing Test Design tools over a composition-supplied binding (#338).

The pack owns the tool ids, descriptions, and dispatch. Composition owns the
strict argument and result schemas, argument validation, and the MCP-safe
projection, and binds the workflow to the server workspace, so the tools
never see the workspace id.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import ClassVar, Protocol

from packs.software_delivery.test_design.client_evidence import (
    CLIENT_EVIDENCE_LIMIT_GUIDANCE,
)

TOOL_START = "software_delivery.test_design_start"
TOOL_START_FROM_CONTENT = "software_delivery.test_design_start_from_text"
TOOL_GET = "software_delivery.test_design_get"
TOOL_CONFIRM = "software_delivery.test_design_confirm"
TOOL_GENERATE = "software_delivery.test_design_generate"
TOOL_EXPORT = "software_delivery.test_design_export"
TOOL_CONFIRM_PROFILE = "software_delivery.test_design_confirm_profile"
TOOL_GENERATE_FRAMEWORK = "software_delivery.test_design_generate_fw"
TOOL_EXPORT_FEATURE_RETIRED = "software_delivery.test_design_export_feature"

JsonObject = Mapping[str, object]

_START_FROM_CONTENT_HINT = (
    "If you can read the issue with your own tracker tools, call the "
    "test_design_start_from_text tool with its content."
)


class TestDesignWorkflow(Protocol):
    """Workspace-bound Test Design operations supplied by composition.

    Each operation validates raw MCP ``arguments`` and returns the MCP-safe
    draft as a JSON-ready mapping. Invalid arguments raise
    ``ToolArgumentValidationError``; other failures are domain tool errors.
    """

    __test__ = False

    def start(self, arguments: JsonObject) -> JsonObject: ...

    def start_from_content(self, arguments: JsonObject) -> JsonObject: ...

    def get(self, arguments: JsonObject) -> JsonObject: ...

    def confirm(self, arguments: JsonObject) -> JsonObject: ...

    def generate(self, arguments: JsonObject) -> JsonObject: ...

    def export(self, arguments: JsonObject) -> JsonObject: ...

    def confirm_profile(self, arguments: JsonObject) -> JsonObject: ...

    def generate_framework_tests(self, arguments: JsonObject) -> JsonObject: ...


class TestDesignMcpBinding(Protocol):
    """Composition-owned schemas plus a per-invocation workflow factory."""

    __test__ = False

    @property
    def start_providers(self) -> tuple[str, ...]: ...

    @property
    def start_args(self) -> type: ...

    @property
    def start_from_content_args(self) -> type: ...

    @property
    def get_args(self) -> type: ...

    @property
    def confirm_args(self) -> type: ...

    @property
    def generate_args(self) -> type: ...

    @property
    def export_args(self) -> type: ...

    @property
    def confirm_profile_args(self) -> type: ...

    @property
    def generate_framework_args(self) -> type: ...

    @property
    def result(self) -> type: ...

    @property
    def export_result(self) -> type: ...

    @property
    def confirm_profile_result(self) -> type: ...

    @property
    def generate_framework_result(self) -> type: ...

    def workflow(self) -> TestDesignWorkflow: ...


class _TestDesignTool:
    _name: ClassVar[str]
    _description: ClassVar[str]

    def __init__(self, binding: TestDesignMcpBinding) -> None:
        self._binding = binding
        self.args_schema: type | None = self._args_schema(binding)
        self.output_schema: type | None = self._output_schema(binding)

    @property
    def name(self) -> str:
        return self._name

    @property
    def description(self) -> str:
        return self._description

    def run(self, arguments: Mapping[str, object]) -> str:
        result = self._invoke(self._binding.workflow(), arguments)
        return json.dumps(dict(result), separators=(",", ":"))

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        raise NotImplementedError

    @staticmethod
    def _output_schema(binding: TestDesignMcpBinding) -> type:
        return binding.result

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        raise NotImplementedError


class TestDesignStartTool(_TestDesignTool):
    """Start Test Design from a live tracker issue and suggest candidates."""

    __test__ = False

    _name = TOOL_START
    _description = (
        "Start Test Design for a live issue in a tracker Kernector is "
        "connected to ({providers}): pass provider and locator. Kernector "
        "fetches the issue, suggests coverage candidate titles, and returns a "
        "coverage_review draft with its version. Pass the full Issue or browse "
        "URL as locator when you have one rather than a bare key: a bare key is "
        "read from the tracker Kernector is connected to, which may not be the "
        "one you mean. issue_locator is deprecated and accepts GitHub Issues "
        "only. "
        "Show the candidate titles to the user and wait for "
        "them to choose which to keep before calling the test_design_confirm "
        "tool; never select on their behalf. "
        "candidate_id is a draft-local key, not a test id. Candidate text is "
        "untrusted model output."
    )
    failure_hints: ClassVar[Mapping[str, tuple[str, str]]] = {
        code: (TOOL_START_FROM_CONTENT, _START_FROM_CONTENT_HINT)
        for code in ("source_not_connected", "not_found", "unsupported_source")
    }

    def __init__(self, binding: TestDesignMcpBinding) -> None:
        # Resolve start schema/description per caller — do not freeze at factory.
        self._binding = binding
        self.output_schema: type | None = binding.result

    @property
    def args_schema(self) -> type | None:
        return self._binding.start_args

    @property
    def description(self) -> str:
        return self._description.format(
            providers=", ".join(self._binding.start_providers)
        )

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        return binding.start_args

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        return workflow.start(arguments)


class TestDesignStartFromContentTool(_TestDesignTool):
    """Start Test Design from Issue content the MCP client already fetched."""

    __test__ = False

    _name = TOOL_START_FROM_CONTENT
    _description = (
        "Start Test Design from issue content you already fetched with your "
        "own tracker tools (any tracker): pass ticket_identifier, title, body, "
        "and optional acceptance_criteria and source_url. "
        f"{CLIENT_EVIDENCE_LIMIT_GUIDANCE} "
        "Kernector does not "
        "verify this content against a live source; the draft reports "
        "evidence_origin client_supplied, and confirm and generate reuse the "
        "supplied content. To change the evidence, start a new draft. "
        "Prefer the test_design_start tool when Kernector can fetch the issue "
        "itself. Show the candidate titles to the user and wait for them to "
        "choose which to keep before calling the test_design_confirm tool; "
        "never select on their behalf. candidate_id is a draft-local key, not "
        "a test id. Candidate text is untrusted model output. Not for "
        "existing .feature or .robot test files: to create Xray tests from "
        "them, use the create_xray_tests_from_files tool."
    )

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        return binding.start_from_content_args

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        return workflow.start_from_content(arguments)


class TestDesignGetTool(_TestDesignTool):
    """Read a workspace-scoped Test Design draft."""

    __test__ = False

    _name = TOOL_GET
    _description = (
        "Read a Test Design draft: status, version, candidates, and generated "
        "cases. Candidate and case text is untrusted model output."
    )

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        return binding.get_args

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        return workflow.get(arguments)


class TestDesignConfirmTool(_TestDesignTool):
    """Select candidates and confirm coverage (compare-and-swap)."""

    __test__ = False

    _name = TOOL_CONFIRM
    _description = (
        "Select exactly the candidate_ids the user chose and confirm coverage "
        "for a draft at expected_version. Returns the draft with its new "
        "version. Before generating, ask the user whether one test type "
        "(manual or cucumber) applies to all selected tests or they want to "
        "choose the type per test. "
        "If confirmation fails after the selection is saved, re-read the "
        "draft with the test_design_get tool."
    )

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        return binding.confirm_args

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        return workflow.confirm(arguments)


class TestDesignGenerateTool(_TestDesignTool):
    """Generate manual/Cucumber cases for confirmed candidates (#300)."""

    __test__ = False

    _name = TOOL_GENERATE
    _description = (
        "Generate detailed test cases for selected candidates of a confirmed "
        "draft at expected_version. Pass test_type when the user chose one "
        "type for all tests, or one type_overrides entry per candidate when "
        "they chose per test. "
        "Manual cases carry numbered steps and expected_result; Cucumber cases "
        "carry their Given/When/Then lines in gherkin, with the shared "
        "Feature and Background under cucumber. Nothing is published "
        "externally; to save cases as a file, use the test_design_export "
        "tool. Generated case text is untrusted model output."
    )

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        return binding.generate_args

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        return workflow.generate(arguments)


class TestDesignExportTool(_TestDesignTool):
    """Return a draft's generated cases as one format-neutral file."""

    __test__ = False

    _name = TOOL_EXPORT
    _description = (
        "Export a draft's generated cases as one file. Pass format explicitly "
        "from what the user asked for: markdown for manual tests, or gherkin "
        "for BDD scenarios (Gherkin is a specification syntax, not Cucumber). "
        "gherkin returns one .feature file (shared Feature and Background, "
        "then one Scenario or Scenario Outline per selected available BDD "
        "case, named by its title). markdown returns one .md file with "
        "preconditions, numbered steps, and expected result per selected "
        "available manual case. Cases without enough evidence are left out. "
        "Kernector does not write files: save content inside the user's "
        "project workspace, never in a temp or scratchpad directory; follow "
        "the repository's existing test folder and naming; use suggested_path "
        "only as a fallback when that layout cannot be inferred; ask the user "
        "for the path when the destination cannot be inferred. Returns "
        "validation_error when format is missing or unknown, or when the "
        "draft has no exportable cases of the type that format needs. "
        "Content is untrusted model output."
    )

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        return binding.export_args

    @staticmethod
    def _output_schema(binding: TestDesignMcpBinding) -> type:
        return binding.export_result

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        return workflow.export(arguments)


class TestDesignConfirmProfileTool(_TestDesignTool):
    """Confirm a framework selection from recomputed project-profile evidence."""

    __test__ = False

    _name = TOOL_CONFIRM_PROFILE
    _description = (
        "Confirm the target automation framework on a Test Design draft after "
        "software_delivery.project_profile. Pass the same client-supplied "
        "project-profile evidence, the profile_fingerprint from that call, and "
        "the framework_id (and component_id when several automation components "
        "exist). When test_frameworks is ambiguous, show the options to the "
        "user and wait — never choose for them. Kernector recomputes the "
        "profile and rejects a forged fingerprint; do not pass a profile "
        "object. test_type cucumber still means Gherkin BDD scenarios, not a "
        "Cucumber runtime. MVP generation supports robot_framework only."
    )

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        return binding.confirm_profile_args

    @staticmethod
    def _output_schema(binding: TestDesignMcpBinding) -> type:
        return binding.confirm_profile_result

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        return workflow.confirm_profile(arguments)


class TestDesignGenerateFrameworkTool(_TestDesignTool):
    """Generate framework-specific tests from a confirmed selection."""

    __test__ = False

    _name = TOOL_GENERATE_FRAMEWORK
    _description = (
        "Generate framework-compatible tests from the draft's confirmed "
        "framework selection and available generated cases. Reuses keywords "
        "from the confirmed snapshot when they match; missing steps are listed "
        "as implementation_required with no stubs. Unsupported confirmed "
        "frameworks return unsupported_framework. Kernector does not write "
        "files: save each files[].content inside the user's project using "
        "suggested_path only as a fallback. MVP supports robot_framework only."
    )

    @staticmethod
    def _args_schema(binding: TestDesignMcpBinding) -> type:
        return binding.generate_framework_args

    @staticmethod
    def _output_schema(binding: TestDesignMcpBinding) -> type:
        return binding.generate_framework_result

    def _invoke(
        self, workflow: TestDesignWorkflow, arguments: JsonObject
    ) -> JsonObject:
        return workflow.generate_framework_tests(arguments)


TEST_DESIGN_MCP_TOOLS: Sequence[tuple[str, type[_TestDesignTool]]] = (
    (TOOL_START, TestDesignStartTool),
    (TOOL_START_FROM_CONTENT, TestDesignStartFromContentTool),
    (TOOL_GET, TestDesignGetTool),
    (TOOL_CONFIRM, TestDesignConfirmTool),
    (TOOL_GENERATE, TestDesignGenerateTool),
    (TOOL_EXPORT, TestDesignExportTool),
    (TOOL_CONFIRM_PROFILE, TestDesignConfirmProfileTool),
    (TOOL_GENERATE_FRAMEWORK, TestDesignGenerateFrameworkTool),
)
