"""On the edge path, the QR and every guest link point at the edge (docs/20-edge.md)."""
from app import links
from app.config import settings


def test_edge_links(monkeypatch):
    monkeypatch.setattr(settings, "guest_path", "edge")
    monkeypatch.setattr(settings, "edge_url", "https://edge.example")
    monkeypatch.setattr(settings, "relay_url", "https://relay.example")
    assert links.guest_link("PID") == "https://edge.example/e/PID"
    assert links.gallery_link("TOK", "PID") == "https://edge.example/g#g=TOK"
    assert links.gallery_redirect("TOK", "PID") == "https://edge.example/g#g=TOK"


def test_tunnel_links_unchanged(monkeypatch):
    monkeypatch.setattr(settings, "guest_path", "tunnel")
    monkeypatch.setattr(settings, "edge_url", "https://edge.example")
    monkeypatch.setattr(settings, "relay_url", "https://relay.example")
    assert links.guest_link("PID") == "https://relay.example/e/PID"
