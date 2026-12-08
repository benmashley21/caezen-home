"""Tests for the wizard's "what can this machine run" bridge methods and the test run's placement line. Fake hardware,
a fake model server, invented numbers."""
import caezen_local_config as cfg
from local_ai_fakes import FakeEngine
from test_caezen_app_local_ai import finish, made, point_at  # noqa: F401  (made is a fixture)

# ----- what this machine can run -----

GB = 1024 ** 3


def invented_hardware(ram=16, vram=8, disk=100):
    gpus = [{"name": "Invented RTX 9000 <b>", "vram": vram * GB, "integrated": False, "unified": False}] if vram else []
    return {"os": "Windows", "ram_total": ram * GB, "ram_available": 6 * GB, "gpus": gpus, "disk_free": disk * GB, "notes": [], "remote": False}


def with_probe(api, **kw):
    calls = []
    api._lai_probe = lambda: calls.append(1) or invented_hardware(**kw)
    return calls


def test_opening_settings_never_reads_the_hardware(made):
    calls = with_probe(made)
    made.local_ai_state()
    made.local_ai_save({"local_ai_mode": "this"})
    assert calls == []


def test_hardware_gives_the_reading_and_ratings_for_suggestions_and_installed_models(made):
    calls = with_probe(made, ram=16, vram=8)
    with FakeEngine(models=("big:latest", "small:latest", "odd:latest")) as server:
        server.sizes = {"big:latest": 20 * GB, "small:latest": 2 * GB}
        point_at(made, server)
        made.local_ai_detect()
        finish(made)
        r = made.local_ai_hardware()
    assert r["ok"] and not r["remote"] and r["hardware"]["ram_total"] == 16 * GB and r["hardware"]["gpus"][0]["vram"] == 8 * GB
    assert {n: f["rating"] for n, f in r["fits"]["installed"].items()} == {"big:latest": "too_big", "small:latest": "fast", "odd:latest": "unknown"}
    sug = r["fits"]["suggestions"]
    assert sug["qwen3:4b"]["rating"] == "fast" and sug["qwen3:8b"]["rating"] == "fast" and sug["qwen3:14b"]["rating"] == "slow"
    assert sug["nomic-embed-text"]["bytes"] > 0 and sug["qwen3:4b"]["label"] == "Fast"
    made.local_ai_hardware()
    assert calls == [1]  # the reading is reused for a minute


def test_a_low_disk_warns_on_the_downloads_that_do_not_fit(made):
    with_probe(made, disk=4)
    made.local_ai_save({"local_ai_mode": "this"})
    sug = made.local_ai_hardware()["fits"]["suggestions"]
    assert sug["qwen3:8b"]["disk"].startswith("Only 4.0 GB is free") and sug["qwen3:4b"]["disk"] == "" and sug["qwen3:14b"]["disk"]


def test_another_computer_is_not_probed_and_the_choice_drives_the_ratings(made):
    calls = with_probe(made)
    made.local_ai_save({"local_ai_mode": "other", "local_ai_url": "http://10.0.0.2:11434"})
    r = made.local_ai_hardware({"gpu": "12", "ram": "32"})
    assert r["remote"] and r["hardware"] is None and "another computer's hardware" in r["note"] and calls == []
    assert r["fits"]["suggestions"]["qwen3:14b"]["rating"] == "fast"
    assert made.local_ai_hardware({"gpu": "none", "ram": "8"})["fits"]["suggestions"]["qwen3:8b"]["rating"] == "too_big"
    assert made.local_ai_hardware()["fits"]["suggestions"]["qwen3:4b"]["rating"] == "unknown"
    assert not made.local_ai_hardware({"gpu": "huge", "ram": "8"})["ok"]
    assert made.local_ai_hardware("junk")["fits"]["suggestions"]["qwen3:4b"]["rating"] == "unknown"  # no usable choice: nothing is assumed


def test_a_variant_window_may_read_the_hardware(made):
    with_probe(made)
    made._variant = "test"
    assert made.local_ai_hardware()["ok"]


def test_trial_run_says_where_the_model_ran(made):
    with FakeEngine() as server:
        point_at(made, server, {"local_ai_model_summarise": "small:latest"})
        for ps, text in [([{"name": "small:latest", "size": 1000, "size_vram": 1000}], "Ran fully on the graphics card"),
                         ([{"name": "small:latest", "size": 1000, "size_vram": 400}], "Ran partly on the graphics card (40%)"),
                         ([{"name": "small:latest", "size": 1000, "size_vram": 0}], "Ran on the processor"),
                         ([], "Couldn't tell where it ran"),
                         ([{"name": "small:latest", "size": 1000}], "Couldn't tell where it ran")]:
            server.ps_models = ps
            made.local_ai_trial("summarise")
            assert finish(made)["result"]["placement"] == text


def test_trial_run_on_an_openai_server_is_not_reported():
    from caezen_local_manage import trial_run
    with FakeEngine("openai") as server:
        config = cfg.LocalConfig(mode="this", engine="openai", url=server.url, models=(("summarise", "small:latest"),))
        assert trial_run(config, "summarise", server.client())["placement"] == "Not reported by this engine"


# ----- the test run's speeds -----

def _trial(server, **timings):
    from caezen_local_manage import trial_run
    server.timings = timings
    config = cfg.LocalConfig(mode="this", engine=server.kind, url=server.url, models=(("summarise", "small:latest"),))
    return trial_run(config, "summarise", server.client())


def test_trial_run_keeps_the_model_load_out_of_the_speeds():
    with FakeEngine() as server:  # 11 tokens read, 7 written
        r = _trial(server, load_duration=60_000_000_000, prompt_eval_duration=500_000_000, eval_duration=2_000_000_000)
    assert r["load_seconds"] == 60.0 and r["reading_tokens_per_second"] == 22.0 and r["writing_tokens_per_second"] == 3.5 and not r["approximate"]


def test_trial_run_zero_or_missing_durations_leave_the_figure_out():
    with FakeEngine() as server:
        r = _trial(server, load_duration=0, prompt_eval_duration=0)
        assert r["reading_tokens_per_second"] is None and r["writing_tokens_per_second"] is None and r["load_seconds"] == 0.0
        r = _trial(server)
        assert r["load_seconds"] is None and r["writing_tokens_per_second"] is None and r["ok"]


def test_trial_run_asks_for_a_longer_reply_with_a_cap():
    with FakeEngine() as server:
        _trial(server)
    body = [q for q in server.requests if q["path"] == "/api/chat"][-1]["body"]
    assert body["options"]["num_predict"] == 120 and "three short sentences" in body["messages"][1]["content"]


def test_trial_run_on_an_openai_server_warms_up_then_times_a_second_call():
    with FakeEngine("openai") as server:
        r = _trial(server)
    chats = [q for q in server.requests if q["path"] == "/v1/chat/completions"]
    assert len(chats) == 2 and chats[0]["body"]["max_tokens"] == 4 and chats[1]["body"]["max_tokens"] == 120
    assert r["approximate"] and r["reading_tokens_per_second"] is None and r["load_seconds"] is None
    assert r["writing_tokens_per_second"] is None or r["writing_tokens_per_second"] > 0


def test_trial_result_carries_advice_for_a_slow_model(made):
    with FakeEngine(models=("big:latest", "tiny:latest")) as server:
        server.sizes = {"big:latest": 9 * GB, "tiny:latest": 1 * GB}
        server.ps_models = [{"name": "big:latest", "size": 1000, "size_vram": 400}]
        server.timings = {"eval_duration": 7_000_000_000, "prompt_eval_duration": 100_000_000}  # 1 token/s writing
        with_probe(made, ram=16, vram=8)
        point_at(made, server, {"local_ai_model_summarise": "big:latest"})
        made.local_ai_detect()
        finish(made)
        made.local_ai_trial("summarise")
        r = finish(made)["result"]
    assert r["writing_tokens_per_second"] == 1.0
    assert r["advice"][0]["action"] == {"kind": "use", "model": "tiny:latest"}
