"""Face detection/embedding in a process pool (docs/11 architecture rule 2), so it uses
every core and never blocks a web request.

Two pools, not one: a one-process pool reserved for selfies, and a (cpu_count - 2, at
least 1) pool for indexing photos. A selfie landing while thousands of photos are
queued still gets its own free process immediately, rather than waiting in line behind
them -- this is the "keep at least one process free for selfies" option docs/11 allows.
Workers only compute (return embeddings/boxes/scores); the main process is the only one
that writes to SQLite, in app/matching.py.
"""
from __future__ import annotations

import asyncio
import io
import os
import logging
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass

from PIL import Image, ImageOps

from .config import settings
from .faces import get_engine, to_bytes

_photo_pool: ProcessPoolExecutor | None = None
_selfie_pool: ProcessPoolExecutor | None = None


def _worker_init() -> None:
    # Load the dlib models once per worker process, not once per task.
    get_engine()


def pool_sizes() -> tuple[int, int]:
    """(photo_workers, selfie_workers). Total is max(1, cpu_count - 1) the way docs/11
    specifies it, except selfies always get their own process even on a 1-2 core
    machine, where that means running one more process than the formula's total rather
    than leaving the photo pool with zero workers."""
    if settings.face_pool_workers:
        total = settings.face_pool_workers
    else:
        total = max(1, (os.cpu_count() or 2) - 1)
    selfie_workers = 1
    if settings.selfie_workers:
        selfie_workers = settings.selfie_workers
    elif settings.guest_path == "edge" and total >= 5:
        # On the edge, selfies arrive as a queue the laptop drains; two at a time halves the
        # wait in a rush (docs/20-edge.md) and still leaves most cores to the photos.
        selfie_workers = 2
    photo_workers = max(1, total - selfie_workers)
    return photo_workers, selfie_workers


_log = logging.getLogger("snapmatch.pool")
_pool_lock = threading.Lock()


def _broken(executor: ProcessPoolExecutor | None) -> bool:
    # ProcessPoolExecutor keeps itself unusable for good once one process has died.
    return executor is None or bool(getattr(executor, "_broken", False))


def _ensure_pools() -> tuple[ProcessPoolExecutor, ProcessPoolExecutor]:
    """The two pools, rebuilding either one if a process in it died (24 Dec 2026: a dead
    worker used to make every later selfie or photo fail until the app restarted)."""
    global _photo_pool, _selfie_pool
    with _pool_lock:
        photo_workers, selfie_workers = pool_sizes()
        if _broken(_photo_pool):
            if _photo_pool is not None:
                _log.warning("a photo worker died: starting a new photo pool")
                _photo_pool.shutdown(wait=False, cancel_futures=True)
            _photo_pool = ProcessPoolExecutor(max_workers=photo_workers, initializer=_worker_init)
        if _broken(_selfie_pool):
            if _selfie_pool is not None:
                _log.warning("a selfie worker died: starting a new selfie pool")
                _selfie_pool.shutdown(wait=False, cancel_futures=True)
            _selfie_pool = ProcessPoolExecutor(max_workers=selfie_workers, initializer=_worker_init)
        return _photo_pool, _selfie_pool


def warm() -> None:
    """Force both pools to exist and block until at least one worker in each has
    finished loading dlib's models, by running a trivial detection task and waiting
    for it (docs/15 "start the face process pool and warm the models... run on a tiny
    test image") -- called once by app.launcher before the dashboard opens, so the
    first real selfie of the event does not pay the model-load cost.

    Only guarantees the *first* worker per pool is warm, not every one of them: with
    several photo workers, submitting one task only occupies one. That is still worth
    doing because the selfie pool (the latency-sensitive one) always has exactly one
    worker, so this fully warms it; any remaining cold photo workers warm themselves
    on whichever real photo lands on them first, same as today.
    """
    photo_pool, selfie_pool = _ensure_pools()
    tiny = Image.new("RGB", (16, 16), color=(128, 128, 128))
    buf = io.BytesIO()
    tiny.save(buf, "JPEG")
    data = buf.getvalue()
    photo_pool.submit(_detect_selfie_task, data).result()
    selfie_pool.submit(_detect_selfie_task, data).result()


def shutdown() -> None:
    global _photo_pool, _selfie_pool
    if _photo_pool:
        _photo_pool.shutdown(wait=True, cancel_futures=True)
        _photo_pool = None
    if _selfie_pool:
        _selfie_pool.shutdown(wait=True, cancel_futures=True)
        _selfie_pool = None


@dataclass
class PhotoFace:
    embedding: bytes
    box: tuple[int, int, int, int]
    height_px: int = 0
    det_score: float = 0.0
    sharpness: float = 0.0


@dataclass
class SelfieResult:
    faces_found: int
    embedding: bytes | None = None
    box: tuple[int, int, int, int] | None = None
    height_px: int = 0
    blur_score: float = 0.0


def _detect_photo_task(path: str) -> list[PhotoFace]:
    """Runs in a worker process."""
    image = Image.open(path)
    faces = get_engine().detect(image)  # num_jitters stays 1 for event photos
    return [PhotoFace(to_bytes(f.embedding), f.box, height_px=f.height_px,
                      det_score=f.det_score, sharpness=f.sharpness) for f in faces]


def _detect_selfie_task(data: bytes) -> SelfieResult:
    """Runs in a worker process. Only ever returns a face when there is exactly one --
    docs/14: 'reject rather than guess the largest' when more than one face is found."""
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    # Jittered descriptor for selfies only: this is the vector every event photo is
    # compared against for the life of the event, so averaging several perturbed
    # crops here buys stability everywhere downstream for one guest's worth of CPU.
    faces = get_engine().detect(image, num_jitters=settings.selfie_jitters)
    if len(faces) != 1:
        return SelfieResult(faces_found=len(faces))
    face = faces[0]
    return SelfieResult(faces_found=1, embedding=to_bytes(face.embedding), box=face.box,
                        height_px=face.height_px, blur_score=face.sharpness)


async def detect_selfie(data: bytes) -> SelfieResult:
    loop = asyncio.get_running_loop()
    for attempt in (1, 2):
        _, selfie_pool = _ensure_pools()
        try:
            return await loop.run_in_executor(selfie_pool, _detect_selfie_task, data)
        except BrokenProcessPool:
            # The worker died under this selfie (or just before). Once more on a new pool;
            # a selfie that kills the worker twice is reported to the guest as an error.
            if attempt == 2:
                raise
    raise AssertionError("unreachable")


async def detect_photo_async(path: str) -> list[PhotoFace]:
    photo_pool, _ = _ensure_pools()
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(photo_pool, _detect_photo_task, path)


def submit_photo(path: str):
    """Non-blocking: returns a concurrent.futures.Future right away. Submit every photo
    in a batch with this *before* reading any .result(), so they actually run in
    parallel across photo_workers processes -- submitting one and immediately blocking
    on its result (as detect_photo_sync does) defeats the whole point of a multi-worker
    pool, since nothing else gets dispatched while you wait."""
    photo_pool, _ = _ensure_pools()
    return photo_pool.submit(_detect_photo_task, path)


def detect_photo_sync(path: str) -> list[PhotoFace]:
    """Blocking, one photo at a time -- for callers that only have one photo (tests,
    a single retry). app/matching.py's batch path uses submit_photo directly instead,
    so a backlog actually uses every photo worker at once."""
    return submit_photo(path).result()
