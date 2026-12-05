import pytest

from stem_remover import demucs_weights, paths
from stem_remover.roformer import weights as roformer_weights


@pytest.fixture(autouse=True)
def _demucs_weights_already_verified(request, monkeypatch):
    """Outside test_demucs_weights.py, take Demucs's weights as checked:
    otherwise the first separation of a test session would hash (or download,
    on a fresh machine) the real 55 MB checkpoint."""
    if request.module.__name__.endswith("test_demucs_weights"):
        return
    monkeypatch.setattr(demucs_weights, "_verified", True)


@pytest.fixture(autouse=True)
def _roformer_weights_already_there(request, monkeypatch):
    """BS-RoFormer is the default model and every test has a fresh work dir:
    without this, the first separation of each test would download its real
    ~700 MB weights. Tests that check the download patch is_ready themselves."""
    if request.module.__name__.endswith("test_roformer_weights"):
        return
    monkeypatch.setattr(roformer_weights, "is_ready", lambda: True)


@pytest.fixture(autouse=True)
def _no_early_worker(request, monkeypatch):
    """Jobs start the separation worker early (StemSeparator.warm), loading the
    real model; tests fake separate_file instead, so the early start would
    only load a model nobody uses. A real separation still starts its worker
    on its first file."""
    if request.module.__name__.endswith("test_stem_separator"):
        return
    from stem_remover.stem_separator import StemSeparator

    monkeypatch.setattr(StemSeparator, "warm", lambda self: None)


@pytest.fixture(autouse=True)
def _no_network_addresses(monkeypatch):
    """The page asks GET /api/atril on load, which looks up this computer's
    addresses (a UDP connect to TEST-NET-1, refused by pytest-socket). Tests see
    none unless they set their own; test_atril.py checks the lookup's callers."""
    from stem_remover.atril import listener

    monkeypatch.setattr(listener, "candidate_addresses", lambda: [])


@pytest.fixture(autouse=True)
def _no_beat_model(request, monkeypatch):
    """An analysis would run the beat model in a process of its own, downloading
    its real 81 MB weights on a fresh machine. Elsewhere the analysis tracks the
    beats itself, as it does when the model can't be had; test_beats.py and the
    tests that hand it the model's beats check that path."""
    if request.module.__name__.endswith("test_beats"):
        return
    from stem_remover import analysis

    monkeypatch.setattr(analysis, "model_beats", lambda key: None)


@pytest.fixture(autouse=True)
def _no_analysis_after_the_test(monkeypatch):
    """Separating queues the song's analysis on a background thread. One that ran after
    its test had ended went through the real work dir (the test's had been put back)
    and tried to read a song there (2026-11-20; it wasn't there, nothing was written).
    Tests that want an analysis ask for it (analysis.for_song, the API) themselves."""
    from stem_remover import pipeline

    monkeypatch.setattr(pipeline._analyzer, "submit", lambda fn, *args, **kwargs: None)


@pytest.fixture(autouse=True)
def _never_the_users_cache(tmp_path_factory, monkeypatch):
    """Every test works in a throwaway work dir unless it sets its own: a test
    that set the tab folder through the API without one once replaced the
    user's real tab folder setting and emptied their tab index (2026-11-19)."""
    monkeypatch.setenv(paths.WORK_DIR_ENV, str(tmp_path_factory.mktemp("work")))


@pytest.fixture(autouse=True)
def _consents_given(request, monkeypatch):
    """YouTube, BS-RoFormer and word timing are off until the user accepts
    their notices (optin.py); most tests that use them are about something
    else, so elsewhere they read as on, as for a user who accepted them
    (whatever work dir the test sets). The beat model keeps its real switch
    (off): analyses track the beats themselves, as _no_beat_model has them.
    test_optin.py checks the real switches and their refusals."""
    if request.module.__name__.endswith("test_optin"):
        return
    from stem_remover import optin

    given = {optin.YOUTUBE, optin.ROFORMER, optin.LYRICS_WORDS}
    real = optin.is_on
    monkeypatch.setattr(optin, "is_on", lambda name: name in given or real(name))


@pytest.fixture(autouse=True)
def _every_model(request, monkeypatch):
    """The tests run as on Windows or Linux, where both models are there, even
    on a Mac (CI's macos job), where models.available() leaves out BS-RoFormer.
    test_models.py checks what a Mac gets."""
    if request.module.__name__.endswith("test_models"):
        return
    from stem_remover import models

    real = models.available
    monkeypatch.setattr(
        models, "available", lambda platform=None: real(platform or "linux")
    )


@pytest.fixture
def client(monkeypatch):
    """Flask's test client as the app's own page: every request carries the
    header postApi() sends (the CSRF check refuses POSTs without it), and the
    job registry starts empty. One fixture: the header once lived in seven."""
    from stem_remover import jobstore, server

    monkeypatch.setattr(jobstore, "jobs", {})
    monkeypatch.setitem(server.app.config, "TESTING", True)
    test_client = server.app.test_client()
    test_client.environ_base["HTTP_X_STEM_REMOVER"] = "1"
    return test_client
