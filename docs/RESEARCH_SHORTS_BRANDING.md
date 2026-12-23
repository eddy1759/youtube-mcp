# Research, Shorts and branding

All tools share existing SQLite, quota and authorization layers. No general-purpose AI API is needed. The MCP returns evidence and executes jobs; the host supplies editorial reasoning.

## Research

Example tool input:
```json
{"queries":["historical mysteries","archaeology discoveries","forgotten civilizations"],"region":"US","language":"en","published_after":"2026-09-01T00:00:00Z","max_results":10,"orders":["viewCount","date"]}
```

Call yt_research_niches, then use yt_research_channels to find comparable creators, yt_competitor_videos to inspect their public uploads, and yt_research_topic with pagination or date/duration filters. yt_popular_videos retrieves the official mostPopular chart, which covers only music, movies and gaming, not general trends. A five-query two-order comparison uses ten search calls plus hydration requests. No raw YouTube API data is persisted by these tools.

Ask the host to describe repeated editorial questions, identify hypotheses for underserved content and suggest video ideas with references to the sampled videos. Do not claim measured search volume, total supply, competitor RPM, or custom derived scores. YouTube requires applicable approval before additional API-derived metrics may be generated.

## Shorts

Call yt_shorts_context with a registered video and a timestamped SRT/VTT asset. Use the transcript and actual duration to choose moments. Example yt_render_shorts_batch input:
```json
{"asset_id":"REGISTERED_VIDEO_ID","segments":[{"start":12,"end":46,"focus_x":0.5},{"start":88,"end":120}],"framing":"crop","caption_asset_id":"REGISTERED_CAPTION_ID","idempotency_key":"shorts-batch-001"}
```

The batch is atomically queued; retrying the same key and payload returns the original job IDs. Each clip is independently rendered to 1080x1920 H.264 MP4 with optional audio and clipped/rebased subtitles. Clips are bounded by source duration and a 180-second maximum. Use framing=pad for full source visibility, crop for an explicit focal point, auto for optional local sampled face detection. Install uv sync --extra shorts-auto for OpenCV. The auto mode reports center fallback on face-free footage. It uses one crop per segment, not identity recognition or dynamic tracking. Captions need FFmpeg libass.

Inspect each child result; review captions and visual crop before approving private upload. YouTube determines actual Shorts classification and copyright eligibility.

## Branding

Register an image through the local CLI. Call yt_compose_branding(kind=banner/watermark/profile), then yt_validate_branding. Banner composition outputs 2560x1440; keep text inside the centered safe area. Watermark composition outputs 150x150 PNG and preserves transparency. Profile composition outputs an 800x800 Studio-ready square.

Prepare yt_prepare_branding_asset with action=banner_set, watermark_set, or watermark_unset, and a unique idempotency key. Banner and watermark set require registered asset ID. Watermark timing supports offsetFromStart and offsetFromEnd, offsets in milliseconds and optional duration. Inspect and approve the operation using the CLI, then query the worker job. Banner writes use the current direct channelBanners.insert endpoint; watermark writes use multipart media upload. All operations reserve quota. An ambiguous provider response requires reconciliation rather than blind replay.

Channel title, handle and profile photo are Studio-only changes. Other supported channel metadata, trailer, localization and audience changes use separate approved tools. No live channel is modified by automated tests.

## Official references

- https://developers.google.com/youtube/data/reference/rest/v3/search/list
- https://developers.google.com/youtube/terms/derived-metrics-policy
- https://support.google.com/youtube/answer/15424877
- https://developers.google.com/youtube/data/reference/rest/v3/channelBanners/insert
- https://developers.google.com/youtube/data/reference/rest/v3/watermarks/set
- https://developers.google.com/youtube/data/reference/rest/v3/channels/update
