"""Both the consent and 18+ boxes must be ticked to submit a selfie."""
from __future__ import annotations

from .conftest import FIXTURES, make_event, make_photographer


def _post(client, event, consent: str, adult: str):
    with open(FIXTURES / "obama2.jpg", "rb") as f:
        return client.post(f"/e/{event.code}", files={"selfie": ("s.jpg", f, "image/jpeg")},
                            data={"email": "consent@test.com", "consent": consent, "adult": adult})


def test_missing_consent_is_rejected(db, client):
    owner = make_photographer(db, "consent-owner@test.com")
    event = make_event(db, owner)

    assert _post(client, event, "off", "on").status_code == 400
    assert _post(client, event, "on", "off").status_code == 400
    assert _post(client, event, "off", "off").status_code == 400
    assert _post(client, event, "on", "on").status_code == 200
