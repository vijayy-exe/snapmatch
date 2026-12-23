"""Stream a zip as it is built, holding only the entry being written in memory.

``zipfile`` needs a file it can seek back into (to fill in the CRC and size after an
entry is written). The three places that stream zips used one ever-growing BytesIO for
that, so a guest saving 500 photos kept the whole zip in RAM until the download ended,
and a full event export could not fit at all. This sink only keeps the bytes that have
not been handed to the client yet.
"""
from __future__ import annotations

import io
import zipfile
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

Source = bytes | str | Path | Callable[[], bytes]


class _Sink(io.RawIOBase):
    def __init__(self) -> None:
        super().__init__()
        self._buf = io.BytesIO()
        self._base = 0  # bytes already drained

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._base + self._buf.tell()

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_CUR:
            offset += self.tell()
        elif whence == io.SEEK_END:
            offset += self._base + len(self._buf.getbuffer())
        if offset < self._base:
            raise io.UnsupportedOperation("cannot seek into bytes already sent")
        self._buf.seek(offset - self._base)
        return offset

    def write(self, data) -> int:  # noqa: ANN001
        return self._buf.write(data)

    def drain(self) -> bytes:
        data = self._buf.getvalue()
        self._base += len(data)
        self._buf = io.BytesIO()
        return data


def stream_zip(entries: Iterable[tuple[str, Source]]) -> Iterator[bytes]:
    """Yield the bytes of a zip holding ``(name, source)`` entries.

    A path that has gone missing (deleted while the download runs) is skipped rather
    than breaking a download that may already be most of the way through. JPEGs do not
    compress further, hence ZIP_STORED.
    """
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_STORED) as z:
        for name, source in entries:
            if callable(source):
                data = source()
            elif isinstance(source, Path):
                try:
                    data = source.read_bytes()
                except OSError:
                    continue
            else:
                data = source
            z.writestr(name, data)
            chunk = sink.drain()
            if chunk:
                yield chunk
    tail = sink.drain()
    if tail:
        yield tail
