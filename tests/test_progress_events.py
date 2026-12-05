"""C2: progress events reach only the clients subscribed to that job."""

import pytest

from stem_remover import jobstore, server


@pytest.fixture
def jobs(monkeypatch):
    monkeypatch.setattr(jobstore, "jobs", {"job-a": {}, "job-b": {}})
    return jobstore.jobs


def _connect():
    return server.socketio.test_client(server.app)


def _progress(client):
    return [m["args"][0] for m in client.get_received() if m["name"] == "progress"]


def test_events_go_only_to_the_job_subscribers(jobs):
    alice, bob = _connect(), _connect()
    alice.emit("subscribe", {"job_id": "job-a"})
    bob.emit("subscribe", {"job_id": "job-b"})

    jobstore.ProgressTracker("job-a", server.socketio, jobs["job-a"]).update(
        "download", 50, "fetching", "Getting audio 1/2...", {"idx": 1, "total": 2}
    )

    assert [e["job_id"] for e in _progress(alice)] == ["job-a"]
    assert _progress(bob) == []


def test_late_subscriber_gets_the_latest_event_of_each_stage(jobs):
    tracker = jobstore.ProgressTracker("job-a", server.socketio, jobs["job-a"])
    tracker.update("download", 50, "a", "first")
    tracker.update("download", 100, "b", "second", {"n": 2})
    tracker.update("separate", 0, "c", "third")

    late = _connect()
    late.emit("subscribe", {"job_id": "job-a"})

    assert [
        (e["stage"], e["code"], e["params"], e["message"]) for e in _progress(late)
    ] == [
        ("download", "b", {"n": 2}, "second"),
        ("separate", "c", {}, "third"),
    ]


@pytest.mark.parametrize("payload", [{"job_id": "nope"}, {"job_id": 3}, "job-a", None])
def test_subscribing_to_unknown_or_malformed_jobs_does_nothing(jobs, payload):
    client = _connect()

    client.emit("subscribe", payload)

    assert _progress(client) == []
