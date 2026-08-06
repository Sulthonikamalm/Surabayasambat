import json

from run import API_CONTRACT, PAPER_SCOPE, existing_service_is_surabayasambat, port_is_available


def test_port_probe_accepts_an_ephemeral_free_port() -> None:
    assert port_is_available("127.0.0.1", 0) is True


def test_non_listening_service_is_not_surabayasambat() -> None:
    assert existing_service_is_surabayasambat("127.0.0.1", 1) is False


class _Response:
    def __init__(self, payload: dict):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def test_running_service_must_match_current_api_contract(monkeypatch) -> None:
    monkeypatch.setattr(
        "run.urllib.request.urlopen",
        lambda *_args, **_kwargs: _Response({"paper_scope": PAPER_SCOPE}),
    )
    assert existing_service_is_surabayasambat("127.0.0.1", 8000) is False

    monkeypatch.setattr(
        "run.urllib.request.urlopen",
        lambda *_args, **_kwargs: _Response({"paper_scope": PAPER_SCOPE, "api_contract": API_CONTRACT}),
    )
    assert existing_service_is_surabayasambat("127.0.0.1", 8000) is True
