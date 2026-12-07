"""app.lifecycle: the stop-handler registry behind "Stop SnapMatch" (docs/15)."""
from __future__ import annotations

from app import lifecycle


def test_no_handler_registered_by_default():
    assert lifecycle.is_launcher_active() is False
    assert lifecycle.request_stop() is False


def test_registering_a_handler_makes_the_launcher_active():
    called = []
    lifecycle.register_stop_handler(lambda: called.append(True))

    assert lifecycle.is_launcher_active() is True
    assert lifecycle.request_stop() is True
    assert called == [True]


def test_clearing_the_handler_deactivates_it_again():
    lifecycle.register_stop_handler(lambda: None)
    lifecycle.register_stop_handler(None)

    assert lifecycle.is_launcher_active() is False
    assert lifecycle.request_stop() is False
