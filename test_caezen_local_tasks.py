import json

import pytest

import caezen_local_config as cfg
import caezen_local_ledger as ledger
import caezen_local_tasks as tasks
from caezen_local_guard import Guard
from local_ai_fakes import FakeEngine

MODELS = (("summarise", "small"), ("extract", "small"), ("classify", "small"), ("draft", "small"), ("search", "embed"))


@pytest.fixture
def env(short_tmp):
    root = short_tmp / "Projects"
    root.mkdir()
    (short_tmp / "data").mkdir()
    return root, short_tmp / "data"


def runtime(fake, root, data, models=MODELS):
    config = cfg.LocalConfig(mode="this", engine=fake.kind, url=fake.url, models=models)
    return tasks.Runtime(config, fake.client(), Guard([root]), data)


def word(i: int) -> str:
    """A digit-free, distinct token per number, so test lines do not collapse as repeats."""
    return "".join(chr(97 + (i // 26 ** k) % 26) for k in range(3))


def test_chunk_text_respects_size_and_keeps_every_line():
    text = "\n".join(f"line {i}" for i in range(1000))
    chunks = tasks.chunk_text(text, 500)
    assert all(len(c) <= 500 for c in chunks) and "".join(chunks) == text + ""
    assert tasks.chunk_text("x" * 1200, 500) == ["x" * 500, "x" * 500, "x" * 200]
    assert tasks.chunk_text("   \n", 500) == []


def test_summarise_small_file_is_one_call(env):
    root, data = env
    (root / "a.log").write_text("error: disk full\n")
    with FakeEngine(replies=["- the disk filled up"]) as fake:
        out = tasks.summarise(runtime(fake, root, data), str(root / "a.log"), "errors")
    assert out == "- the disk filled up"
    assert len([r for r in fake.requests if r["path"] == "/api/chat"]) == 1
    assert "Focus on: errors" in fake.requests[-1]["body"]["messages"][1]["content"]


def test_summarise_big_input_maps_then_reduces(env):
    root, data = env
    (root / "big.log").write_text("\n".join(f"event {word(i)} " + "x" * 50 for i in range(600)))  # about 37 KB: several chunks
    seen = []

    def reply(system, user, json_mode):
        seen.append(user)
        return "combined result" if "Combine them" in user else "part summary"

    with FakeEngine(replies=reply) as fake:
        rt = runtime(fake, root, data)
        out = tasks.summarise(rt, str(root / "big.log"))
    assert out == "combined result"
    assert len(seen) >= 4 and all(len(u) < tasks.CHUNK_CHARS + 2000 for u in seen)
    assert rt.input_tokens == 11 * len(seen) and rt.bytes_read > 35000


def test_summarise_too_much_text_is_refused(env, monkeypatch):
    root, data = env
    (root / "big.log").write_text("y" * 5000)
    monkeypatch.setattr(tasks, "CHUNK_CHARS", 100)
    monkeypatch.setattr(tasks, "MAX_CHUNKS", 3)
    with FakeEngine() as fake, pytest.raises(tasks.TaskError, match="too much text"):
        tasks.summarise(runtime(fake, root, data), str(root / "big.log"))


def test_extract_returns_validated_json(env):
    root, data = env
    (root / "inv.txt").write_text("Invoice 42 for Acme, total 100 GBP")
    with FakeEngine(replies=['```json\n{"number": 42, "customer": "Acme", "extra": 1}\n```']) as fake:
        out = tasks.extract(runtime(fake, root, data), str(root / "inv.txt"), "number, customer")
    assert json.loads(out) == {"number": 42, "customer": "Acme"}
    assert fake.requests[-1]["body"]["format"] == "json"


def test_extract_accepts_reply_wrapped_in_one_item_list(env):
    root, data = env
    (root / "inv.txt").write_text("text")
    with FakeEngine(replies=['[{"a": 1, "b": 2}]']) as fake:
        out = tasks.extract(runtime(fake, root, data), str(root / "inv.txt"), ["a", "b"])
        assert json.loads(out) == {"a": 1, "b": 2}
        assert len([r for r in fake.requests if r["path"] == "/api/chat"]) == 1


def test_extract_retries_once_then_succeeds(env):
    root, data = env
    (root / "inv.txt").write_text("text")
    with FakeEngine(replies=["not json at all", '{"a": 1}']) as fake:
        out = tasks.extract(runtime(fake, root, data), str(root / "inv.txt"), ["a"])
        assert json.loads(out) == {"a": 1}
        assert "rejected" in fake.requests[-1]["body"]["messages"][1]["content"]


def test_extract_gives_up_after_one_retry(env):
    root, data = env
    (root / "inv.txt").write_text("text")
    with FakeEngine(replies=['{"b": 1}']) as fake, pytest.raises(tasks.TaskError, match="valid JSON"):
        tasks.extract(runtime(fake, root, data), str(root / "inv.txt"), ["a"])
    assert len([r for r in fake.requests if r["path"] == "/api/chat"]) == 2


def test_extract_bad_fields(env):
    root, data = env
    (root / "t.txt").write_text("t")
    with FakeEngine() as fake, pytest.raises(tasks.TaskError):
        tasks.extract(runtime(fake, root, data), str(root / "t.txt"), " , ")


def labels_reply(label_for):
    def reply(system, user, json_mode):
        items = [l.split(". ", 1)[1] for l in user.splitlines() if l[:1].isdigit()]
        nums = [int(l.split(". ", 1)[0]) for l in user.splitlines() if l[:1].isdigit()]
        return json.dumps({"answers": {str(n): label_for(i) for n, i in zip(nums, items)}})
    return reply


def classify_two(env, replies):
    root, data = env
    (root / "f.txt").write_text("a\nb\nc\n")
    with FakeEngine(replies=replies) as fake:
        out = tasks.classify(runtime(fake, root, data), str(root / "f.txt"), "good,bad")
    return out, [r["body"]["messages"][1]["content"] for r in fake.requests if r["path"] == "/api/chat"]


def test_classify_keyed_answers_in_order_and_shuffled(env):
    ans = lambda *p: "{\"answers\": {" + ", ".join(f'"{n}": "{l}"' for n, l in p) + "}}"
    out, _ = classify_two(env, [ans((1, "good"), (2, "bad"), (3, "good"))])
    assert "good=2" in out and "1 good |" in out and "2 bad |" in out
    out, _ = classify_two(env, [ans((3, "bad"), ("1", "GOOD"), (2, "good"), (9, "bad"))])
    assert "1 good |" in out and "2 good |" in out and "3 bad |" in out  # n=9 ignored


def test_classify_asks_for_the_compact_keyed_shape(env):
    root, data = env
    (root / "f.txt").write_text("a\nb\nc\n")
    with FakeEngine(replies=['{"answers": {"1": "good", "2": "bad"}}', '{"answers": {"3": "good"}}']) as fake:
        tasks.classify(runtime(fake, root, data), str(root / "f.txt"), "good,bad")
    chats = [r["body"]["messages"] for r in fake.requests if r["path"] == "/api/chat"]
    assert len(chats) == 2
    for msgs in chats:
        assert '{"answers": {"1": "<one allowed label>", "2": "unsure"}}' in msgs[0]["content"]
        assert 'Allowed labels: ["good", "bad"]' in msgs[1]["content"]


def test_classify_missing_item_is_retried_for_only_that_item(env):
    first = '{"answers": {"1": "good", "3": "bad"}}'
    out, asked = classify_two(env, [first, '{"answers": {"2": "bad"}}'])
    assert "1 good |" in out and "2 bad |" in out and "3 bad |" in out
    assert len(asked) == 2 and "Items still to label:\n2. b" in asked[1] and "Items (" not in asked[1] and "Allowed labels" in asked[0]


def test_classify_still_missing_is_unsure_and_others_kept(env):
    first = '{"answers": {"1": "good", "3": "bad"}}'
    out, asked = classify_two(env, [first, '{"answers": {}}'])
    assert "1 good |" in out and "2 unsure |" in out and "3 bad |" in out and len(asked) == 2


def test_classify_echoed_label_list_is_not_accepted(env):
    root, data = env
    (root / "f.txt").write_text("a\nb\n")
    with FakeEngine(replies=['{"labels": ["good", "bad"]}', '["good", "bad"]']) as fake:
        out = tasks.classify(runtime(fake, root, data), str(root / "f.txt"), "good,bad")
    assert out.startswith("Sorted 2 items: unsure=2")


def test_classify_legacy_positional_reply_still_accepted(env):
    out, _ = classify_two(env, ['{"labels": ["good", "bad", "good"]}'])
    assert out.startswith("Sorted 3 items: good=2, bad=1")
    out, _ = classify_two(env, ['["bad", "bad", "zzz"]'])
    assert out.startswith("Sorted 3 items: bad=2, unsure=1")


def test_classify_unknown_label_in_keyed_answer_is_unsure(env):
    out, _ = classify_two(env, ['{"answers": {"1": "zzz", "2": "bad", "3": "good"}}'])
    assert "1 unsure |" in out and "2 bad |" in out


def test_classify_lines_csv_and_json(env):
    root, data = env
    (root / "f.txt").write_text("love it\nterrible bug\n\nmeh\n")
    (root / "f.csv").write_text("id,comment\n1,love it\n2,hate it\n")
    (root / "f.json").write_text(json.dumps(["love x", {"text": "bad"}]))
    pick = labels_reply(lambda t: "good" if "love" in t else "bad")
    with FakeEngine(replies=pick) as fake:
        rt = runtime(fake, root, data)
        out = tasks.classify(rt, str(root / "f.txt"), "good, bad")
        assert out.startswith("Sorted 3 items: good=1, bad=2.") and "1 good | love it" in out
        assert tasks.classify(rt, str(root / "f.csv"), ["good", "bad"]).startswith("Sorted 2 items: good=1, bad=1")
        assert tasks.classify(rt, str(root / "f.json"), "good,bad").startswith("Sorted 2 items: good=1, bad=1")


def test_classify_unknown_label_and_wrong_count_become_unsure(env):
    root, data = env
    (root / "f.txt").write_text("a\nb\n")
    with FakeEngine(replies=['{"labels": ["zzz", "GOOD"]}']) as fake:
        out = tasks.classify(runtime(fake, root, data), str(root / "f.txt"), "good,bad")
    assert "unsure=1" in out and "good=1" in out
    with FakeEngine(replies=['{"labels": ["good"]}']) as fake:  # wrong length twice
        out = tasks.classify(runtime(fake, root, data), str(root / "f.txt"), "good,bad")
        assert out.startswith("Sorted 2 items: unsure=2") and len(fake.requests) == 3  # models call + 2 chats


def test_classify_long_result_is_capped_and_saved_to_a_file(env):
    root, data = env
    (root / "f.txt").write_text("\n".join(f"item number {i} with some words" for i in range(300)))
    with FakeEngine(replies=labels_reply(lambda t: "a" if int(t.split()[2]) % 2 else "b")) as fake:
        out = tasks.classify(runtime(fake, root, data), str(root / "f.txt"), "a,b")
    assert len(out) <= tasks.RESULT_CHARS and "a=150" in out and "b=150" in out and "more." in out
    path = out.split("Full list (JSON): ")[1].strip()
    saved = json.loads(open(path, encoding="utf-8").read())
    assert len(saved["items"]) == 300 and saved["counts"] == {"a": 150, "b": 150}
    assert path.startswith(str(data))


def test_classify_limits(env):
    root, data = env
    (root / "f.txt").write_text("\n".join(["x"] * (tasks.MAX_ITEMS + 1)))
    (root / "e.txt").write_text("\n\n")
    with FakeEngine() as fake:
        rt = runtime(fake, root, data)
        with pytest.raises(tasks.TaskError, match="too many"):
            tasks.classify(rt, str(root / "f.txt"), "a,b")
        with pytest.raises(tasks.TaskError, match="no items"):
            tasks.classify(rt, str(root / "e.txt"), "a,b")
        with pytest.raises(tasks.TaskError, match="2 and 20"):
            tasks.classify(rt, str(root / "e.txt"), "only")


# ---- the wrapper and the unavailable paths

def test_call_reports_unavailable_when_off(env):
    out = tasks.call("local_summarise", "summarise", lambda rt: "x", make=lambda task: tasks.make_runtime(task, cfg.LocalConfig(mode="off")))
    assert out.startswith("unavailable:") and "switched off" in out


def test_call_reports_no_model_chosen(env):
    out = tasks.call("t", "summarise", lambda rt: "x",
                     make=lambda task: tasks.make_runtime(task, cfg.LocalConfig(mode="this", models=(("summarise", ""),))))
    assert out.startswith("unavailable: no model is chosen")


def test_call_reports_unreachable_server(env, monkeypatch):
    root, data = env
    with FakeEngine() as fake:
        config = cfg.LocalConfig(mode="this", url=fake.url, models=MODELS)
    out = tasks.call("t", "summarise", lambda rt: rt.chat("summarise", "s", "u"),
                     make=lambda task: tasks.make_runtime(task, config, data_dir=data, settings={}))
    assert out.startswith("unavailable:") and "cannot reach" in out


def test_call_reports_missing_model_on_server_and_logs(env):
    root, data = env
    with FakeEngine(models=("other:latest",)) as fake:
        out = tasks.call("local_summarise", "summarise", lambda rt: rt.chat("summarise", "s", "u"),
                         make=lambda task: runtime(fake, root, data))
    assert out.startswith("unavailable: the model 'small' is not on the model server")
    assert ledger.weekly_totals(data)["errors"] == 1


def test_call_refuses_secret_and_logs_success(env):
    root, data = env
    (root / ".env").write_text("K=1")
    (root / "ok.txt").write_text("fine")
    with FakeEngine(replies=["summary"]) as fake:
        assert tasks.call("local_summarise", "summarise", lambda rt: tasks.summarise(rt, str(root / ".env")),
                          make=lambda t: runtime(fake, root, data)).startswith("refused:")
        assert tasks.call("local_summarise", "summarise", lambda rt: tasks.summarise(rt, str(root / "ok.txt")),
                          make=lambda t: runtime(fake, root, data)) == tasks.UNTRUSTED + "\nsummary"
    week = ledger.weekly_totals(data)
    assert (week["ok"], week["errors"], week["input_tokens"], week["output_tokens"]) == (1, 1, 11, 7)
    assert week["by_tool"]["local_summarise"]["calls"] == 2


def test_call_caps_output_and_turns_surprises_into_errors(env):
    root, data = env
    with FakeEngine() as fake:
        make = lambda t: runtime(fake, root, data)
        assert len(tasks.call("t", "summarise", lambda rt: "z" * 9000, make=make)) <= tasks.RESULT_CHARS
        out = tasks.call("t", "summarise", lambda rt: 1 / 0, make=make)
    assert out.startswith("error: ZeroDivisionError")


def test_make_runtime_uses_guard_roots_from_settings(short_tmp):
    home = short_tmp / "h"
    (home / "Projects").mkdir(parents=True)
    with FakeEngine() as fake:
        config = cfg.LocalConfig(mode="this", url=fake.url, models=MODELS)
        rt = tasks.make_runtime("summarise", config, fake.client(), {"projects_folder": str(home / "Projects")}, home, short_tmp)
    assert any(r.name == "Projects" for r in rt.guard.roots)


def test_status_text_and_never_raises(env):
    root, data = env
    assert "not available" in tasks.status(cfg.LocalConfig(mode="off"), data_dir=data)
    with FakeEngine() as fake:
        config = cfg.LocalConfig(mode="this", url=fake.url, models=MODELS)
        text = tasks.status(config, fake.client(), data)
    assert "ready" in text and "summarise=small" in text and "Last 7 days" in text


def test_classify_near_miss_shapes_are_read(env):
    for reply in ['[{"n": 1, "label": "good"}, {"n": 2, "label": "bad"}, {"n": 3, "label": "good"}]',
                  '{"answers": ["good", "bad", "good"]}',
                  '{"answers": {"1": "good", "2": "bad", "3": "good"}}',
                  '{"1": "good", "2": "bad", "3": "good"}',
                  '{"answers": [{"n": 1.0, "label": "good"}, {"n": "2.0", "label": "bad"}, {"n": 3, "label": "good"}]}']:
        out, asked = classify_two(env, [reply])
        assert out.startswith("Sorted 3 items: good=2, bad=1") and len(asked) == 1, reply


def test_classify_bool_n_is_rejected(env):
    out, _ = classify_two(env, ['{"answers": [{"n": true, "label": "bad"}]}', '{"answers": {}}'])
    assert "unsure=3" in out


def test_classify_legacy_positional_on_retry_and_non_scalar_retries(env):
    first = '{"answers": {"1": "good", "3": "bad"}}'
    out, _ = classify_two(env, [first, '["bad"]'])
    assert out.startswith("Sorted 3 items: good=1, bad=2") and "2 bad |" in out
    out, asked = classify_two(env, ['["good", {"x": 1}, "bad"]', '{"answers": ["bad", "good", "good"]}'])
    assert out.startswith("Sorted 3 items: bad=1, good=2") and len(asked) == 2


def test_classify_keeps_the_other_batches_when_one_batch_gets_an_empty_answer(env):
    root, data = env
    (root / "f.txt").write_text("\n".join(word(i) for i in range(25)) + "\n")
    ok = labels_reply(lambda item: "good")
    with FakeEngine(replies=lambda system, user, json_mode: "" if "1. " + word(0) + "\n" in user + "\n" else ok(system, user, json_mode)) as fake:
        out = tasks.classify(runtime(fake, root, data), str(root / "f.txt"), "good,bad")
    assert "good=5" in out and "unsure=20" in out  # the second batch (5 items) was labelled; the first fell back to unsure


def test_extract_goes_on_to_the_next_part_when_one_part_gets_an_empty_answer(env):
    root, data = env
    (root / "inv.txt").write_text("FIRSTPART " + "\n".join(word(i) * 5 for i in range(6000)) + "\n")
    assert len(tasks.chunk_text((root / "inv.txt").read_text())) > 1
    reply = lambda system, user, json_mode: "" if "FIRSTPART" in user else '{"a": 1}'
    with FakeEngine(replies=reply) as fake:
        out = tasks.extract(runtime(fake, root, data), str(root / "inv.txt"), ["a"])
    first, note = out.split("\n", 1)
    assert json.loads(first) == {"a": 1} and "1 could not be read" in note
