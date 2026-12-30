-- Durable change evidence (#738). One current row per idempotency key.
-- Profile bumps insert a new key; historical profiles are not overwritten.

CREATE TABLE IF NOT EXISTS change_evidence (
    evidence_id TEXT NOT NULL COLLATE BINARY,
    workspace_uuid TEXT NOT NULL COLLATE BINARY,
    project_id TEXT NOT NULL COLLATE BINARY,
    contract_id TEXT NOT NULL COLLATE BINARY,
    baseline_revision_id TEXT NOT NULL COLLATE BINARY,
    candidate_revision_id TEXT NOT NULL COLLATE BINARY,
    comparison_profile_id TEXT NOT NULL COLLATE BINARY,
    schema_version INTEGER NOT NULL,
    outcome_class TEXT NOT NULL,
    baseline_fingerprint TEXT NOT NULL,
    candidate_fingerprint TEXT NOT NULL,
    classification TEXT NOT NULL,
    change_status TEXT NOT NULL,
    completeness TEXT NOT NULL,
    detector TEXT NOT NULL,
    direction TEXT NOT NULL,
    reason_code TEXT,
    engine_name TEXT,
    engine_version TEXT,
    normalization_warnings_json TEXT NOT NULL,
    comparison_limitations_json TEXT NOT NULL,
    failed_side TEXT,
    failure_message TEXT,
    image_digest TEXT,
    mapper_version TEXT,
    normalizer_version TEXT,
    coverage_matrix_id TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY (evidence_id),
    UNIQUE (
        workspace_uuid,
        project_id,
        contract_id,
        baseline_revision_id,
        candidate_revision_id,
        comparison_profile_id
    )
);

CREATE TABLE IF NOT EXISTS change_evidence_items (
    evidence_id TEXT NOT NULL COLLATE BINARY,
    position INTEGER NOT NULL,
    workspace_uuid TEXT NOT NULL COLLATE BINARY,
    project_id TEXT NOT NULL COLLATE BINARY,
    contract_id TEXT NOT NULL COLLATE BINARY,
    change_id TEXT NOT NULL,
    location TEXT NOT NULL,
    classification TEXT NOT NULL,
    severity TEXT NOT NULL,
    summary TEXT NOT NULL,
    provenance TEXT NOT NULL,
    category TEXT,
    operation TEXT,
    field_path TEXT,
    previous_value TEXT,
    new_value TEXT,
    PRIMARY KEY (evidence_id, position),
    FOREIGN KEY (evidence_id) REFERENCES change_evidence (evidence_id)
);
