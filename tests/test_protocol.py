import pytest
from engine.main import validate
from engine.service import Service


def test_handshake_and_persistence(tmp_path):
    session = Service(tmp_path, print)
    assert session.call("hello", {}) == {"protocol": 1}
    session.call("settings.save", {"concurrency": 3})
    assert Service(tmp_path, print).settings()["concurrency"] == 3
    with pytest.raises(ValueError):
        session.call("settings.save", {"perAgent": 0})
    with pytest.raises(ValueError):
        validate({"jsonrpc": "2.0", "method": "bootstrap", "params": "bad"})
