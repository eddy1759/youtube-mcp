"""Channel metadata updates preserve writable fields; translations come from the host AI."""
import re

from yt_mcp.mutations import ensure_live, write
from yt_mcp.upload import ReconciliationRequired

BRANDING = ("description", "keywords", "country", "defaultLanguage",
            "trackingAnalyticsAccountId", "unsubscribedTrailer")
LANGUAGE = re.compile(r"[A-Za-z]{2,8}(?:-[A-Za-z0-9]{1,8}){0,4}", re.ASCII)


def get_profile(api, token, channel):
    result = api.read("channels.list", token, {
        "part": "snippet,statistics,brandingSettings,localizations,status",
        "id": channel["youtube_id"],
    })
    items = result.get("items", [])
    if len(items) != 1 or items[0]["id"] != channel["youtube_id"]:
        raise ValueError("CHANNEL_NOT_FOUND")
    return items[0]


def branding_snapshot(profile):
    settings = profile.get("brandingSettings", {}).get("channel", {})
    return {key: settings[key] for key in BRANDING if key in settings}


def branding_change(profile, changes):
    if not changes or set(changes) - set(BRANDING):
        raise ValueError("Unsupported branding patch")
    before = branding_snapshot(profile)
    after = {**before, **changes}
    if len(after.get("description", "")) > 1000 or len(after.get("keywords", "")) > 500:
        raise ValueError("Channel description or keywords exceeds limit")
    if "country" in changes and not re.fullmatch(r"[A-Z]{2}", changes["country"]):
        raise ValueError("Country must be a two-letter uppercase code")
    if "defaultLanguage" in changes and not LANGUAGE.fullmatch(changes["defaultLanguage"]):
        raise ValueError("Invalid language")
    if "defaultLanguage" not in after and profile.get("snippet", {}).get("defaultLanguage"):
        after["defaultLanguage"] = profile["snippet"]["defaultLanguage"]
    return {"part": "brandingSettings", "before": before, "after": after}


def localization_change(resource, translations: dict, *, channel: bool = False):
    if not translations or len(translations) > 50:
        raise ValueError("Provide 1–50 localized title/description pairs")
    if not resource.get("snippet", {}).get("defaultLanguage"):
        raise ValueError("Set a default language before adding translations")
    before = resource.get("localizations", {})
    after = dict(before)
    for language, value in translations.items():
        if not LANGUAGE.fullmatch(language) or set(value) != {"title", "description"}:
            raise ValueError("Invalid localization schema")
        title, description = value["title"], value["description"]
        if not title.strip() or len(title) > 100 or any(c in title for c in "<>"):
            raise ValueError("Invalid localized title")
        max_description = 1000 if channel else 5000
        if len(description.encode("utf-8")) > max_description or any(c in description for c in "<>"):
            raise ValueError("Invalid localized description")
        after[language] = value
    return {"part": "localizations", "before": before, "after": after}


def execute_branding(api, token, channel, p, lost):
    profile = get_profile(api, token, channel)
    part = p["part"]
    if part == "brandingSettings":
        current = branding_snapshot(profile)
        after = {"channel": p["after"]}
        trailer = p["after"].get("unsubscribedTrailer")
        if trailer and trailer != current.get("unsubscribedTrailer"):
            api.owned_video(token, channel, trailer)
    elif part == "status":
        current = {k: profile["status"][k] for k in ("selfDeclaredMadeForKids",)
                   if k in profile.get("status", {})}
        after = p["after"]
    elif part == "localizations":
        current = profile.get("localizations", {})
        after = p["after"]
    else:
        raise ValueError("Unsupported channel part")
    if current != p["before"]:
        raise ReconciliationRequired("CHANNEL_CHANGED_SINCE_APPROVAL")
    ensure_live(lost)
    result = write(api, token, "channels.update", {"part": part},
                   {"id": channel["youtube_id"], part: after},
                   headers={"If-Match": profile["etag"]} if profile.get("etag") else None)
    return {"status": "updated", "provider_response": result}
