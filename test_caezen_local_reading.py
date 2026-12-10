"""Whole-file extract, repeat collapsing, the up-front time estimate. Everything is injected: a fake client, a fake ledger,
no network."""
import json
from types import SimpleNamespace

import pytest

import caezen_local_collapse as collapse
import caezen_local_config as cfg
import caezen_local_ledger as ledger
import caezen_local_tasks as tasks
from caezen_local_guard import Guard

MODELS = (("summarise", "small"), ("extract", "small"), ("classify", "small"), ("draft", "small"), ("search", "embed"))


class FakeClient:
    """A model client that records every chat and answers from `reply(user)`."""

    def __init__(self, reply=lambda user: "ok"):
        self.reply, self.asked = reply, []

    def models(self):
        return ["small:latest"]

    def chat(self, model, system, user, json_mode=False):
        self.asked.append(user)
        return SimpleNamespace(text=self.reply(user), input_tokens=10, output_tokens=5)


@pytest.fixture
def env(short_tmp):
    root = short_tmp / "Projects"
    root.mkdir()
    (short_tmp / "data").mkdir()
    return root, short_tmp / "data"


def runtime(client, root, data):
    return tasks.Runtime(cfg.LocalConfig(mode="this", engine="ollama", url="http://x", models=MODELS), client, Guard([root]), data)


def log_rows(data, model="small", engine="ollama", rows=()):
    for tokens, ms, ok in rows:
        ledger.record("local_summarise", engine, model, tokens, 10, 1000, ms, ok, data)


# ---- collapse_repeats

def noisy_log():
    lines = []
    for i in range(41):
        lines.append(f"2026-12-01T10:{i % 60:02d}:11Z ERROR db timeout after {100 + i}ms (req {i:08x}ab)")
    for i in range(17):
        lines.append(f"2026-12-01 11:00:{i:02d} WARN retry {i} for job 7f3a9c{i:02d}-aaaa-bbbb-cccc-ddddeeee{i:04d}")
    for i in range(6):
        lines.append(f"Dec  1 12:00:0{i} FATAL out of memory at 0x7ffd{i}abc")
    return "\n".join(lines)


def test_collapse_counts_are_exact_and_keep_first_seen_order():
    out = collapse.collapse_repeats(noisy_log()).splitlines()
    assert len(out) == 3
    assert out[0].endswith("(×41)") and "db timeout after 100ms" in out[0]
    assert out[1].endswith("(×17)") and "retry 0 for job" in out[1]
    assert out[2].endswith("(×6)")


def test_collapse_shows_a_single_occurrence_without_a_count():
    text = "\n".join(["alpha beta gamma delta"] + ["tick 1 ok tick 1 ok tick 1 ok"] * 20 + ["something else entirely here"])
    out = collapse.collapse_repeats(text).splitlines()
    assert out == ["alpha beta gamma delta", "tick 1 ok tick 1 ok tick 1 ok (×20)", "something else entirely here"]


def test_collapse_leaves_non_repetitive_text_unchanged():
    text = "\n".join(f"line about topic {chr(97 + i)} with unique words {chr(65 + i)}{chr(65 + i)}" for i in range(20))
    assert collapse.collapse_repeats(text) == text
    assert collapse.collapse_repeats("") == ""


def test_collapse_is_skipped_when_it_saves_under_30_percent():
    text = "\n".join(["error 1 happened here today"] * 2 + [f"distinct line {chr(97 + i)} with some words" for i in range(10)])
    assert collapse.collapse_repeats(text) == text


# ---- summarise uses it, classify does not

def test_summarise_sends_the_collapsed_text(env):
    root, data = env
    (root / "a.log").write_text(noisy_log())
    client = FakeClient(lambda user: "- summary")
    assert tasks.summarise(runtime(client, root, data), str(root / "a.log")) == "- summary"
    assert len(client.asked) == 1
    assert "(×41)" in client.asked[0] and "(×17)" in client.asked[0] and client.asked[0].count("\n") < 8
    assert "occurred N times" in tasks.SUMMARY_SYSTEM


def test_classify_does_not_collapse_items(env):
    root, data = env
    (root / "f.txt").write_text("\n".join(["great app 1"] * 30))
    client = FakeClient(lambda user: json.dumps({"labels": ["good"] * user.count("great app")}))
    out = tasks.classify(runtime(client, root, data), str(root / "f.txt"), "good, bad")
    assert "good=30" in out and "×" not in client.asked[0]
    assert client.asked[0].count("great app") == 20


# ---- extract over the whole file

def invoice(n_parts):
    filler = "\n".join(f"line item {chr(97 + i % 26)}{chr(97 + i // 26 % 26)} widget " + "w" * 40 for i in range(220))
    return "\n\n".join([filler] * n_parts)


def test_extract_finds_a_field_in_a_later_chunk(env):
    root, data = env
    body = invoice(2) + "\nTOTAL DUE 1234.50\nDue date 2027-01-31\n"
    (root / "inv.txt").write_text(body)
    assert len(body) > tasks.CHUNK_CHARS

    def reply(user):
        found = "TOTAL DUE" in user
        return json.dumps({"total": "1234.50" if found else None, "due": "2027-01-31" if found else None})

    client = FakeClient(reply)
    out = tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["total", "due"])
    assert json.loads(out) == {"total": "1234.50", "due": "2027-01-31"}
    assert len(client.asked) >= 2 and "read" not in out


def test_extract_stops_once_every_field_is_found_and_only_asks_for_missing_ones(env):
    root, data = env
    (root / "inv.txt").write_text(invoice(3))
    answers = iter([{"a": 1, "b": None}, {"b": 2}, {"never": 1}])
    client = FakeClient(lambda user: json.dumps(next(answers)))
    out = tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a", "b"])
    assert json.loads(out) == {"a": 1, "b": 2}
    assert len(client.asked) == 2
    assert 'Fields: ["a", "b"]' in client.asked[0] and 'Fields: ["b"]' in client.asked[1]


def test_extract_survives_a_bad_chunk_and_says_what_was_not_found(env):
    root, data = env
    (root / "inv.txt").write_text(invoice(3))
    calls = []

    def reply(user):
        calls.append(user)
        if len(calls) <= 2:
            return "not json at all"  # the first chunk: both attempts bad
        return json.dumps({"a": None, "b": 7})

    client = FakeClient(reply)
    out = tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a", "b"])
    first = out.splitlines()[0]
    assert json.loads(first) == {"a": None, "b": 7}
    assert "not found: a" in out and "parts" in out


def test_extract_with_every_chunk_bad_fails(env):
    root, data = env
    (root / "inv.txt").write_text("text")
    with pytest.raises(tasks.TaskError, match="valid JSON"):
        tasks.extract(runtime(FakeClient(lambda user: "nope"), root, data), str(root / "inv.txt"), ["a"])


def test_extract_respects_max_chunks(env, monkeypatch):
    root, data = env
    (root / "inv.txt").write_text(invoice(4))
    monkeypatch.setattr(tasks, "MAX_CHUNKS", 2)
    client = FakeClient(lambda user: json.dumps({"a": None}))
    out = tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a"])
    total = len(tasks._pack(tasks.chunk_text(invoice(4))))
    assert len(client.asked) == 2 and f"(read 2 of {total} parts; not found: a)" in out


# ---- reading speed and the up-front estimate

def test_reading_speed_is_the_median_of_recent_qualifying_ok_lines(env):
    _, data = env
    log_rows(data, rows=[(1000, 10000, True), (2000, 10000, True), (3000, 10000, True),  # 100, 200, 300 tokens/s
                         (100, 1, True),  # under 500 tokens: ignored
                         (9000, 10000, False)])  # failed: ignored
    log_rows(data, model="other", rows=[(5000, 1000, True)])
    assert ledger.reading_speed("ollama", "small", data) == 200
    assert ledger.reading_speed("ollama", "other", data) == 5000
    assert ledger.reading_speed("openai", "small", data) == 0.0


def test_reading_speed_only_uses_the_latest_twenty(env):
    _, data = env
    log_rows(data, rows=[(1000, 10000, True)] * 5 + [(3000, 10000, True)] * 20)  # 100 x5 then 300 x20
    assert ledger.reading_speed("ollama", "small", data) == 300


def test_default_speed_applies_without_history(env):
    root, data = env
    client = FakeClient()
    with pytest.raises(tasks.Unavailable, match=r"about 6 minutes on the local model \(small\)"):  # 90 KB: 22.5k tokens at 60/s = 375 s
        tasks.check_time(runtime(client, root, data), "summarise", 90000)
    tasks.check_time(runtime(client, root, data), "summarise", 70000)  # 17.5k tokens at 60/s: 292 s, fits


def test_estimate_uses_the_ledger_speed(env):
    root, data = env
    client = FakeClient()
    log_rows(data, rows=[(5000, 50000, True)])  # 100 tokens/s: 98 KB is 245 s, fits
    tasks.check_time(runtime(client, root, data), "summarise", 98000)


def test_an_over_budget_job_is_refused_before_any_model_call(env):
    root, data = env
    (root / "big.log").write_text("\n".join(f"e {chr(97 + i % 26)}{chr(97 + i // 26 % 26)}{chr(97 + i // 676)} " + "x" * 90 for i in range(1200)))
    client = FakeClient()
    out = tasks.call("local_summarise", "summarise", lambda rt: tasks.summarise(rt, str(root / "big.log")),
                     make=lambda t: runtime(client, root, data))
    assert out.startswith("unavailable: this would take about") and "do it yourself, or narrow it down." in out
    assert client.asked == []


def test_extract_and_classify_are_also_refused_up_front(env):
    root, data = env
    (root / "inv.txt").write_text(invoice(10))
    (root / "f.txt").write_text("\n".join(f"item {chr(97 + i % 26)}{chr(97 + i // 26)} " + "y" * 280 for i in range(500)))
    client = FakeClient()
    with pytest.raises(tasks.Unavailable):
        tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a"])
    log_rows(data, rows=[(1000, 100000, True)])  # 10 tokens/s: even a short items file is too slow
    with pytest.raises(tasks.Unavailable):
        tasks.classify(runtime(client, root, data), str(root / "f.txt"), "a, b")
    assert client.asked == []


def test_time_budget_is_five_minutes():
    assert tasks.TIME_BUDGET == 300
