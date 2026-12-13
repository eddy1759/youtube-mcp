"""Explicit operator capabilities; never infer permission from tool-name prefixes."""
GROUPS = {
    "research:read": frozenset({
        "yt_research_topic", "yt_research_niches", "yt_research_channels",
        "yt_competitor_videos", "yt_popular_videos", "yt_competitor_audit",
        "yt_find_viral_shorts", "yt_competitor_outliers", "yt_seo_audit", "yt_title_analysis",
    }),
    "analytics:read": frozenset({"yt_analytics", "yt_growth_context", "yt_growth_reach",
                                 "yt_compare_growth_cohort", "yt_list_reporting", "yt_get_report_rows"}),
    "channel:read": frozenset({"yt_list_channels", "yt_channel_profile", "yt_list_playlists",
                               "yt_list_comments", "yt_list_captions", "yt_list_videos", "yt_get_video"}),
    "keyword:read": frozenset({"yt_keyword_research", "yt_keyword_opportunity"}),
    "media:read": frozenset({"yt_list_assets", "yt_view_thumbnail", "yt_validate_media",
                             "yt_validate_branding", "yt_metadata_context", "yt_shorts_context"}),
    "media:generate": frozenset({"yt_render_short", "yt_render_shorts_batch", "yt_extract_media",
                                 "yt_compose_thumbnail", "yt_design_thumbnail", "yt_compose_branding",
                                 "yt_generate_narration", "yt_render_production",
                                 "yt_render_narrated_storyboard"}),
    "videos:write": frozenset({"yt_prepare_video_update", "yt_prepare_media_write",
                               "yt_prepare_localizations"}),
    "videos:publish": frozenset({"yt_prepare_private_upload", "yt_prepare_publish_workflow",
                                 "yt_prepare_visibility"}),
    "channel:write": frozenset({"yt_prepare_branding", "yt_prepare_branding_asset",
                                "yt_prepare_channel_audience", "yt_prepare_playlist",
                                "yt_prepare_comment"}),
    "workflows:read": frozenset({"yt_get_job", "yt_get_job_result", "yt_list_jobs",
                                 "yt_get_upload_progress", "yt_publish_workflow_status"}),
}
CORE = frozenset({"yt_health", "yt_get_quota", "yt_preview_metadata"})
DEFAULT = frozenset({"research:read", "channel:read"})


def capabilities(value: str | None) -> frozenset:
    if value is None:
        return DEFAULT
    selected = frozenset(x.strip() for x in value.split(",") if x.strip())
    if selected - GROUPS.keys():
        raise ValueError("Unknown remote capability")
    return selected


def allowed_tools(selected):
    return CORE.union(*(GROUPS[key] for key in selected))


def allowed_arguments(name, arguments, selected):
    # Existing yt_analytics supports monetary presets. Never infer permission from its name.
    if name == "yt_analytics":
        return arguments.get("preset") not in ("revenue_daily",)
    # Arbitrary report jobs may contain revenue; expose only to operators explicitly
    # enabling an analytics profile after reviewing the connected report inventory.
    if name in ("yt_get_report_rows", "yt_list_reporting"):
        return False
    if name == "yt_prepare_playlist":
        return arguments.get("action") != "delete"
    if name == "yt_prepare_comment":
        return arguments.get("action") == "reply"
    if name == "yt_prepare_media_write":
        return arguments.get("action") in ("thumbnail", "caption_insert", "caption_replace")
    if name == "yt_prepare_branding_asset":
        return arguments.get("action") in ("banner_set", "watermark_set")
    return True
