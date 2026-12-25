"""Claude refuses a sudden jump of requests also below the account's
limits (429), and everybody when it is overloaded (529); both pass within
a minute. The steps of an analysis wait for that, as long as the answer
says; those of an export, which somebody waits for, don't. Against a
server that answers as the API does, through the real SDK."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from backend import llm

pytest.importorskip("anthropic")

BUSY = (429, {"type": "rate_limit_error", "message": "This request would "
              "exceed your rate limit: too sharp an increase"})
OVERLOADED = (529, {"type": "overloaded_error", "message": "Overloaded"})
SPENT = (429, {"type": "rate_limit_error",
               "message": "You have reached your specified API usage limits"})


@pytest.fixture
def api(monkeypatch):
    """answers: [(status, error, retry-after)], then a good answer for
    ever; waits: what the steps slept; asked: the requests that came."""
    state = {"answers": [], "asked": 0, "waits": [], "now": 1000.0,
             "text": json.dumps({"phrases": [{"id": 0, "cleaned": "Mit Cleo."}],
                                 "corrections": [{"line": 0, "heard": "Clear cut",
                                                  "command": "cut"}],
                                 "caption": "Hallo", "hashtags": ["a"]})}
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["content-length"]))
            with lock:
                state["asked"] += 1
                (status, error), after = (state["answers"].pop(0)
                                          if state["answers"] else ((200, None), None))
            body = json.dumps(
                {"type": "error", "error": error} if error else
                {"id": "msg_1", "type": "message", "role": "assistant",
                 "model": "m", "content": [{"type": "text", "text": state["text"]}],
                 "stop_reason": "end_turn", "stop_sequence": None,
                 "usage": {"input_tokens": 1, "output_tokens": 1}}).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            if after is not None:
                self.send_header("retry-after", str(after))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test-key")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")

    def sleep(s):
        with lock:
            state["waits"].append(s)
            state["now"] += s
    monkeypatch.setattr(llm, "_sleep", sleep, raising=False)
    monkeypatch.setattr(llm, "_clock", lambda: state["now"])
    yield state
    server.shutdown()
    server.server_close()


def _cleanup():
    return llm.cleanup_transcript([{"id": 0, "text": "mit klio"}], language="de")


def test_a_busy_api_is_waited_for(api):
    """As long as retry-after says, never under 10 s nor over 60; without
    one 10, 20 and 40 s. Four tries in all."""
    api["answers"] = [(BUSY, 25), (OVERLOADED, None), (BUSY, 2)]
    obs = llm.Observer()
    with llm.observing(obs):
        assert _cleanup() == {0: "Mit Cleo."}
    assert api["asked"] == 4
    a, b, c = api["waits"]
    assert 25 <= a <= 31.25 and 20 <= b <= 25 and 10 <= c <= 12.5
    assert obs.warnings() == []


def test_the_voice_commands_wait_as_well(api):
    api["answers"] = [(OVERLOADED, None), (BUSY, 3600)]
    words = [{"word": w, "start": i, "end": i + 1}
             for i, w in enumerate("Clear cut und weiter.".split())]
    out = llm.correct_voice_commands({"segments": [{"words": words}]}, "de")
    assert [w["word"] for w in words[:2]] == ["cleo", "cut"]
    assert out["_command_corrections"] and api["asked"] == 3
    assert api["waits"][1] == 60


def test_after_four_tries_the_step_is_left_out(api):
    api["answers"] = [(BUSY, None)] * 9
    obs = llm.Observer()
    with llm.observing(obs):
        assert _cleanup() == {}
    assert (api["asked"], len(api["waits"])) == (4, 3)
    assert obs.warnings() == ["llm_skipped:cleanup"]


def test_a_step_waits_no_longer_than_its_budget(api):
    """All its calls together: an hour of speech has some 30 of them."""
    api["answers"] = [(BUSY, 60)] * 500
    assert llm.cleanup_transcript([{"id": i, "text": "x"} for i in range(3000)]) == {}
    # (the clock here runs for each of the eight threads' waits)
    assert api["now"] - 1000 <= llm._BUSY_BUDGET_S + 8 * 60
    assert 30 <= api["asked"] <= 30 + len(api["waits"])


def test_an_export_is_not_held_up(api):
    api["answers"] = [(BUSY, 30)] * 9
    assert llm.generate_social_caption("Drei Fehler.") == {"caption": "", "hashtags": []}
    assert (api["asked"], api["waits"]) == (2, [1.0])


def test_the_accounts_limit_and_a_bad_key_are_not_waited_for(api):
    refused = (401, {"type": "authentication_error", "message": "invalid x-api-key"})
    for answer in (SPENT, refused):
        api.update(answers=[(answer, 30)], asked=0)
        assert _cleanup() == {}
        assert (api["asked"], api["waits"]) == (1, [])


def test_an_api_that_is_away_gets_one_more_try(api):
    api["answers"] = [((500, {"type": "api_error", "message": "x"}), None)] * 2
    assert _cleanup() == {}
    assert (api["asked"], api["waits"]) == (2, [1.0])
