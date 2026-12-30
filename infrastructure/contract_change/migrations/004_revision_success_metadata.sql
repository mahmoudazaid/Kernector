-- Lossless NormalizationSuccess metadata on stored revisions (#737).

ALTER TABLE contract_revisions ADD COLUMN media_hint TEXT;
ALTER TABLE contract_revisions ADD COLUMN declared_format TEXT;
ALTER TABLE contract_revisions ADD COLUMN normalized_format TEXT;
ALTER TABLE contract_revisions ADD COLUMN openapi_version TEXT;
ALTER TABLE contract_revisions ADD COLUMN fidelity TEXT;
ALTER TABLE contract_revisions ADD COLUMN warnings_json TEXT;
ALTER TABLE contract_revisions ADD COLUMN normalizer_version TEXT;
