# Implementation tracker

Development preview. A checked item means source implementation exists; it does not certify live provider interoperability or release readiness.

## Phase 1 — foundation and publishing

- [x] Python/FastMCP stdio, SQLite migrations, atomic claims, leases and fencing.
- [x] Independent worker, job status, progress and results.
- [x] Project quota ledger, Pacific-time resets and deferred jobs.
- [x] Desktop Google OAuth, channel aliases, scope flags and reconnect.
- [x] Owner CLI asset staging, hashes and operation-bound approvals.
- [x] Private 16 MiB resumable uploads, confirmed checkpoints and active-session recovery.
- [x] Owner CLI direct HTTPS URL import with DNS pinning, redirects and bounded size.
- [x] Separate approved public/unlisted/private visibility and eligible scheduling operations.
- [x] Unified private-first publishing saga, video/caption processing checks, durable post-upload steps and safe-boundary pause/resume/cancel/retry.
- [ ] Live provider verification of unified workflow and in-flight interruption/reconciliation operator tooling.
- [ ] Live Google OAuth and private upload/restart tests.
- [ ] Revocation, retention/deletion, audit and credential cleanup lifecycle.
- [ ] Content probing of staged imports, further security testing and dependency lockfile.

## Phase 2 — channel management and analytics

- [x] Owned video inventory/detail, approved metadata edits, visibility and delete.
- [x] Metadata validation, versioned footer/tag templates and localized metadata merge.
- [x] Playlist reads and approved create/update/delete/add/remove/reorder.
- [x] Comment reads and approved reply/moderate/ban/delete-own on owned videos.
- [x] Channel profile, supported branding fields and translations.
- [x] Official Analytics API presets, authorized monetary daily report and public search evidence.
- [x] Reporting API types/jobs/reports, approved job lifecycle and bounded CSV rows.
- [x] Banner/watermark composition, validation, approved upload and watermark removal; channel audience declaration.
- [x] Comparative niche search, competitor discovery/public uploads, regional music, movies and gaming charts and filtered evidence for host-led content ideas.
- [ ] Playlist name resolution and complete comment coverage.
- [ ] Studio-only channel title, handle and profile-picture edits remain manual.
- [ ] Complete custom metric/dimension registry, report exports and scheduled synchronization.
- [ ] Live provider validation and API data retention/deletion requirements.
- [x] Video/channel growth evidence, prior-window diagnostics, official reach reports, and policy-gated age-matched cohort outliers and historical publishing-time analysis.
- [ ] Obtain actual YouTube derived-metric approval before enabling the gated cohort tool; live data validation and broader competitor scoring remain outstanding.

## Phase 3 — media and transcription

- [x] FFmpeg worker for vertical letterboxed clips, frame and WAV extraction.
- [x] Optional Gemini transcription, word timing/SRT and transcript context.
- [x] Thumbnail crop/pad, validation, MCP image content and approved upload.
- [x] Caption validation, insert, replace, delete and authorized download.
- [x] Transcript-led Shorts segment selection, atomic batches, crop/pad and optional sampled face-guided framing, timed subtitle burn-in and output validation.
- [x] Real FFmpeg render and optional OpenCV fallback tests added to CI; verify actual CI results before release.
- [ ] Live Gemini tests, long-audio splitting, cleanup retries and offline Whisper.
- [x] Headline thumbnail composition with layout, contrast and colors.
- [x] Host-directed documentary production: registered storyboard visuals, optional local Piper narration, timing, scene assembly, background music, supplied timed subtitles and validated video output.
- [ ] Verify real Piper voice model, native Blender/Colab render adapters, generated visual integrations and continuous subject tracking. Host-provided/generated visual assets and manually imported renders are supported.

## Phase 4 — experiments and reliability

- [x] Offline balanced reproducible experiment plans.
- [x] Persistent upload recovery, job inspection, deferred execution and ambiguous-write reconciliation.
- [ ] Recurring workflow scheduler and job lifecycle administration.
- [ ] Live experiment policy approval, scheduling, statistical validation and winner application.
- [ ] Mandatory load, fault-injection and security testing; OS service setup.
- [ ] Live experiments remain disabled; derived growth metrics require project-specific policy approval and are disabled by default.

## Phase 5 — remote access

- [x] Experimental opt-in Streamable HTTP with Google OAuth proxy and owner subject.
- [x] Explicit remote tool allowlist; local filesystem operations remain local-only and remote provider writes are staged for exact owner approval.
- [x] HTTP host/origin validation, request bounds, aggregate rate limits, PKCE owner sessions and FastMCP encrypted OAuth persistence configuration.
- [x] Verified downstream client identity binding, owner subject enforcement, per-client grants and remote action-level restrictions.
- [x] Per-client temporary block/unblock and permanent revocation: DCR registration deletion, tracked downstream FastMCP grant termination and durable client tombstones. Google upstream app grants are intentionally not revoked per client because they may be shared by other downstream clients.
- [x] Browser channel linking with PKCE, verified owner identity, scope selection, a separate Google OAuth client and OS-keyring refresh-token storage.
- [x] Portal channel default selection, reauthorization and disconnect with unresolved-job/approval guard and OS-keyring cleanup. Google app-level consent is intentionally retained because it may be shared by other channels.
- [x] Owner session inventory/revoke-all and security audit activity.
- [ ] Live Google OAuth/token refresh and channel linking/disconnecting tests.
- [ ] Owner-facing Brand Account picker when one Google identity returns multiple YouTube channels; current discovery requires exactly one channel per authorization.
- [ ] Actual ChatGPT/Claude CIMD/DCR/private_key_jwt interoperability and account eligibility.
- [ ] Independent security review, authenticated load/fault-injection tests and production tunnel verification.
- [ ] OAuth protocol scopes per client and multi-tenant isolation; current per-client capabilities are enforced at the application tool boundary.

Do not expose remote HTTP before the security gate. No live YouTube changes were made by the implementation agent. The owner's downloaded OAuth client JSON belongs outside the repository.


## Phase 6 — research and competitive intelligence

- [x] Existing own-channel seven-day cohort outlier analysis (policy gated).
- [x] Public competitor audit, comparable age-band outlier engine (policy gated).
- [x] Optional licensed Keyword Tool adapter: YouTube estimated volume, monthly history, suggestions, related terms/questions when supported by provider.
- [x] Sample title-match competition proxy and volume/competition opportunity score (policy gated; volume needs provider).
- [x] High-view short-duration candidates from distinct channels; manual format verification.
- [x] Owner-managed watchlist and daily worker snapshots with bounded retention (policy gated).
- [x] Draft title comparison and explainable editorial SEO checklist.
- [ ] Live keyword provider credentials and contract verification, YouTube use-case approval, live data validation.
- [ ] True competitor historical backfill, independently verified Shorts classification and calibrated ranking forecasts are not available through the public API.


## Phase 7 — remote owner portal and OAuth hardening

- [x] Brand and public setup/privacy/terms pages; native FastMCP branded consent retains security binding.
- [x] Separate browser owner login with state, nonce, PKCE, verified Google identity and hashed expiring sessions.
- [x] Operator-selected capability ceiling, owner subject enforcement, per-client grants and observed client denylist.
- [x] Browser operation review and explicit approval with same-origin/CSRF protections and audit records.
- [x] Explicit signing key and framework-managed encrypted persistent token storage configuration.
- [x] Exact HTTPS origin, exact registered client callback allowlist, HTTP host/origin guard, bounded requests and aggregate rate limits.
- [x] ngrok and Cloudflare setup guides and a k6 discovery smoke-test script.
- [ ] Live OAuth exchange/refresh/revocation, private_key_jwt/CIMD and ChatGPT/Claude interoperability; verify with actual clients.
- [ ] Per-client OAuth protocol scope negotiation; current permissions are application-level grants under an operator-wide ceiling.
- [ ] Multi-user/tenant isolation, independent security review, comprehensive authenticated k6/load tests, provider policy and data-lifecycle review.
