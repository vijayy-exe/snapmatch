"""Face detection and embedding.

Uses dlib: HOG detector, 5 point landmarks, ResNet 128d descriptor. These models
run on CPU, need no GPU, and the two model files used here are released by dlib's
author for any use (confirm before commercial launch, see docs/03-tech-stack.md).
The interface is small so it can be swapped for InsightFace or AWS Rekognition.
"""
from __future__ import annotations

import io
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image, ImageOps

from .config import settings

SHAPE_MODEL = "shape_predictor_5_face_landmarks.dat"
REC_MODEL = "dlib_face_recognition_resnet_model_v1.dat"


@dataclass
class DetectedFace:
    embedding: np.ndarray  # float32, shape (128,)
    box: tuple[int, int, int, int]  # left, top, right, bottom in original image pixels
    # Quality signals, used to decide whether this face is reliable enough to match
    # against at all (app/matching.py's gates, CHANGES_PHASE1_UPGRADE.md part 1).
    height_px: int = 0  # box height in *original* image pixels
    det_score: float = 0.0  # dlib detector confidence for this box
    sharpness: float = 0.0  # variance of Laplacian over the face crop, same metric as the selfie check

    @property
    def area(self) -> int:
        l, t, r, b = self.box
        return max(0, r - l) * max(0, b - t)


class FaceEngine:
    def __init__(self) -> None:
        import dlib  # imported lazily so the web app can start without it for docs work

        shape = settings.models_dir / SHAPE_MODEL
        rec = settings.models_dir / REC_MODEL
        if not shape.exists() or not rec.exists():
            raise RuntimeError(f"Face models missing in {settings.models_dir}. Run: python scripts/fetch_models.py")
        self._detector = dlib.get_frontal_face_detector()
        self._shape = dlib.shape_predictor(str(shape))
        self._rec = dlib.face_recognition_model_v1(str(rec))

    def detect(self, image: Image.Image, num_jitters: int = 1) -> list[DetectedFace]:
        """Every face in the image, with a quality signal per face.

        `num_jitters` is passed straight to dlib's descriptor: above 1 it averages
        that many slightly-perturbed crops, which is noticeably more stable but
        costs that many times the compute. Event photos keep 1; a selfie (the one
        vector everything is compared against) is worth paying more for -- see
        settings.selfie_jitters.
        """
        image = ImageOps.exif_transpose(image).convert("RGB")
        w, h = image.size
        scale = min(1.0, settings.max_detect_side / max(w, h))
        work = image.resize((int(w * scale), int(h * scale))) if scale < 1 else image
        arr = np.asarray(work)
        # run() rather than __call__() so we get the detector's confidence per box;
        # third arg is dlib's adjust_threshold, left at 0 (no shift).
        rects, scores, _ = self._detector.run(arr, settings.detect_upsample, 0)
        out: list[DetectedFace] = []
        gray = image.convert("L") if len(rects) else None  # converted once, not per face
        for rect, score in zip(rects, scores):
            shape = self._shape(arr, rect)
            vec = np.asarray(self._rec.compute_face_descriptor(arr, shape, num_jitters), dtype=np.float32)
            box = tuple(int(round(v / scale)) for v in (rect.left(), rect.top(), rect.right(), rect.bottom()))
            out.append(DetectedFace(  # type: ignore[arg-type]
                vec, box,
                height_px=max(0, box[3] - box[1]),
                det_score=float(score),
                sharpness=blur_score(gray_crop(gray, box)),
            ))
        return out

    def detect_bytes(self, data: bytes, num_jitters: int = 1) -> list[DetectedFace]:
        return self.detect(Image.open(io.BytesIO(data)), num_jitters=num_jitters)


@lru_cache(maxsize=1)
def get_engine() -> FaceEngine:
    return FaceEngine()


def to_bytes(vec: np.ndarray) -> bytes:
    return np.asarray(vec, dtype=np.float32).tobytes()


def from_bytes(data: bytes) -> np.ndarray:
    return np.frombuffer(data, dtype=np.float32)


def distances(query: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Euclidean distance from one vector to each row. dlib vectors match below about 0.6."""
    if matrix.size == 0:
        return np.zeros(0, dtype=np.float32)
    return np.linalg.norm(matrix - query, axis=1)


def gray_crop(gray: Image.Image | None, box: tuple[int, int, int, int]) -> np.ndarray:
    """Pixel array for one face's box out of an *already grayscale* image, clipped
    to its bounds. Split out of face_crop so a photo with several faces converts
    to grayscale once instead of once per face -- detect() now needs a sharpness
    score for every face, and a full-image convert("L") per face is expensive on
    a 10MB photo."""
    if gray is None:
        return np.zeros((0, 0), dtype=np.float32)
    w, h = gray.size
    left, top, right, bottom = box
    left, top = max(0, left), max(0, top)
    right, bottom = min(w, right), min(h, bottom)
    return np.asarray(gray.crop((left, top, right, bottom)), dtype=np.float32)


def face_crop(image: Image.Image, box: tuple[int, int, int, int]) -> np.ndarray:
    """Grayscale pixel array for one face's box, clipped to the image bounds."""
    return gray_crop(image.convert("L"), box)


def blur_score(crop: np.ndarray) -> float:
    """Variance of the Laplacian of a grayscale crop (NumPy only, no OpenCV/scipy): a
    standard, cheap blur measure -- sharp edges give a high variance, a blurry/flat
    image a low one. docs/14 "Matching rules" / docs/16 B7 use this for the selfie
    sharpness check. The 3x3 Laplacian kernel [[0,1,0],[1,-4,1],[0,1,0]] is applied by
    slicing instead of convolving, which is equivalent and much faster in NumPy."""
    if crop.shape[0] < 3 or crop.shape[1] < 3:
        return 0.0
    center = crop[1:-1, 1:-1]
    laplacian = (-4 * center + crop[:-2, 1:-1] + crop[2:, 1:-1] + crop[1:-1, :-2] + crop[1:-1, 2:])
    return float(laplacian.var())
