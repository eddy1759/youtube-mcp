# Implementation tracker

Status: development preview. A checked item indicates source implementation, not successful real-provider verification.

## Phase 1 — foundation and publishing

- [x] Python / FastMCP stdio bootstrap.
- [x] SQLite migrations, atomic claims, leases, fencing and job result/progress.
- [x] Independent worker and diagnostic handler.
- [x] Project quota ledger and Pacific-time reset.
- [x] Google desktop OAuth, channel identity, scope options and reconnection.
- [x] Owner-operated staged asset registry and SHA-256 validation.
- [x] Owner CLI operation-bound approvals.
- [x] Private 16 MiB upload protocol and server-confirmed checkpoints.
- [x] Known active session recovery; ambiguous initialization requires reconciliation.
- [ ] Live private upload and crash/restart tests with actual Google account.
- [ ] Complete OAuth revocation, data retention, cleanup and audit lifecycle.
- [ ] Public URL ingestion with SSRF safeguards.
- [ ] Post-upload thumbnail, caption and playlist writes.
- [ ] Public/unlisted visibility, scheduling and safe deletion.
- [ ] Commit dependency lockfile and complete security/reliability gates.

## Phase 2 — channel management and analytics

- [x] Video inventory, owned video detail and metadata preview.
- [x] Official Analytics API presets and public topic search evidence.
- [x] Playlist, comments and caption-track reads.
- [ ] All write operations for video metadata, branding, playlists, comments and captions.
- [ ] Reporting API, monetary reports, full metric/dimension compatibility matrix.
- [ ] Templates and derived-metric policy approval.
- [ ] Actual channel verification and data retention.

## Phase 3 — media and transcription

- [x] FFmpeg worker for vertical letterboxed clips, PNG frames and mono WAV extraction.
- [x] Optional Gemini audio transcription, timestamp validation and SRT output.
- [x] Transcript metadata context for host AI.
- [ ] Live FFmpeg and Gemini integration tests, chunked long-audio processing, cleanup retry.
- [ ] Thumbnail composition/validation/upload and image result support.
- [ ] Caption CRUD and subtitle rendering; local Whisper fallback.

## Phase 4 — experiments and reliability

- [x] Offline reproducible balanced experiment designs.
- [x] Upload recovery and deferred jobs.
- [ ] Persistent experiment scheduling and statistical validation after policy review.
- [ ] Periodic analytics sync, OS worker installation, performance and fault injection gates.
- [ ] Live experiments remain disabled; no automatic winner applies.

## Phase 5 — remote access

- [x] Opt-in Streamable HTTP and Google OAuth proxy configuration.
- [x] Owner subject and remote read-tool allowlist.
- [ ] Full transport security tests: non-owner, unauthenticated, callback, origin/host, rate limits.
- [ ] Stable tunnel provisioning, token persistence, real client compatibility and account eligibility.
- [ ] Remote write tools only after separate approval and security review.

All phases are in progress. No public endpoint has been deployed and no live channel content has been modified during development.
