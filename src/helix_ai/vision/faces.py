"""Blur human faces in camera images before they are shown or stored (privacy on site).

Detector: YuNet (OpenCV Zoo, MIT licence, 230 KB ONNX), CPU, a few ms per frame. The model file is in
data/models/face/face_detection_yunet_2023mar.onnx. If it is missing, OpenCV's bundled Haar cascade is used instead,
which is weaker.

Faces are pixelated and then blurred, over a box padded by 25 %, so nothing recognisable is left. Labels are not
affected, so OCR still works on the blurred image.
"""
from __future__ import annotations

import threading
import time

import numpy as np

from ..config import REPO_ROOT

MODEL = REPO_ROOT / "data/models/face/face_detection_yunet_2023mar.onnx"
_lock = threading.Lock()
_det = None
_haar = None


def _detector():
    global _det, _haar
    import cv2
    with _lock:
        if _det is None and _haar is None:
            if MODEL.exists():
                _det = cv2.FaceDetectorYN.create(str(MODEL), "", (320, 320), score_threshold=0.6, nms_threshold=0.3, top_k=50)
            else:
                _haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    return _det, _haar


def detect(bgr: np.ndarray, side: int = 960, threshold: float = 0.35) -> list[list[float]]:
    """Face boxes as [x0, y0, x1, y1] in 0..1 of the image. 960 px and score 0.35 (~22 ms) so people in the
    background looking down are caught too (seen 12:01); the landmark check below drops hands and other non-faces."""
    import cv2
    H, W = bgr.shape[:2]
    s = min(1.0, side / max(W, H))
    small = cv2.resize(bgr, (int(W * s), int(H * s))) if s < 1 else bgr
    h, w = small.shape[:2]
    det, haar = _detector()
    boxes = []
    if det is not None:
        with _lock:  # the detector object is not thread-safe
            det.setInputSize((w, h))
            det.setScoreThreshold(threshold)
            _, faces = det.detect(small)
        for f in faces if faces is not None else []:
            x, y, bw, bh = f[:4]
            # landmarks: right eye, left eye, nose, mouth corners. A real face has its nose near the middle between
            # the eyes (0.0-0.2 of the eye distance, turned heads up to ~0.4); a hand on a trackpad scored 0.73 as a
            # "face" with its nose 0.59 eye distances off centre (12:01 photo)
            ex0, ex1, nx = f[4], f[6], f[8]
            eye_d = abs(ex1 - ex0)
            if eye_d < 1e-3 or abs(nx - (ex0 + ex1) / 2) > 0.45 * eye_d:
                continue
            boxes.append([float(x / w), float(y / h), float((x + bw) / w), float((y + bh) / h)])
    else:
        g = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        for (x, y, bw, bh) in haar.detectMultiScale(g, 1.1, 5, minSize=(24, 24)):
            boxes.append([float(x / w), float(y / h), float((x + bw) / w), float((y + bh) / h)])
    return [[float(max(0.0, a)), float(max(0.0, b)), float(min(1.0, c)), float(min(1.0, d))] for a, b, c, d in boxes]


def _pad(b: list[float], p: float = 0.25) -> list[float]:
    dw, dh = (b[2] - b[0]) * p, (b[3] - b[1]) * p
    return [max(0.0, b[0] - dw), max(0.0, b[1] - dh * 1.4), min(1.0, b[2] + dw), min(1.0, b[3] + dh)]  # more above: hair


def blur_bgr(bgr: np.ndarray, boxes: list[list[float]]) -> np.ndarray:
    import cv2
    H, W = bgr.shape[:2]
    out = bgr.copy()
    for b in boxes:
        x0, y0, x1, y1 = _pad(b)
        X0, Y0, X1, Y1 = int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)
        roi = out[Y0:Y1, X0:X1]
        if roi.size == 0:
            continue
        k = max(4, min(roi.shape[:2]) // 10)  # pixelate, then blur: not reversible, not recognisable
        tiny = cv2.resize(roi, (max(1, roi.shape[1] // k), max(1, roi.shape[0] // k)), interpolation=cv2.INTER_LINEAR)
        roi = cv2.resize(tiny, (roi.shape[1], roi.shape[0]), interpolation=cv2.INTER_NEAREST)
        out[Y0:Y1, X0:X1] = cv2.GaussianBlur(roi, (0, 0), sigmaX=max(3, k / 2))
    return out


def _overlaps(a: list[float], b: list[float]) -> bool:
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def blur_jpeg(data: bytes, quality: int = 85, protect: list[list[float]] | None = None, side: int = 960,
              threshold: float = 0.35) -> tuple[bytes, list[list[float]], float]:
    """(jpeg with faces blurred, face boxes, seconds). Returns the input unchanged when no face is found or on error,
    so a broken detector never blocks the camera feed. `protect`: text boxes (0..1) that must stay readable; a face
    box that would cover one is not blurred (a hand holding a label can look like a face to the detector)."""
    t0 = time.perf_counter()
    try:
        import cv2
        arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if arr is None:
            return data, [], time.perf_counter() - t0
        boxes = detect(arr, side, threshold)
        if protect:
            boxes = [b for b in boxes if not any(_overlaps(_pad(b), t) for t in protect)]
        if not boxes:
            return data, [], time.perf_counter() - t0
        ok, enc = cv2.imencode(".jpg", blur_bgr(arr, boxes), [cv2.IMWRITE_JPEG_QUALITY, quality])
        return (enc.tobytes() if ok else data), boxes, time.perf_counter() - t0
    except Exception:  # noqa: BLE001
        return data, [], time.perf_counter() - t0
