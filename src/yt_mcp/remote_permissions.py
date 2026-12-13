"""Explicit operator capabilities and action-level remote safety restrictions."""
GROUPS = {
    "research:read": frozenset({
        "yt_research_topic", "yt_research_niches", "yt_research_channels",
        "yt_competitor_videos", "yt_popular_videos", "yt_competitor_audit",
        "yt_find_viral_shorts", "yt_competitor_outliers", "yt_seo_audit", "yt_title_analysis",
    }),
    "analytics:read": frozenset({"yt_analytics", "yt_growth_context", "yt_growth_reach",
                                 "yt_compare_growth_cohort"}),
    "channel:read": frozenset({"yt_list_channels", "yt_channel_profile", "yt_list_playlists",
                               "yt_list_comments", "yt_list_captions", "yt_list_videos", "yt_get_video"}),
    "keyword:read": frozenset({"yt_keyword_research", "yt_keyword_opportunity"}),
    "media:read": frozenset({"yt_list_assets", "yt_view_thumbnail", "yt_validate_media",
                             "yt_validate_branding", "yt_metadata_context", "yt_shorts_context"}),
    "media:generate": frozenset({"yt_render_short", "yt_render_shorts_batch", "yt_extract_media",
                                 "yt_compose_thumbnail", "yt_design_thumbnail", "yt_compose_branding",
                                 "yt_generate_narration", "yt_render_production",
                                 "yt_render_narrated_storyboard"}),
    "videos:write": frozenset({"yt_prepare_video_update", "yt_prepare_media_write"}),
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

REMOTE_ACTIONS = {
    "yt_prepare_comment": frozenset({"reply"}),
    "yt_prepare_playlist": frozenset({"create", "update", "add", "reorder"}),
    "yt_prepare_media_write": frozenset({"thumbnail", "caption_insert", "caption_replace"}),
    "yt_prepare_branding_asset": frozenset({"banner_set", "watermark_set"}),
}


def capabilities(value: str | None) -> frozenset:
    if value is None:
        return DEFAULT
    selected = frozenset(x.strip() for x in value.split(",") if x.strip())
    if selected - GROUPS.keys():
        raise ValueError("Unknown remote capability")
    return selected


def allowed_tools(selected):
    if selected - GROUPS.keys():
        raise ValueError("Unknown remote capability")
    return CORE.union(*(GROUPS[key] for key in selected))


def assert_remote_action(remote, tool, action):
    if remote and action not in REMOTE_ACTIONS.get(tool, frozenset()):
        raise ValueError("This operation is not available through remote MCP")
