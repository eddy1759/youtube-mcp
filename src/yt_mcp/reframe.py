"""Optional offline face-guided framing. No identity recognition or cloud AI."""
import shutil
import statistics
import subprocess
from pathlib import Path


def crop_position(centers: list[tuple[float, float]], aspect: float) -> tuple[float, float]:
    if not centers:
        return 0.5, 0.5
    x = statistics.median(point[0] for point in centers)
    y = statistics.median(point[1] for point in centers)
    target = 1080 / 1920
    visible_x = min(1.0, target / aspect)
    visible_y = min(1.0, aspect / target)

    def position(center, visible):
        if visible >= 1:
            return 0.5
        return max(0.0, min(1.0, (center - visible / 2) / (1 - visible)))

    return position(x, visible_x), position(y, visible_y)


def auto_focus(source: Path, start: float, end: float, lost) -> dict:
    try:
        import cv2
        import numpy as np
    except ImportError:
        return {"focus_x": 0.5, "focus_y": 0.5, "method": "center_fallback",
                "reason": "Install optional shorts-auto extra"}
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("FFMPEG_NOT_INSTALLED")
    detector = cv2.CascadeClassifier(str(Path(cv2.data.haarcascades) /
                                        "haarcascade_frontalface_default.xml"))
    if detector.empty():
        raise RuntimeError("FACE_DETECTOR_UNAVAILABLE")
    centers = []
    aspect = 1.0
    for fraction in (0.1, 0.3, 0.5, 0.7, 0.9):
        if lost.is_set():
            raise RuntimeError("LEASE_LOST")
        result = subprocess.run(
            [exe, "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
             "-format_whitelist", "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm",
             "-ss", str(start + fraction * (end-start)), "-i", str(source),
             "-map", "0:v:0", "-frames:v", "1", "-vf", "scale=640:-2",
             "-f", "image2pipe", "-vcodec", "png", "pipe:1"],
            capture_output=True, check=True, timeout=30,
        )
        frame = cv2.imdecode(np.frombuffer(result.stdout, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
        if frame is None:
            continue
        height, width = frame.shape[:2]
        aspect = width / height
        faces = detector.detectMultiScale(frame, scaleFactor=1.1, minNeighbors=5,
                                          minSize=(30, 30))
        if len(faces):
            x, y, w, h = max(faces, key=lambda box: box[2] * box[3])
            centers.append(((x + w/2) / width, (y + h/2) / height))
    x, y = crop_position(centers, aspect)
    return {"focus_x": x, "focus_y": y,
            "method": "sampled_face_focus" if centers else "center_fallback",
            "samples_with_faces": len(centers),
            "note": "Static crop per clip; review multi-subject and scene-changing footage."}
