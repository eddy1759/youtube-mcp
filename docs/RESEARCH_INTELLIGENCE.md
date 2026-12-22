# Phase 6: research intelligence

All new tools are local-only. They use the existing Google Desktop OAuth connection for official YouTube reads. They do not require an LLM API key. The connected host supplies editorial judgment and generates original draft title ideas.

## Keyword intelligence

Optional Keyword Tool API subscription with YouTube access: https://keywordtool.io/api. Store the key through the local owner CLI, never in GitHub or a host prompt.

    uv run yt-mcp keywords set-key

Set YT_MCP_ENABLE_KEYWORD_PROVIDER=1 in the MCP server launch environment to permit metered provider calls. Remove the key with uv run yt-mcp keywords remove-key. The server sends only requested keyword strings and localization to the fixed Keyword Tool endpoint; no YouTube OAuth token is sent. Provider metrics are estimates, not exact official YouTube searches. Missing metrics remain null. Country selects the volume market; language shapes suggestions. Provider entitlement determines supported suggestion types.

- yt_keyword_research: keywords (1–50), country=US, language=en, kind=volume/suggestions/related/questions/prepositions. For suggestions use one seed. Returns estimated average monthly searches and available dated monthly history. Without opt-in/key returns PROVIDER_NOT_CONFIGURED.
- yt_keyword_opportunity: keyword, country, language, scoring=false. Always returns official ranked search evidence and optional provider estimate. Scoring=true requires actual use-case approval. Competition proxy is the percentage of returned titles containing the normalized exact phrase (at least 10 titles). Opportunity = min(100, 20*log10(1+estimated_volume)) * (1-competition/100). These are local heuristic scores, not true organic difficulty or vidIQ formulas. Missing volume or insufficient sample prevents opportunity scoring. Paid ad competition is not substituted for organic competition.

## Competitors and Shorts

- yt_competitor_audit(identity, pages=1): channel ID or @handle, up to three pages of public uploads, public stats and dates. The host reviews editorial patterns.
- yt_competitor_outliers(identity, format_label, verified_video_ids, pages=3): only after approval, compares manually format-matched uploads in broad age bands, using leave-one-out median and MAD. Requires at least five baseline videos. Public lifetime views are not private first-week views. No competitor retention or revenue data.
- yt_compare_growth_cohort: existing own-channel outliers, seven complete post-publish days, policy gated.
- yt_find_viral_shorts(query, days=30, min_views=10000, limit=20): high-view candidates at most 180 seconds, distinct creators within each page. Optional verified_video_ids marks only manually verified Shorts; duration is not proof of Shorts status. Check the actual YouTube Shorts surface manually. A high-view candidate is not necessarily a channel outlier.

## Tracking

After obtaining actual permission, owner CLI:

    uv run yt-mcp competitors watch UC_CHANNEL_ID --retention-days 30
    uv run yt-mcp competitors list
    uv run yt-mcp competitors unwatch UC_CHANNEL_ID

The worker queues one snapshot per UTC day per watch entry; it checks every five minutes between jobs. No retroactive data or guarantees of collection while offline. Failed daily collection is not backfilled. Up to 25 channels per connected owner, up to 30 days by default, or 365 with separate extended-storage approval. Hidden subscribers are null. Snapshot cleanup runs at worker checks, server startup and history reads. An approval file that has expired or no longer lists the capability deletes snapshots immediately; a missing or unreadable file only blocks access and leaves the age limit in force, so unwatch channels to delete history when removing the file; keep worker running for periodic deletion and include backups in retention obligations. Unwatch cascades snapshot deletion. yt_competitor_watchlist and yt_competitor_history return watch entries and observed statistics.

## SEO and titles

yt_seo_audit scores original draft metadata 0–100 based on validation, keyword phrase presence, editorial length, opening description, substantive context and relevant tag phrase. yt_title_analysis ranks up to 20 original title drafts by explicit keyword and readability-length checks. These are editorial checklists, not predictions of ranking, clicks or actual relevance. Host generates truthful creative alternatives. Do not use API-derived content as draft inputs without required policy approval.

## Policy

See https://developers.google.com/youtube/terms/derived-metrics-policy and https://developers.google.com/youtube/terms/developer-policies-guide. Existing YT_MCP_DERIVED_METRICS_APPROVAL_FILE is an owner attestation, not a grant. Obtain actual approval for each intended use case and configure only approved capabilities: owned_video_cohort, competitor_outliers, keyword_competition, competitor_history, extended_statistics_storage. The code fails closed on missing/wrong-project/expired attestation. No unapproved calculation or long-term history is enabled by default. No scraping, no private vidIQ API, no automatic paid API enrollment. Live verification remains required.
