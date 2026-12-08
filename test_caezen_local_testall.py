"""Testing every chosen job at once (one distinct model at a time), the embedding timing, and deleting a model."""
import threading

import caezen_local_config as cfg
import caezen_local_manage as manage
import caezen_local_testall as testall
from local_ai_fakes import FakeEngine
from test_caezen_app_local_ai import finish, made, point_at  # noqa: F401  (made is a fixture)
from test_caezen_app_local_ai_hw import GB, with_probe

FAST = {"eval_duration": 100_000_000, "prompt_eval_duration": 10_000_000, "load_duration": 3_000_000_000, "total_duration": 4_000_000_000}


def config_for(server, **models):
    return cfg.LocalConfig(mode="this", engine=server.kind, url=server.url, models=tuple(models.items()))


def test_each_distinct_model_is_tested_once_and_shared_between_its_jobs():
    with FakeEngine(models=("a:latest", "b:latest", "embed:latest")) as server:
        server.timings = FAST
        seen = []
        result = testall.run_all(config_for(server, summarise="a:latest", extract="a:latest", draft="b:latest", search="embed:latest"),
                                 None, {}, progress=seen.append, client=server.client())
    assert result["ok"] and [r["task"] for r in result["rows"]] == ["summarise", "extract", "draft", "search"]
    assert [(p["index"], p["total"], p["model"]) for p in seen] == [(1, 3, "a:latest"), (2, 3, "b:latest"), (3, 3, "embed:latest")]
    chats = [q for q in server.requests if q["path"] == "/api/chat"]
    assert len(chats) == 2  # a and b once each, never one per job
    rows = {r["task"]: r for r in result["rows"]}
    assert rows["summarise"]["shared_with"] == ["extract"] and rows["extract"]["shared_with"] == ["summarise"] and rows["draft"]["shared_with"] == []
    assert rows["search"]["writing_tokens_per_second"] is None and rows["search"]["reading_tokens_per_second"] > 0
    assert rows["summarise"]["verdict"]["word"] and rows["search"]["verdict"]["word"]


def test_models_are_tested_one_after_another():
    with FakeEngine(models=("a:latest", "b:latest")) as server:
        active, worst = [0], [0]
        lock = threading.Lock()

        def slow(system, user, json_mode):
            with lock:
                active[0] += 1
                worst[0] = max(worst[0], active[0])
            with lock:
                active[0] -= 1
            return "ok"
        server.replies = slow
        testall.run_all(config_for(server, summarise="a:latest", draft="b:latest"), None, {}, client=server.client())
    assert worst[0] == 1


def test_cancel_stops_between_models_and_keeps_the_rows_so_far():
    with FakeEngine(models=("a:latest", "b:latest")) as server:
        cancel = threading.Event()
        result = testall.run_all(config_for(server, summarise="a:latest", draft="b:latest"), None, {},
                                 progress=lambda p: cancel.set() if p["index"] == 1 else None, cancel=cancel, client=server.client())
    assert not result["ok"] and result["error"] == "Testing was cancelled." and [r["task"] for r in result["rows"]] == ["summarise"]


def test_nothing_chosen_and_an_unreachable_server():
    with FakeEngine() as server:
        assert testall.run_all(config_for(server), None, {}, client=server.client())["error"] == "No model is chosen yet."
        server.fail_with = (500, {"error": "boom"})
        (row,) = testall.run_all(config_for(server, draft="small:latest"), None, {}, client=server.client())["rows"]
    assert not row["ok"] and row["error"] and row["verdict"] is None


def test_a_slow_job_gets_advice_for_that_job():
    with FakeEngine(models=("big:latest", "tiny:latest")) as server:
        server.timings = {"eval_duration": 7_000_000_000, "prompt_eval_duration": 100_000_000}
        server.ps_models = [{"name": "big:latest", "size": 1000, "size_vram": 400}]
        hw = {"ram_total": 16 * GB, "gpus": [{"name": "Card", "vram": 8 * GB, "integrated": False, "unified": False, "vram_known": True}]}
        sizes = {"big:latest": 9 * GB, "tiny:latest": 1 * GB}
        rows = testall.run_all(config_for(server, summarise="big:latest", draft="big:latest"), hw, sizes, client=server.client())["rows"]
    assert [r["verdict"]["level"] for r in rows] == ["too_slow", "too_slow"] and rows[0]["size_bytes"] == 9 * GB
    assert [r["advice"][0]["action"] for r in rows] == [{"kind": "use", "model": "tiny:latest", "task": "summarise"},
                                                        {"kind": "use", "model": "tiny:latest", "task": "draft"}]


def test_embedding_timing_uses_ollamas_own_numbers_and_otherwise_says_approximate():
    with FakeEngine(models=("embed:latest",)) as server:
        server.timings = {"total_duration": 1_500_000_000, "load_duration": 1_000_000_000}  # 5 tokens in 0.5 s
        r = manage.embed_run(config_for(server, search="embed:latest"), server.client())
        assert r["ok"] and r["reading_tokens_per_second"] == 10.0 and not r["approximate"]
        embeds = [q for q in server.requests if q["path"] == "/api/embed"]
        assert len(embeds) == 2 and len(embeds[1]["body"]["input"][0]) > 600  # a warm-up, then a paragraph
        server.timings = {}
        r = manage.embed_run(config_for(server, search="embed:latest"), server.client())
        assert r["ok"] and r["approximate"]
    with FakeEngine("openai", models=("embed:latest",)) as server:
        assert manage.embed_run(config_for(server, search="embed:latest"), server.client())["approximate"]


# ----- the bridge -----

def test_the_bridge_tests_every_job_with_progress_and_allows_a_variant_window(made):
    with FakeEngine(models=("a:latest", "b:latest")) as server:
        with_probe(made)
        point_at(made, server, {"local_ai_model_summarise": "a:latest", "local_ai_model_draft": "b:latest"})
        made._variant = "test"
        assert made.local_ai_test_all()["ok"]
        job = finish(made)
    assert job["kind"] == "test" and job["progress"]["total"] == 2 and job["result"]["ok"] and len(job["result"]["rows"]) == 2


def test_cancel_works_on_a_test(made):
    with FakeEngine() as server:
        point_at(made, server, {"local_ai_model_summarise": "small:latest"})
        gate = threading.Event()
        server.replies = lambda s, u, j: gate.wait(5) and "ok"
        made.local_ai_test_all()
        assert made.local_ai_cancel()["ok"]
        gate.set()
        finish(made)


def installed_made(made, server, **models):
    point_at(made, server, models)
    made.local_ai_detect()
    finish(made)


def test_delete_removes_an_installed_model_nothing_uses(made):
    with FakeEngine(models=("keep:latest", "old:latest")) as server:
        server.sizes = {"old:latest": 3 * GB}
        installed_made(made, server, local_ai_model_summarise="keep:latest")
        r = made.local_ai_delete_model("old:latest")
        assert r["ok"] and server.models == ["keep:latest"] and "old:latest" not in made._lai_sizes


def test_delete_refuses_what_it_should(made):
    with FakeEngine(models=("keep:latest", "old:latest")) as server:
        installed_made(made, server, local_ai_model_summarise="keep:latest")
        assert "still uses" in made.local_ai_delete_model("keep:latest")["message"] and "keep:latest" in server.models
        assert "still uses" in made.local_ai_delete_model("keep")["message"] and "keep:latest" in server.models  # same model, other spelling
        assert "isn't installed" in made.local_ai_delete_model("ghost:latest")["message"]
        for bad in ("", "../etc", "a b", 7, None, "x" * 200):
            assert not made.local_ai_delete_model(bad)["ok"]
        assert not any(q["method"] == "DELETE" for q in server.requests)
        made._variant = "test"
        assert not made.local_ai_delete_model("old:latest")["ok"] and "old:latest" in server.models


def test_delete_is_refused_for_another_computer_and_other_engines(made):
    with FakeEngine(models=("old:latest",)) as server:
        made.local_ai_save({"local_ai_mode": "other", "local_ai_engine": "ollama", "local_ai_url": server.url})
        assert "Delete it on that computer" in made.local_ai_delete_model("old:latest")["message"]
        made.local_ai_save({"local_ai_mode": "this", "local_ai_engine": "openai"})
        assert not made.local_ai_delete_model("old:latest")["ok"] and not any(q["method"] == "DELETE" for q in server.requests)


# ----- final fixes -----

def test_every_run_starts_its_prompt_with_a_new_id_so_nothing_is_cached():
    with FakeEngine() as server:
        for _ in range(2):
            manage.trial_run(config_for(server, summarise="small:latest"), "summarise", server.client())
    systems = [q["body"]["messages"][0]["content"] for q in server.requests if q["path"] == "/api/chat"]
    assert len(set(systems)) == 2 and all(s.startswith("[") for s in systems)


def test_reading_speed_is_not_reported_from_a_handful_of_tokens():
    with FakeEngine() as server:
        server.timings = {"prompt_eval_count": 4, "prompt_eval_duration": 1_000_000, "eval_duration": 1_000_000_000}
        r = manage.trial_run(config_for(server, summarise="small:latest"), "summarise", server.client())
        assert r["reading_tokens_per_second"] is None and r["writing_tokens_per_second"] == 7.0
        server.timings = {"prompt_eval_count": 10, "prompt_eval_duration": 1_000_000_000}
        assert manage.trial_run(config_for(server, summarise="small:latest"), "summarise", server.client())["reading_tokens_per_second"] == 10.0


def test_an_estimated_token_count_makes_the_embedding_figure_approximate():
    with FakeEngine(models=("embed:latest",)) as server:
        server.timings = {"prompt_eval_count": 0, "total_duration": 1_500_000_000, "load_duration": 1_000_000_000}
        assert manage.embed_run(config_for(server, search="embed:latest"), server.client())["approximate"]


def test_spellings_of_one_model_are_tested_once():
    with FakeEngine(models=("a:latest",)) as server:
        result = testall.run_all(config_for(server, summarise="a", extract="a:latest"), None, {}, client=server.client())
    assert len([q for q in server.requests if q["path"] == "/api/chat"]) == 1 and len(result["rows"]) == 2
    assert result["rows"][0]["shared_with"] == ["extract"]


def test_delete_rechecks_the_jobs_just_before_deleting(made):
    with FakeEngine(models=("keep:latest", "old:latest")) as server:
        installed_made(made, server, local_ai_model_summarise="keep:latest")
        real, calls = made._lai_config, [0]

        def changing():
            calls[0] += 1
            config = real()
            return config if calls[0] < 2 else cfg.LocalConfig(config.mode, config.engine, config.url, (("draft", "old:latest"),))
        made._lai_config = changing
        r = made.local_ai_delete_model("old:latest")
    assert not r["ok"] and "still uses" in r["message"] and "old:latest" in server.models
