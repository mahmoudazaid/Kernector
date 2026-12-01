-- Persist backend-derived capability verification for provider models (#465).
-- Existing supports_chat / supports_embedding columns remain but are no longer
-- trusted as user-supplied flags; readers re-resolve from provider metadata.

ALTER TABLE deployment_ai_provider_models
    ADD COLUMN capability_status TEXT NOT NULL DEFAULT 'unverified';
