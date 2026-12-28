"""Job, batch and AI subcommands of the CLI. HTTP is mocked: no request reaches a real server."""
import io
import json
import urllib.error

import pytest

from test_stt_cli import cli


@pytest.fixture()
def api(monkeypatch):
    """Record every request and answer from a route table. Each route maps to (response bytes, status or None)."""
    monkeypatch.setenv("STT_STUDIO_URL", "http://127.0.0.1:8765")
    routes: dict[tuple[str, str], object] = {}
    sent: list[dict] = []

    def fake_call(method, path, *, params=None, json_body=None, timeout=60, **kwargs):
        sent.append({"method": method, "path": path, "params": params, "json": json_body})
        response = routes.get((method, path))
        if response is None:
            raise AssertionError(f"unexpected request {method} {path}")
        if isinstance(response, Exception):
            raise response
        if callable(response):
            response = response()
        return json.dumps(response).encode("utf-8")

    monkeypatch.setattr(cli, "call", fake_call)
    return routes, sent


JOB = {"id": "11111111-2222-3333-4444-555555555555", "status": "completed", "created_at": 1_700_000_000.0,
       "filename": "meeting.wav"}


def test_jobs_list_passes_paging_and_prints_a_table(api, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs")] = {"jobs": [JOB], "total": 3, "limit": 5, "offset": 1}
    assert cli.main(["jobs", "list", "--limit", "5", "--offset", "1"]) == 0
    out = capsys.readouterr().out
    assert sent[0]["params"] == {"limit": 5, "offset": 1, "q": None}
    assert JOB["id"] in out and "completed" in out and "meeting.wav" in out
    assert "Showing 2-2 of 3 job(s)." in out
    assert "{" not in out  # human output, not JSON


def test_jobs_list_defaults_to_fifty_from_the_start(api, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs")] = {"jobs": [], "total": 0, "limit": 50, "offset": 0}
    assert cli.main(["jobs", "list"]) == 0
    assert sent[0]["params"] == {"limit": 50, "offset": 0, "q": None}
    assert "No jobs stored." in capsys.readouterr().out


def test_jobs_list_json_prints_the_server_response(api, capsys):
    routes, _ = api
    payload = {"jobs": [JOB], "total": 1, "limit": 50, "offset": 0}
    routes[("GET", "/api/jobs")] = payload
    assert cli.main(["jobs", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == payload


@pytest.mark.parametrize("argv", [["jobs", "list", "--limit", "0"], ["jobs", "list", "--limit", "201"],
                                  ["jobs", "list", "--offset", "-1"], ["jobs", "list", "--limit", "many"]])
def test_jobs_list_rejects_out_of_range_values_before_any_request(api, capsys, argv):
    _, sent = api
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)
    assert exit_info.value.code == 2
    assert sent == []


def test_jobs_delete_sends_a_delete_and_confirms(api, capsys):
    routes, sent = api
    routes[("DELETE", f"/api/jobs/{JOB['id']}")] = {"id": JOB["id"], "deleted": True}
    assert cli.main(["jobs", "delete", JOB["id"]]) == 0
    assert sent == [{"method": "DELETE", "path": f"/api/jobs/{JOB['id']}", "params": None, "json": None}]
    assert f"Deleted job {JOB['id']}." in capsys.readouterr().out


def test_jobs_delete_json_prints_the_response(api, capsys):
    routes, _ = api
    routes[("DELETE", "/api/jobs/job-1")] = {"id": "job-1", "deleted": True}
    assert cli.main(["jobs", "delete", "job-1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"id": "job-1", "deleted": True}


def test_jobs_delete_keeps_a_slash_in_the_id_out_of_the_route(api, capsys):
    routes, sent = api
    routes[("DELETE", "/api/jobs/a%2Fb")] = {"id": "a/b", "deleted": True}
    assert cli.main(["jobs", "delete", "a/b"]) == 0
    assert sent[0]["path"] == "/api/jobs/a%2Fb"


def test_storage_prints_totals_in_human_units(api, capsys):
    routes, sent = api
    routes[("GET", "/api/storage")] = {"data_dir": "data", "jobs": 4, "batches": 1, "bytes": 2048}
    assert cli.main(["storage"]) == 0
    out = capsys.readouterr().out
    assert sent[0]["path"] == "/api/storage"
    assert "Jobs:        4" in out and "Batches:     1" in out and "Disk used:   2.0 KB" in out
    assert "data" in out


def test_storage_json_prints_the_response(api, capsys):
    routes, _ = api
    payload = {"data_dir": "data", "jobs": 4, "batches": 1, "bytes": 2048}
    routes[("GET", "/api/storage")] = payload
    assert cli.main(["storage", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == payload


@pytest.mark.parametrize("size, expected", [(0, "0 B"), (900, "900 B"), (1536, "1.5 KB"),
                                            (5 * 1024 ** 2, "5.0 MB"), (3 * 1024 ** 3, "3.0 GB")])
def test_human_size_reads_clearly(size, expected):
    assert cli._human_size(size) == expected


def _http_error(monkeypatch, status: int, detail: str):
    """Let the real call() turn a server error response into a CliError, the way a live server would."""
    body = json.dumps({"detail": detail}).encode("utf-8")

    def refuse(request, timeout=None):
        raise urllib.error.HTTPError(request.full_url, status, "error", None, io.BytesIO(body))

    monkeypatch.setattr(cli.urllib.request, "urlopen", refuse)


def test_jobs_delete_http_error_exits_1_with_the_server_message(monkeypatch, capsys):
    monkeypatch.setenv("STT_STUDIO_URL", "http://127.0.0.1:8765")
    _http_error(monkeypatch, 409, "The job is running; cancel it and wait for it to finish before deleting it")
    assert cli.main(["jobs", "delete", "job-1"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: The job is running") and "Traceback" not in err


def test_storage_http_error_with_json_prints_the_message_as_json(monkeypatch, capsys):
    monkeypatch.setenv("STT_STUDIO_URL", "http://127.0.0.1:8765")
    _http_error(monkeypatch, 503, "Local job storage is unavailable; check disk space and file permissions")
    assert cli.main(["storage", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["error"].startswith("Local job storage is unavailable")


def test_jobs_list_http_error_exits_1(monkeypatch, capsys):
    monkeypatch.setenv("STT_STUDIO_URL", "http://127.0.0.1:8765")
    _http_error(monkeypatch, 503, "Local job storage is unavailable; check disk space and file permissions")
    assert cli.main(["jobs", "list"]) == 1
    assert "Local job storage is unavailable" in capsys.readouterr().err


BATCH = {"id": "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee", "created_at": 1_700_000_000.0, "total": 2, "done": True,
         "counts": {"queued": 0, "running": 0, "completed": 1, "failed": 1, "cancelled": 0}}


def test_batches_list_prints_one_line_per_batch(api, capsys):
    routes, sent = api
    routes[("GET", "/api/batches")] = {"batches": [BATCH]}
    assert cli.main(["batches", "list"]) == 0
    out = capsys.readouterr().out
    assert sent[0]["path"] == "/api/batches"
    assert BATCH["id"] in out and "done" in out and "completed 1" in out and "failed 1" in out
    assert "Showing 1-1 of 1 batch(es)." in out
    assert "{" not in out


def test_batches_list_sends_paging_parameters(api, capsys):
    routes, sent = api
    routes[("GET", "/api/batches")] = {"batches": [BATCH]}
    assert cli.main(["batches", "list", "--limit", "5", "--offset", "10"]) == 0
    assert sent[0].get("params") == {"limit": 5, "offset": 10}


def test_batches_list_reports_the_total_when_the_page_is_empty(api, capsys):
    routes, sent = api
    routes[("GET", "/api/batches")] = {"batches": [], "total": 3, "limit": 50, "offset": 50}
    assert cli.main(["batches", "list", "--offset", "50"]) == 0
    assert sent[0]["path"] == "/api/batches" and sent[0]["params"]["offset"] == 50
    assert "No batches at offset 50; 3 batch(es) in total." in capsys.readouterr().out


def test_job_status_rejects_wait_outside_0_to_60(api):
    _, sent = api
    for value in ("-1", "61", "nan"):
        with pytest.raises(SystemExit) as exit_info:
            cli.main(["job", "status", "job-1", "--wait", value])
        assert exit_info.value.code == 2
    assert sent == []


def test_batches_list_accepts_a_bare_list_and_reports_none(api, capsys):
    routes, _ = api
    routes[("GET", "/api/batches")] = []
    assert cli.main(["batches", "list"]) == 0
    assert "No batches stored." in capsys.readouterr().out


def test_batches_list_json_prints_the_response(api, capsys):
    routes, _ = api
    routes[("GET", "/api/batches")] = {"batches": [BATCH]}
    assert cli.main(["batches", "list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"batches": [BATCH]}


def test_batches_delete_sends_a_delete_and_reports_the_job_count(api, capsys):
    routes, sent = api
    routes[("DELETE", f"/api/batches/{BATCH['id']}")] = {"id": BATCH["id"], "deleted": True, "jobs_deleted": 2}
    assert cli.main(["batches", "delete", BATCH["id"]]) == 0
    assert sent == [{"method": "DELETE", "path": f"/api/batches/{BATCH['id']}", "params": None, "json": None}]
    assert "its 2 job(s)" in capsys.readouterr().out


def test_batches_delete_json_prints_the_response(api, capsys):
    routes, _ = api
    routes[("DELETE", "/api/batches/b1")] = {"id": "b1", "deleted": True, "jobs_deleted": 1}
    assert cli.main(["batches", "delete", "b1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"id": "b1", "deleted": True, "jobs_deleted": 1}


def test_batches_delete_refusal_exits_1_with_the_server_message(monkeypatch, capsys):
    monkeypatch.setenv("STT_STUDIO_URL", "http://127.0.0.1:8765")
    _http_error(monkeypatch, 409, "A file in this batch is queued or running; cancel the batch and wait before "
                                  "deleting it")
    assert cli.main(["batches", "delete", "b1"]) == 1
    assert "queued or running" in capsys.readouterr().err


AI_TEXT = "Overview of the meeting.\n- Ship the release on Friday\n- Review the budget"


def test_ai_summary_runs_on_a_cancelled_job_with_kept_text(api, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "cancelled"}
    routes[("POST", "/api/jobs/job-1/ai")] = {"mode": "summary", "text": AI_TEXT, "model": "m", "created_at": 1.0}
    assert cli.main(["ai", "summary", "job-1"]) == 0
    assert sent[-1] == {"method": "POST", "path": "/api/jobs/job-1/ai", "params": None, "json": {"mode": "summary"}}
    assert capsys.readouterr().out == AI_TEXT + "\n"


def test_translate_runs_on_a_cancelled_job_with_kept_text(api, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "cancelled"}
    routes[("POST", "/api/jobs/job-1/translation")] = {"text": "bonjour", "language": "fr"}
    assert cli.main(["translate", "job-1", "fr"]) == 0
    assert sent[-1] == {"method": "POST", "path": "/api/jobs/job-1/translation", "params": None,
                        "json": {"language": "fr"}}
    assert capsys.readouterr().out == "bonjour\n"


def test_ai_summary_posts_the_mode_and_prints_the_text(api, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "completed"}
    routes[("POST", "/api/jobs/job-1/ai")] = {"mode": "summary", "text": AI_TEXT, "model": "m", "created_at": 1.0}
    assert cli.main(["ai", "summary", "job-1"]) == 0
    assert sent[-1] == {"method": "POST", "path": "/api/jobs/job-1/ai", "params": None, "json": {"mode": "summary"}}
    assert capsys.readouterr().out == AI_TEXT + "\n"


def test_ai_summary_prints_nim_token_counts_on_stderr(api, capsys):
    routes, _ = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "completed"}
    routes[("POST", "/api/jobs/job-1/ai")] = {
        "mode": "summary", "text": AI_TEXT, "model": "m", "created_at": 1.0,
        "usage": {"prompt_tokens": 23, "completion_tokens": 2, "total_tokens": 25}}
    assert cli.main(["ai", "summary", "job-1"]) == 0
    captured = capsys.readouterr()
    assert captured.out == AI_TEXT + "\n"
    assert captured.err == "NVIDIA NIM used 23 prompt tokens and 2 completion tokens (25 total).\n"


def test_ai_action_items_maps_the_dash_to_the_server_mode(api, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "completed"}
    routes[("POST", "/api/jobs/job-1/ai")] = {"mode": "action_items", "text": "- Ana: send the notes"}
    assert cli.main(["ai", "action-items", "job-1"]) == 0
    assert sent[-1]["json"] == {"mode": "action_items"}
    assert capsys.readouterr().out == "- Ana: send the notes\n"


def test_ai_json_prints_the_whole_response(api, capsys):
    routes, _ = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "completed"}
    result = {"mode": "summary", "text": AI_TEXT, "model": "m", "created_at": 1.0}
    routes[("POST", "/api/jobs/job-1/ai")] = result
    assert cli.main(["ai", "summary", "job-1", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == result


@pytest.mark.parametrize("status", ["running", "queued", "failed"])
def test_ai_refuses_a_job_that_is_not_completed_without_posting(api, capsys, status):
    routes, sent = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": status}
    assert cli.main(["ai", "summary", "job-1"]) == 1
    assert f"Job job-1 is {status}; AI modes need a completed or cancelled job." in capsys.readouterr().err
    assert all(item["method"] == "GET" for item in sent)  # no transcript text was sent anywhere


def test_ai_exits_1_when_the_server_reports_ai_unavailable(monkeypatch, capsys):
    monkeypatch.setenv("STT_STUDIO_URL", "http://127.0.0.1:8765")
    job = json.dumps({"id": "job-1", "status": "completed"}).encode("utf-8")
    refusal = json.dumps({"detail": "AI modes need an NVIDIA NIM key. Add NVIDIA_NIM_API_KEY_1 to .env or the "
                                    "environment to turn them on."}).encode("utf-8")

    class Reply:
        def __init__(self, body):
            self.body = body

        def read(self):
            return self.body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(request, timeout=None):
        if request.get_method() == "GET":
            return Reply(job)
        raise urllib.error.HTTPError(request.full_url, 503, "unavailable", None, io.BytesIO(refusal))

    monkeypatch.setattr(cli.urllib.request, "urlopen", urlopen)
    assert cli.main(["ai", "action-items", "job-1"]) == 1
    err = capsys.readouterr().err
    assert "NVIDIA_NIM_API_KEY_1" in err and "Traceback" not in err


def test_ai_help_says_only_text_is_sent(capsys):
    with pytest.raises(SystemExit):
        cli.main(["ai", "--help"])
    assert "transcript text" in capsys.readouterr().out


MODELS_PAYLOAD = {"models": [{"id": "small", "active": True}], "cache": {"bytes": 0}}


def test_models_still_requests_only_the_models_route(api, capsys):
    routes, sent = api
    routes[("GET", "/api/models")] = MODELS_PAYLOAD
    assert cli.main(["models"]) == 0
    assert sent == [{"method": "GET", "path": "/api/models", "params": None, "json": None}]
    assert json.loads(capsys.readouterr().out) == MODELS_PAYLOAD


def test_models_cache_list_prints_cached_model_and_requests_cache_route(api, capsys):
    routes, sent = api
    routes[("GET", "/api/models/cache")] = {
        "models": [{"id": "small", "cached": True, "sizeBytes": 2048},
                   {"id": "medium", "cached": False, "sizeBytes": None}],
    }
    assert cli.main(["models", "cache", "list"]) == 0
    out = capsys.readouterr().out
    assert sent == [{"method": "GET", "path": "/api/models/cache", "params": None, "json": None}]
    assert "small  cached yes  2.0 KB" in out
    assert "medium  cached no  0 B" in out
    assert "{" not in out


def test_models_cache_list_json_prints_the_body(api, capsys):
    routes, sent = api
    payload = {"models": [{"id": "small", "cached": True, "sizeBytes": 100}]}
    routes[("GET", "/api/models/cache")] = payload
    assert cli.main(["models", "cache", "list", "--json"]) == 0
    assert sent[0]["path"] == "/api/models/cache"
    assert json.loads(capsys.readouterr().out) == payload


def test_models_cache_list_empty_prints_a_clear_sentence(api, capsys):
    routes, _ = api
    routes[("GET", "/api/models/cache")] = {"models": []}
    assert cli.main(["models", "cache", "list"]) == 0
    assert "No catalog models." in capsys.readouterr().out


def test_models_cache_delete_sends_delete_and_prints_freed_bytes(api, capsys):
    routes, sent = api
    routes[("DELETE", "/api/models/cache/small")] = {"id": "small", "deleted": True, "freedBytes": 1536}
    assert cli.main(["models", "cache", "delete", "small"]) == 0
    assert sent == [{"method": "DELETE", "path": "/api/models/cache/small", "params": None, "json": None}]
    assert "Freed 1.5 KB." in capsys.readouterr().out


def test_models_cache_delete_quotes_a_slash_in_the_model_id(api, capsys):
    routes, sent = api
    routes[("DELETE", "/api/models/cache/mlx-community%2FQwen3-ASR-0.6B-8bit")] = {
        "id": "mlx-community/Qwen3-ASR-0.6B-8bit", "deleted": True, "freedBytes": 10,
    }
    assert cli.main(["models", "cache", "delete", "mlx-community/Qwen3-ASR-0.6B-8bit"]) == 0
    assert sent[0]["path"] == "/api/models/cache/mlx-community%2FQwen3-ASR-0.6B-8bit"


def test_models_cache_delete_conflict_exits_1_with_the_server_message(monkeypatch, capsys):
    monkeypatch.setenv("STT_STUDIO_URL", "http://127.0.0.1:8765")
    _http_error(monkeypatch, 409, "A job is queued or running for this model; wait for it to finish before "
                                  "deleting the cache")
    assert cli.main(["models", "cache", "delete", "small"]) == 1
    err = capsys.readouterr().err
    assert err.startswith("error: A job is queued") and "Traceback" not in err


def test_batch_status_done_batch_returns_immediately_with_wait(api, capsys):
    routes, sent = api
    done = {**BATCH, "done": True}
    routes[("GET", f"/api/batches/{BATCH['id']}")] = done
    assert cli.main(["batch", "status", BATCH["id"], "--wait", "30"]) == 0
    # Every poll is light; the transcripts are read once, at the end.
    assert [request["params"] for request in sent] == [{"segments": "false"}] * 1 + [None]
    assert json.loads(capsys.readouterr().out)["done"] is True


def test_batch_status_wait_exits_0_when_done_on_the_second_poll(api, capsys, monkeypatch):
    routes, sent = api
    responses = [{**BATCH, "done": False}, {**BATCH, "done": True}, {**BATCH, "done": True}]
    routes[("GET", f"/api/batches/{BATCH['id']}")] = lambda: responses.pop(0)
    clock = {"t": 0.0}

    def advance_sleep(secs):
        clock["t"] += secs

    monkeypatch.setattr(cli.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(cli.time, "sleep", advance_sleep)
    assert cli.main(["batch", "status", BATCH["id"], "--wait", "10"]) == 0
    # Every poll is light; the transcripts are read once, at the end.
    assert [request["params"] for request in sent] == [{"segments": "false"}] * 2 + [None]
    assert json.loads(capsys.readouterr().out)["done"] is True


def test_batch_status_wait_exits_1_when_the_batch_stays_running(api, capsys, monkeypatch):
    routes, sent = api
    routes[("GET", f"/api/batches/{BATCH['id']}")] = {**BATCH, "done": False}
    clock = {"t": 0.0}

    def advance_sleep(secs):
        clock["t"] += secs

    monkeypatch.setattr(cli.time, "monotonic", lambda: clock["t"])
    monkeypatch.setattr(cli.time, "sleep", advance_sleep)
    assert cli.main(["batch", "status", BATCH["id"], "--wait", "2"]) == 1
    # Every poll is light; the transcripts are read once, at the end.
    assert [request["params"] for request in sent] == [{"segments": "false"}] * 3 + [None]
    assert json.loads(capsys.readouterr().out)["done"] is False


@pytest.mark.parametrize("value", ["0", "-1"])
def test_batch_status_wait_rejects_non_positive_before_any_request(api, value):
    _, sent = api
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["batch", "status", BATCH["id"], "--wait", value])
    assert exit_info.value.code == 2
    assert sent == []


def test_batch_status_without_wait_still_uses_a_single_get(api, capsys):
    routes, sent = api
    routes[("GET", f"/api/batches/{BATCH['id']}")] = BATCH
    assert cli.main(["batch", "status", BATCH["id"]]) == 0
    assert len(sent) == 1
    assert json.loads(capsys.readouterr().out) == BATCH


def test_ai_cited_modes_print_timestamped_items_and_the_dropped_note(api, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "completed"}
    routes[("POST", "/api/jobs/job-1/ai")] = {
        "mode": "action_items_cited", "text": "x", "dropped": 2,
        "items": [{"task": "Send budget", "owner": "Speaker 2", "due": "Friday", "quote": "send the budget by Friday",
                   "start": 65.4, "segment_id": 3}]}
    assert cli.main(["ai", "action-items-cited", "job-1"]) == 0
    assert sent[-1]["json"] == {"mode": "action_items_cited"}
    captured = capsys.readouterr()
    assert "- [1:05] Send budget (owner Speaker 2 | due Friday)" in captured.out
    assert '"send the budget by Friday"' in captured.out and "2 item(s) left out" in captured.err


def test_ai_speaker_names_maps_to_the_server_mode(api, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "completed"}
    routes[("POST", "/api/jobs/job-1/ai")] = {"mode": "speaker_names", "text": "", "items": []}
    assert cli.main(["ai", "speaker-names", "job-1"]) == 0
    assert sent[-1]["json"] == {"mode": "speaker_names"}
    assert "Nothing could be confirmed" in capsys.readouterr().out


@pytest.mark.parametrize("start", [float("nan"), float("inf"), -75, True, "7", None, 1e12])
def test_ai_cited_output_survives_odd_items(api, capsys, start):
    routes, _ = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "completed"}
    routes[("POST", "/api/jobs/job-1/ai")] = {
        "mode": "speaker_names", "text": "t", "items": [
            None, "str", {}, {"label": "Speaker 1"}, {"statement": "S", "quote": None, "start": start, "owner": {"x": 1}, "due": 5},
            {"label": "Speaker 2", "name": "Sam", "quote": "I'm Sam", "start": start}]}
    assert cli.main(["ai", "speaker-names", "job-1"]) == 0
    out = capsys.readouterr().out
    assert "None" not in out and "[-" not in out and "nan" not in out.lower()
    assert "Speaker 2 is Sam" in out and '"I\'m Sam"' in out and "(untitled)" in out


def test_ai_items_that_are_not_a_list_fall_back_to_the_text(api, capsys):
    routes, _ = api
    routes[("GET", "/api/jobs/job-1")] = {"id": "job-1", "status": "completed"}
    routes[("POST", "/api/jobs/job-1/ai")] = {"mode": "summary_cited", "text": "fallback text", "items": "abc"}
    assert cli.main(["ai", "summary-cited", "job-1"]) == 0
    assert capsys.readouterr().out == "fallback text\n"


def test_job_and_transcribe_options_reach_the_server_fields(api, tmp_path, capsys):
    routes, sent = api
    routes[("GET", "/api/jobs")] = {"jobs": [{**JOB, "match": {"start": 65.0, "text": "the budget"}}], "total": 1}
    assert cli.main(["jobs", "list", "--search", "budget"]) == 0
    assert sent[0]["params"]["q"] == "budget" and "00:01:05  the budget" in capsys.readouterr().out

    args = cli.build_parser().parse_args(["transcribe", "a.wav", "--translate", "--keep-audio"])
    fields = cli._model_fields(args)
    assert fields["task"] == "translate" and fields["keep_audio"] is True
    plain = cli._model_fields(cli.build_parser().parse_args(["transcribe", "a.wav"]))
    assert plain["task"] == "transcribe" and plain["keep_audio"] is False
