"""Host-written storyboard to locally narrated documentary, without cloud AI calls."""
import math
import tempfile
from pathlib import Path

from yt_mcp.narration import narration_payload, render_narration
from yt_mcp.production import prepare_production, render_production, resolve
from yt_mcp.transcription import srt_time


def prepare_storyboard(assets, title, scenes, aspect, music_asset_id, music_volume,
                       rights_confirmed):
    if not 1 <= len(scenes) <= 60:
        raise ValueError("Use 1–60 scenes")
    render_scenes, scripts = [], []
    for scene in scenes:
        if set(scene) - {"visual_asset_id", "duration", "start", "motion", "fit",
                         "source_note", "narration_text"}:
            raise ValueError("Unsupported storyboard scene field")
        script = narration_payload(scene.get("narration_text", ""), rights_confirmed)
        automatic = "duration" not in scene
        render_scene = {k: v for k, v in scene.items() if k != "narration_text"}
        if automatic:
            render_scene["duration"] = 1
        render_scenes.append(render_scene)
        scripts.append({"narration": script, "automatic_duration": automatic})
    plan = prepare_production(assets, title, render_scenes, aspect, music_asset_id,
                              music_volume, None, rights_confirmed)
    return {"plan": plan, "scripts": scripts, "requires_editorial_review": True}


def storyboard_handler(assets):
    def execute(claim, lost):
        p = claim.payload
        plan = p["plan"]
        rendered = []
        notes = []
        timeline = 0.0
        for scene, script in zip(plan["scenes"], p["scripts"], strict=True):
            resolve(assets, scene["visual"])
            result = render_narration(assets, script["narration"], lost)
            duration = (math.ceil((result["duration_seconds"] + 0.3) * 30) / 30
                        if script["automatic_duration"] else scene["duration"])
            if duration > 600 or result["duration_seconds"] > duration + 0.05:
                raise ValueError("Narration exceeds scene duration; revise storyboard")
            rendered.append({"visual_asset_id": scene["visual"]["asset_id"], "duration": duration,
                             "start": scene["start"], "motion": scene["motion"],
                             "fit": scene["fit"], "source_note": scene["source_note"],
                             "narration_asset_id": result["asset_id"]})
            notes.append(f"{srt_time(timeline)} — {srt_time(timeline+duration)}\n"
                         f"{script['narration']['text']}\n")
            timeline += duration
            if timeline > (180 if plan["aspect"] == "portrait" else 3600):
                raise ValueError("Storyboard exceeds format duration cap")
        if plan["music"]:
            resolve(assets, plan["music"])
        final = prepare_production(
            assets, plan["title"], rendered, plan["aspect"],
            plan["music"]["asset_id"] if plan["music"] else None, plan["music_volume"], None, True,
        )
        with tempfile.TemporaryDirectory(dir=assets.root) as tmp:
            root = Path(tmp)
            output, info = render_production(assets, final, root, lost)
            transcript = root / "scene-transcript.txt"
            transcript.write_text("\n".join(notes), encoding="utf-8")
            if lost.is_set():
                raise RuntimeError("LEASE_LOST")
            video = assets.register(output)
            text = assets.register(transcript)
        return {"asset_id": video["id"], "transcript_asset_id": text["id"], **info,
                "narration_asset_ids": [scene["narration_asset_id"] for scene in rendered],
                "transcript_timing": "Scene-level, not word-aligned subtitles",
                "requires_editorial_review": True}
    return execute
