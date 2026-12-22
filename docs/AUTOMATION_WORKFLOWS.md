# Automation workflows

These tools are implemented in the local-first MCP. Provider-side effects require owner approval. Code passing mocked tests does not establish live YouTube authorization or publication eligibility.

## Unified publishing

Register the source video, optional thumbnail and caption files using the existing asset CLI. Call yt_prepare_publish_workflow with video asset ID, title, description, tags, category ID, audience and synthetic-media disclosure, idempotency key, channel alias, final privacy, optional future timezone-aware publish_at, thumbnail asset ID, captions and playlist IDs. Use privacy=private with publish_at for scheduling. Default privacy is private. The owner must approve the resulting plan once in the terminal. Use yt_publish_workflow_status to inspect upload, step state and final status.

The worker uploads privately, waits for processing, sets the thumbnail, inserts caption tracks, waits for serving captions, adds to existing owned playlists, rechecks metadata and sets visibility last. It verifies the provider's final visibility or scheduled timestamp. Confirmed upload offsets and post-upload steps are persisted. Explicit quota rejection defers work. Any other explicit rejection fails the job but keeps finished steps, so the owner can fix the cause and retry. Unknown write outcomes stop for reconciliation and are never blindly repeated. A 24-hour post-upload review deadline bounds polling.

Owner controls:

```powershell
uv run yt-mcp publishing status JOB_ID
uv run yt-mcp publishing pause JOB_ID
uv run yt-mcp publishing resume JOB_ID
uv run yt-mcp publishing cancel JOB_ID
uv run yt-mcp publishing retry JOB_ID
```

Pause/cancel operate only at pending boundaries, not during active HTTP requests. Cancel does not delete an existing private upload or roll back completed provider effects. Retry refuses uncertain upload initialization or in-flight writes. Inspect YouTube Studio and reconcile manually if needed. Do not create a second upload job merely because an existing outcome is uncertain.

## Faceless production

The host AI writes the script and storyboard, researches factual claims, and creates or selects rights-cleared visuals. The MCP assembles registered assets locally. Each scene requires a visual asset ID and provenance note. Supported inputs: JPEG/PNG and common video containers; WAV/MP3/M4A narration and music. No arbitrary shell commands or FFmpeg expressions are exposed.

Call yt_render_production with a title, scenes, rights_confirmed=true, unique idempotency key and aspect=landscape or portrait. Scenes have visual_asset_id, duration (seconds), source_note, optional start, motion (still/zoom_in for images), fit (crop/pad), and narration_asset_id. Optional music_asset_id, music_volume and caption_asset_id apply to the full timeline. Outputs are validated MP4 assets.

For local script-to-narration, install the optional Piper dependency and a licensed voice model with its matching .onnx.json file. Use an absolute model path:

```powershell
uv sync --extra narration --extra shorts-auto
$env:YT_MCP_PIPER_MODEL = "C:\\Voices\\voice.onnx"
uv run --extra narration --extra shorts-auto yt-mcp-worker
```

Configure the same model environment variable and dependency extra for the MCP host launch. Model binaries are not shipped or downloaded automatically. The tool binds hashes of the configured voice and model config to the job. Use yt_generate_narration for standalone speech, or yt_render_narrated_storyboard for a single job synthesizing all scene scripts and assembling the video. Example scene:

```json
{"visual_asset_id":"REGISTERED_IMAGE_ID","source_note":"Original generated illustration","narration_text":"The story begins here.","motion":"zoom_in"}
```

Duration can be omitted in the narrated storyboard tool; the measured narration duration determines scene timing. The returned scene transcript is scene-level, not word-aligned subtitles. Use existing transcription tools to obtain timed subtitles and render with a supplied caption asset if required. Review narration pronunciation, rights, factual claims, visuals, and final output before publication. Native Blender/Colab integrations are not included; register exported renders from those tools as ordinary media assets.

Use yt_design_thumbnail with a registered source image, short headline, left/right layout and hex colors. Inspect the generated image with yt_view_thumbnail. Host AI can choose between variants. Video and thumbnail are then passed to the unified publishing plan for owner approval.

## Advanced growth

yt_growth_context returns current and prior equal-length periods, official performance and engagement metrics, search and traffic sources, audience reports, and video-level retention where available. Results distinguish unavailable reports from zero values. It uses completed Pacific-time date windows of at most 90 days. The host interprets the evidence and proposes editorial actions; it must not invent search demand or revenue.

Enable YouTube Reporting API and create a channel_reach_basic_a1 report job through the existing reporting workflow. Once YouTube generates a report, call yt_growth_reach with job_id, report_id, optional video_id and pagination. It returns original official thumbnail impressions and CTR values, not fabricated or recalculated metrics.

yt_compare_growth_cohort is disabled by default. It compares 5–20 distinct, manually matched owned public videos in the same format (shorts or long_form) using seven complete Pacific-time days after publication, with reporting lag. It calculates median-relative and robust outlier metrics and observational six-hour publishing-time bins only with adequate sample sizes. No direct audience-online times, causal predictions or competitor revenue estimates are provided.

Only after actual YouTube approval for the project's intended derived-metric use case, the owner can create a private local JSON attestation file with project_id, approval_reference, owner_attests_approved=true, approved_capabilities=["owned_video_cohort"], and review_expires_on (ISO date). Set YT_MCP_DERIVED_METRICS_APPROVAL_FILE to its absolute path in the MCP launch environment. The configuration is an owner attestation, not permission issued or independently verified by the MCP. Do not enable it without the required approval. The gate fails closed on missing, wrong-project, expired or incomplete configuration. See https://developers.google.com/youtube/terms/derived-metrics-policy and https://developers.google.com/youtube/terms/developer-policies-guide.

All new workflow tools remain local-only. No remote publication or arbitrary code execution is enabled. A host AI is still required for creative and analytical reasoning; no general-purpose AI API key is required. Live Google OAuth, publishing, Piper model synthesis and remote deployment require owner-side verification.
