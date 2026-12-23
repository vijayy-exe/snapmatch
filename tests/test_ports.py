"""app.ports: docs/15 one-click-start step 2, "Pick two free ports"."""
from __future__ import annotations

import socket

from app import ports


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_is_free_is_true_for_an_unused_port():
    assert ports.is_free("127.0.0.1", _free_port()) is True


def test_is_free_is_false_for_a_port_actually_held():
    held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        held.bind(("127.0.0.1", 0))
        held.listen(1)
        port = held.getsockname()[1]
        assert ports.is_free("127.0.0.1", port) is False
    finally:
        held.close()


def test_pick_port_returns_preferred_when_it_is_free():
    preferred = _free_port()
    assert ports.pick_port("127.0.0.1", preferred) == preferred


def test_pick_port_falls_back_when_preferred_is_held():
    held = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        held.bind(("127.0.0.1", 0))
        held.listen(1)
        preferred = held.getsockname()[1]
        picked = ports.pick_port("127.0.0.1", preferred)
        assert picked != preferred
        # The fallback is a real, bindable port, not just a number.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("127.0.0.1", picked))
    finally:
        held.close()


def test_pick_port_never_returns_the_port_to_avoid():
    # Simulates the real call order in app.run/app.launcher: admin picked
    # first, then guest picked avoiding whatever admin landed on -- even when
    # guest's own preferred port happens to collide with admin's.
    admin_port = ports.pick_port("127.0.0.1", _free_port())
    guest_port = ports.pick_port("127.0.0.1", admin_port, avoid=admin_port)
    assert guest_port != admin_port


def test_strict_ports_refuses_to_move(monkeypatch):
    """Live install: the tunnels point at a fixed port, so a busy port must fail, not move."""
    import socket as _s

    import pytest as _pytest

    from app import ports
    with _s.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        busy = held.getsockname()[1]
        monkeypatch.setenv("SNAP_STRICT_PORTS", "1")
        with _pytest.raises(ports.PortBusy):
            ports.pick_port("127.0.0.1", busy)
        monkeypatch.delenv("SNAP_STRICT_PORTS")
        assert ports.pick_port("127.0.0.1", busy) != busy
