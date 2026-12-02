-- Retain encrypted PKCE code_verifier on Jira DC Hub OAuth state (#348).
-- Forward-only; do not edit 018. Transaction control is owned by apply_migrations.

ALTER TABLE jira_dc_oauth_states
    ADD COLUMN verifier_ciphertext BLOB;

ALTER TABLE jira_dc_oauth_states
    ADD COLUMN verifier_nonce BLOB;

ALTER TABLE jira_dc_oauth_states
    ADD COLUMN encryption_key_version INTEGER;
