"""bench/label_photos.py: the page that builds the accuracy test's answers."""
import json
import shutil
import threading
import urllib.error
import urllib.request

import pytest

from bench.label_photos import make_server, read_labels

from .conftest import FIXTURES


@pytest.fixture
def labeller(tmp_path):
    (tmp_path / "photos").mkdir()
    (tmp_path / "selfies" / "asha").mkdir(parents=True)
    shutil.copy(FIXTURES / "two_people.jpg", tmp_path / "photos" / "a.jpg")
    shutil.copy(FIXTURES / "obama.jpg", tmp_path / "selfies" / "asha" / "1.jpg")
    server = make_server(tmp_path)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield tmp_path, f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def _post(url, body):
    return urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(body).encode(), method="POST"))


def test_ticks_are_saved_in_the_format_rules_eval_reads(labeller):
    folder, url = labeller
    assert "asha" in urllib.request.urlopen(url).read().decode()
    assert urllib.request.urlopen(url + "/photo?name=a.jpg").headers["Content-Type"] == "image/jpeg"
    _post(url + "/save", {"photo": "a.jpg", "people": ["asha"]})
    assert (folder / "labels.csv").read_text().split() == ["photo,people", "a.jpg,asha"]
    _post(url + "/save", {"photo": "a.jpg", "people": []})
    assert read_labels(folder / "labels.csv") == {"a.jpg": []}


def test_only_the_listed_photos_are_served(labeller):
    _folder, url = labeller
    for path in ("/photo?name=../labels.csv", "/face?person=.."):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(url + path)
    with pytest.raises(urllib.error.HTTPError):
        _post(url + "/save", {"photo": "other.jpg", "people": []})
