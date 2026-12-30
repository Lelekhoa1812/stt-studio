"""FreeRouter as an opt-in AI provider: its own key, its own gateway endpoint, and fr-quality with fr-fast as fallback."""
import pytest

import backend.app as app_module
from backend import nim


def test_freerouter_answers_through_its_gateway_with_fr_quality(monkeypatch):
    seen = []

    def fake(key, messages, model=None, endpoint=nim.ENDPOINT, **kw):
        seen.append((endpoint, model, key))
        return "Overview."

    monkeypatch.setattr(nim, "send_chat", fake)
    keys = [("FREEROUTER_API_KEY", "sk-fr-test")]
    reply = nim.generate("summary", "Priya: hi", keys, provider=nim.FREEROUTER, sleep=lambda _: None)

    assert reply.text == "Overview." and reply.model == "fr-quality"
    assert seen == [(nim.FREEROUTER.endpoint, "fr-quality", "sk-fr-test")]


def test_freerouter_falls_back_to_fr_fast_when_fr_quality_cannot_answer(monkeypatch):
    seen = []

    def fake(key, messages, model=None, endpoint=nim.ENDPOINT, **kw):
        seen.append(model)
        if model == "fr-quality":
            raise nim.NimRequestError(503, "no capacity")
        return "Overview."

    monkeypatch.setattr(nim, "send_chat", fake)
    reply = nim.generate("summary", "Priya: hi", [("FREEROUTER_API_KEY", "sk-fr-test")],
                         provider=nim.FREEROUTER, sleep=lambda _: None)

    assert reply.model == "fr-fast"
    assert seen == ["fr-quality", "fr-fast"]


def test_nvidia_stays_the_default_provider(monkeypatch):
    seen = []

    def fake(key, messages, model=None, endpoint=nim.ENDPOINT, **kw):
        seen.append((endpoint, model))
        return "Overview."

    monkeypatch.setattr(nim, "send_chat", fake)
    nim.generate("summary", "Priya: hi", [("NVIDIA_NIM_API_KEY_1", "nv-key")], sleep=lambda _: None)

    assert seen == [(nim.ENDPOINT, nim.MODEL_ID)]


def test_each_provider_reads_only_its_own_key_variables(monkeypatch):
    monkeypatch.setattr(nim, "_read_env_file", lambda name: "")  # keep the project's real .env out of this test
    # Clear every key variable first, so keys exported in the developer's shell cannot leak into the test.
    for name in nim.NVIDIA.key_variables + nim.FREEROUTER.key_variables:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("FREEROUTER_API_KEY", "sk-fr-env")
    monkeypatch.setenv("NVIDIA_NIM_API_KEY_1", "nv-env")

    assert nim.configured_keys(nim.FREEROUTER) == [("FREEROUTER_API_KEY", "sk-fr-env")]
    assert nim.configured_keys(nim.NVIDIA) == [("NVIDIA_NIM_API_KEY_1", "nv-env")]


def test_freerouter_without_a_key_says_so_and_does_not_call_the_network(monkeypatch):
    monkeypatch.delenv("FREEROUTER_API_KEY", raising=False)
    monkeypatch.setattr(nim, "_read_env_file", lambda name: "")
    monkeypatch.setattr(nim, "send_chat", lambda *a, **k: pytest.fail("must not call the gateway without a key"))

    with pytest.raises(nim.NimRequestError) as info:
        nim.generate("summary", "t", nim.configured_keys(nim.FREEROUTER), provider=nim.FREEROUTER, sleep=lambda _: None)
    assert "FREEROUTER_API_KEY" in str(info.value)


def test_freerouter_endpoint_comes_from_the_gateway_base_url(monkeypatch):
    monkeypatch.setenv("FREEROUTER_BASE_URL", "http://127.0.0.1:3399/v1/")
    assert nim._freerouter_endpoint() == "http://127.0.0.1:3399/v1/chat/completions"


# The switch is a saved setting, so the choice survives a restart and every AI route follows it.
from test_assist_features import make, submit


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "_require_audio", lambda *a, **k: None)
    with make(tmp_path, monkeypatch) as value:
        yield value


def test_the_switch_defaults_to_nvidia_and_saving_freerouter_is_reported(client, monkeypatch):
    monkeypatch.setattr(nim, "_read_env_file", lambda name: None)
    monkeypatch.delenv("NVIDIA_NIM_API_KEY_1", raising=False)
    monkeypatch.setenv("FREEROUTER_API_KEY", "sk-fr-test")
    assert client.get("/api/capabilities").json()["ai"]["provider"] == "nvidia"

    response = client.put("/api/ai/provider", json={"provider": "freerouter"})
    assert response.status_code == 200 and response.json()["provider"] == "freerouter"
    ai = client.get("/api/capabilities").json()["ai"]
    assert ai["provider"] == "freerouter" and ai["model"] == "fr-quality" and ai["available"] is True


def test_the_switch_refuses_an_unknown_provider(client):
    assert client.put("/api/ai/provider", json={"provider": "elsewhere"}).status_code == 422


def test_a_summary_uses_freerouter_when_it_is_selected(client, monkeypatch):
    monkeypatch.setattr(nim, "_read_env_file", lambda name: None)
    monkeypatch.setenv("FREEROUTER_API_KEY", "sk-fr-test")
    client.put("/api/ai/provider", json={"provider": "freerouter"})
    job = submit(client)
    seen = []

    def fake(key, messages, model=None, endpoint=None, **kw):
        seen.append((endpoint, model, key))
        return "Overview."

    monkeypatch.setattr(nim, "send_chat", fake)
    response = client.post(f"/api/jobs/{job['id']}/ai", json={"mode": "summary"})

    assert response.status_code == 200, response.text
    assert seen == [(nim.FREEROUTER.endpoint, "fr-quality", "sk-fr-test")]


def test_a_summary_without_a_freerouter_key_says_so(client, monkeypatch):
    monkeypatch.setattr(nim, "_read_env_file", lambda name: None)
    monkeypatch.delenv("FREEROUTER_API_KEY", raising=False)
    client.put("/api/ai/provider", json={"provider": "freerouter"})
    job = submit(client)
    response = client.post(f"/api/jobs/{job['id']}/ai", json={"mode": "summary"})

    assert response.status_code == 503
    assert "FREEROUTER_API_KEY" in response.json()["detail"]
