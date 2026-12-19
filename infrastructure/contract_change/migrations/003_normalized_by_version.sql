-- Normalized bytes are write-once per revision and normalizer version (#738).

CREATE TABLE IF NOT EXISTS contract_revision_normalized (
    revision_id TEXT NOT NULL COLLATE BINARY,
    workspace_uuid TEXT NOT NULL COLLATE BINARY,
    normalizer_version TEXT NOT NULL COLLATE BINARY,
    normalized_bytes BLOB NOT NULL,
    normalized_fingerprint TEXT NOT NULL COLLATE BINARY,
    PRIMARY KEY (revision_id, normalizer_version)
);

INSERT INTO contract_revision_normalized (
    revision_id, workspace_uuid, normalizer_version,
    normalized_bytes, normalized_fingerprint
)
SELECT revision_id, workspace_uuid, 'normalizer.v1',
       normalized_bytes, normalized_fingerprint
FROM contract_revisions
WHERE normalized_bytes IS NOT NULL
  AND normalized_fingerprint IS NOT NULL;
