import json

import httpx
import pytest

from lumbergh import session_events

URL = "https://loom.example/api/lumbergh/event"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv(session_events.URL_ENV, URL)
    monkeypatch.setenv(session_events.KEY_ENV, "s3cret")
    monkeypatch.delenv(session_events.HEADER_ENV, raising=False)
    monkeypatch.setenv(session_events.MACHINE_ENV, "desk")


class _Receiver:
    def __init__(self):
        self.bodies: list[dict] = []
        self.headers: list[httpx.Headers] = []
        self.status = 200
        self.raises: Exception | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        if self.raises:
            raise self.raises
        self.bodies.append(json.loads(request.content))
        self.headers.append(request.headers)
        return httpx.Response(self.status)


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def receiver():
    return _Receiver()


@pytest.fixture
def clock():
    return _Clock()


@pytest.fixture
def events(receiver, clock):
    client = httpx.Client(transport=httpx.MockTransport(receiver.handle))
    return session_events.SessionEvents(send=client.post, clock=clock)


def _row(name, **over):
    row = {
        "name": name,
        "workdir": f"/src/{name}",
        "alive": True,
        "idleState": "working",
        "needsAnswer": False,
        "unseen": False,
        "meta": None,
    }
    return {**row, **over}


def test_the_first_sweep_sends_every_session(events, receiver):
    events.sweep([_row("a"), _row("b")])

    (body,) = receiver.bodies
    assert [s["name"] for s in body["sessions"]] == ["a", "b"]
    assert body["machine"] == "desk"
    assert body["source"] == "lumbergh"
    assert body["kind"] == "session_state"


def test_the_full_row_goes_out_as_listed(events, receiver):
    row = _row("a", meta={"loom_thread": 42})

    events.sweep([row])

    assert receiver.bodies[0]["sessions"] == [row]


def test_nothing_changed_sends_nothing(events, receiver):
    events.sweep([_row("a")])
    events.sweep([_row("a")])

    assert len(receiver.bodies) == 1


@pytest.mark.parametrize(
    "change",
    [{"idleState": "idle"}, {"needsAnswer": True}, {"unseen": True}, {"alive": False}],
)
def test_each_watched_field_sends_only_the_session_that_changed(events, receiver, change):
    events.sweep([_row("a"), _row("b")])

    events.sweep([_row("a", **change), _row("b")])

    assert [s["name"] for s in receiver.bodies[1]["sessions"]] == ["a"]


def test_a_change_to_an_unwatched_field_sends_nothing(events, receiver):
    events.sweep([_row("a")])

    events.sweep([_row("a", workdir="/elsewhere")])

    assert len(receiver.bodies) == 1


def test_a_session_that_disappears_is_sent_as_removed(events, receiver):
    events.sweep([_row("a"), _row("b")])

    events.sweep([_row("a")])

    assert receiver.bodies[1]["sessions"] == [{"name": "b", "alive": False, "removed": True}]


def test_the_key_is_sent_as_a_bearer_token(events, receiver):
    events.sweep([_row("a")])

    assert receiver.headers[0]["authorization"] == "Bearer s3cret"


def test_a_named_header_carries_the_raw_key(events, receiver, monkeypatch):
    monkeypatch.setenv(session_events.HEADER_ENV, "X-Loom-Key")

    events.sweep([_row("a")])

    assert receiver.headers[0]["x-loom-key"] == "s3cret"


def test_a_rejected_post_holds_off_then_resends_what_was_missed(events, receiver, clock):
    receiver.status = 503
    events.sweep([_row("a")])
    receiver.status = 200

    events.sweep([_row("a", idleState="idle")])
    assert len(receiver.bodies) == 1

    clock.now += session_events.RETRY_AFTER_SECONDS
    events.sweep([_row("a", idleState="idle")])

    assert receiver.bodies[-1]["sessions"] == [_row("a", idleState="idle")]


def test_an_unreachable_receiver_does_not_raise(events, receiver):
    receiver.raises = httpx.ConnectError("refused")

    assert events.sweep([_row("a")]) is False


def test_unset_url_sends_nothing(events, receiver, monkeypatch):
    monkeypatch.delenv(session_events.URL_ENV)

    events.sweep([_row("a")])

    assert receiver.bodies == []


def test_the_machine_name_defaults_to_the_hostname(monkeypatch):
    monkeypatch.delenv(session_events.MACHINE_ENV)
    monkeypatch.setattr(session_events.socket, "gethostname", lambda: "llmbox")

    assert session_events.machine() == "llmbox"


async def test_every_idle_monitor_sweep_kicks_a_delivery(monkeypatch):
    from lumbergh import idle_monitor as im

    kicks: list[bool] = []
    monitor = im.IdleMonitor()
    monkeypatch.setattr(im, "discover_target_refs", dict)
    monkeypatch.setattr(im, "_live_session_names", list)
    monkeypatch.setattr(im.session_identity, "prune", lambda _s: None)
    monkeypatch.setattr(monitor, "_maybe_nudge_bill", lambda *_a: _noop())
    monkeypatch.setattr(session_events, "kick", lambda: kicks.append(True))

    await monitor._check_all_sessions()

    assert kicks == [True]


async def _noop():
    return None


def test_kick_runs_nothing_when_unconfigured(monkeypatch):
    monkeypatch.delenv(session_events.URL_ENV)
    monkeypatch.setattr(session_events._pool, "submit", lambda *_a: pytest.fail("submitted"))

    session_events.kick()
