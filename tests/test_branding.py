from yt_mcp.branding import branding_change, localization_change


def test_branding_preserves_unrelated_writable_properties():
    profile = {"brandingSettings": {"channel": {"description": "old", "keywords": "history",
              "defaultLanguage": "en", "title": "read-only"}}}
    result = branding_change(profile, {"description": "new"})
    assert result["after"] == {"description": "new", "keywords": "history", "defaultLanguage": "en"}


def test_localizations_merge_existing_language():
    profile = {"snippet": {"defaultLanguage": "en"},
               "localizations": {"fr": {"title": "Bonjour", "description": "Texte"}}}
    result = localization_change(profile, {"de": {"title": "Hallo", "description": "Text"}})
    assert set(result["after"]) == {"fr", "de"}
