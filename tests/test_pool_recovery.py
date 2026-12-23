"""A dead face worker must not stop every later selfie or photo (found 24 Dec 2026).

ProcessPoolExecutor marks itself broken for good when one of its processes dies (out of
memory on a huge photo, a crash inside dlib, kill -9). The pools were never rebuilt, so
after one such death every selfie failed until the app was restarted.
"""
from __future__ import annotations

import asyncio
import os
import signal
import time

from app import pool
from tests.conftest import FIXTURES


def _kill_one_worker(executor) -> None:
    pid = executor.submit(os.getpid).result(timeout=60)
    os.kill(pid, signal.SIGKILL)
    time.sleep(1.0)


def test_selfies_work_again_after_a_selfie_worker_dies():
    pool.shutdown()
    _, selfie_pool = pool._ensure_pools()
    _kill_one_worker(selfie_pool)
    data = (FIXTURES / "obama.jpg").read_bytes()
    result = asyncio.run(pool.detect_selfie(data))
    assert result.faces_found == 1
    pool.shutdown()


def test_photos_work_again_after_a_photo_worker_dies():
    pool.shutdown()
    photo_pool, _ = pool._ensure_pools()
    _kill_one_worker(photo_pool)
    faces = pool.detect_photo_sync(str(FIXTURES / "obama.jpg"))
    assert len(faces) == 1
    pool.shutdown()


def test_a_photo_that_kills_the_worker_is_set_aside_and_the_rest_are_done(db, monkeypatch):
    """Batch of three, one poisonous: the other two are searched, the bad one is failed with
    a reason after it broke the worker twice on its own, and nothing loops forever."""
    from concurrent.futures import Future
    from concurrent.futures.process import BrokenProcessPool

    from app import matching
    from app.db import Photo
    from tests.conftest import make_event, make_organiser

    make_organiser(db)
    event = make_event(db)
    db.commit()
    from app import importing
    ids = []
    for name in ("obama.jpg", "biden.jpg", "two_people.jpg"):
        importing.import_photo_bytes(db, event, (FIXTURES / name).read_bytes(), name)
    ids = [p.id for p in db.query(Photo).filter(Photo.event_id == event.id).order_by(Photo.id)]
    poison = ids[1]
    real_submit = pool.submit_photo
    by_path = {}
    for p in db.query(Photo).filter(Photo.id.in_(ids)):
        by_path[str(matching.storage.photo_path(p.event_id, p.storage_key, "original"))] = p.id

    def submit(path):
        if by_path.get(path) == poison:
            f = Future()
            f.set_exception(BrokenProcessPool("worker died"))
            return f
        # In a real batch the pool breaks for everyone in flight: fail the others too
        # while the poison is in the same batch.
        return real_submit(path)

    monkeypatch.setattr(pool, "submit_photo", submit)
    monkeypatch.setattr(matching, "_isolate_until", 0.0)
    matching._pool_deaths.clear()
    for _ in range(6):
        matching.process_pending(db)
    db.expire_all()
    status = {p.id: (p.status, p.error) for p in db.query(Photo).filter(Photo.id.in_(ids))}
    assert status[ids[0]][0] == "done" and status[ids[2]][0] == "done"
    assert status[poison][0] == "failed" and "set aside" in status[poison][1]
    pool.shutdown()


def test_photo_files_are_written_under_a_temporary_name_first(monkeypatch, tmp_path):
    """A crash mid-write must not leave a cut-off file under the real name."""
    from app import storage
    from PIL import Image
    img = Image.new("RGB", (50, 50), "red")
    target = tmp_path / "web.jpg"
    seen = []
    real = Image.Image.save

    def spy(self, fp, *a, **k):
        seen.append(str(fp))
        raise OSError("disk pulled out mid-write")
    monkeypatch.setattr(Image.Image, "save", spy)
    try:
        storage._save_jpeg(img, target, 80)
    except OSError:
        pass
    monkeypatch.setattr(Image.Image, "save", real)
    assert seen and seen[0].endswith(".web.jpg.tmp")
    assert not target.exists()
    storage._save_jpeg(img, target, 80)
    assert target.exists() and not (tmp_path / ".web.jpg.tmp").exists()
