# Research evidence (#649)

- Commit **sanitized** live captures only (no tokens, passwords, Authorization
  headers, connection strings).
- Do **not** treat `fixtures/` or `live-capture.example.json` as live proof.
- After a real `LIVE_STATUS=PASS`, optionally store a redacted capture here and
  update `capability-matrix.md` + `live-probe-notes.md`.
- Example shape: `live-capture.example.json` (template only).
