-- Lookup-only filename/path aliases on artifact descriptors (#767).

ALTER TABLE artifact_descriptors
    ADD COLUMN lookup_only_keys_json TEXT NOT NULL DEFAULT '[]';
