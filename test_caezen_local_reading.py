"""Whole-file extract, repeat collapsing, the up-front time estimate. Everything is injected: a fake client, a fake ledger,
no network."""
import json
from types import SimpleNamespace

import pytest

import caezen_local_collapse as collapse
import caezen_local_config as cfg
import caezen_local_ledger as ledger
import caezen_local_pacing as pacing
import caezen_local_tasks as tasks
from caezen_local_engine import EngineError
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
    assert out[0].endswith("(×41; numbers vary)") and "db timeout after 100ms" in out[0]
    assert out[1].endswith("(×17; numbers vary)") and "retry 0 for job" in out[1]
    assert out[2].endswith("(×6)")


def test_collapse_keeps_status_codes_apart_with_exact_counts():
    lines = [f"GET /api/x 200 {ms + 3}ms" for ms in range(50)] + [f"GET /api/x 500 {ms * 7}ms" for ms in range(3)] \
        + [f"GET /api/x 404 {ms + 90}ms" for ms in range(2)]
    out = collapse.collapse_repeats("\n".join(lines)).splitlines()
    assert out == ["GET /api/x 200 3ms (×50; numbers vary)", "GET /api/x 500 0ms (×3; numbers vary)",
                   "GET /api/x 404 90ms (×2; numbers vary)"]


def test_collapse_keeps_ports_apart_and_merges_many_durations():
    lines = ["connect to db port 5432 failed after %dms" % (10 + i) for i in range(12)]
    lines += ["connect to db port 6379 failed after %dms" % (10 + i) for i in range(8)]
    out = collapse.collapse_repeats("\n".join(lines)).splitlines()
    assert out == ["connect to db port 5432 failed after 10ms (×12; numbers vary)",
                   "connect to db port 6379 failed after 10ms (×8; numbers vary)"]
    many = "\n".join("request took %d ms" % (i * 3 + 1) for i in range(30))
    assert collapse.collapse_repeats(many) == "request took 1 ms (×30; numbers vary)"


def test_collapse_handles_crlf_lines():
    out = collapse.collapse_repeats("\r\n".join(["job 7 finished ok"] * 10))
    assert out == "job 7 finished ok (×10)"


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
    assert "(×41;" in client.asked[0] and "(×17;" in client.asked[0] and client.asked[0].count("\n") < 8
    assert "numbers vary" in tasks.SUMMARY_SYSTEM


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
    with pytest.raises(tasks.Unavailable, match=r"about 8 minutes on the local model \(small\) \(speed not measured yet; a smaller job first will measure it\)"):
        pacing.check_time(runtime(client, root, data), "summarise", 90000)  # 30k tokens at 60/s = 500 s
    pacing.check_time(runtime(client, root, data), "summarise", 50000)  # 16.7k tokens at 60/s: 278 s, fits


def test_estimate_uses_the_ledger_speed_and_says_minute_in_the_singular(env):
    root, data = env
    client = FakeClient()
    log_rows(data, rows=[(5000, 50000, True)])  # 100 tokens/s: 80 KB is 267 s, fits
    pacing.check_time(runtime(client, root, data), "summarise", 80000)
    with pytest.raises(tasks.Unavailable) as err:
        pacing.check_time(runtime(client, root, data), "summarise", 95000)  # 317 s: 5 minutes, speed was measured
    assert "about 5 minutes" in str(err.value) and "not measured" not in str(err.value)


def test_refusal_says_1_minute_in_the_singular(env, monkeypatch):
    root, data = env
    monkeypatch.setattr(pacing, "TIME_BUDGET", 20)
    with pytest.raises(tasks.Unavailable, match=r"about 1 minute on the local model"):
        pacing.check_time(runtime(FakeClient(), root, data), "summarise", 5400)  # 30 s



def test_an_over_budget_job_is_refused_before_any_model_call(env):
    root, data = env
    (root / "big.log").write_text("\n".join(f"e {chr(97 + i % 26)}{chr(97 + i // 26 % 26)}{chr(97 + i // 676)} " + "x" * 90 for i in range(1200)))
    client = FakeClient()
    out = tasks.call("local_summarise", "summarise", lambda rt: tasks.summarise(rt, str(root / "big.log")),
                     make=lambda t: runtime(client, root, data))
    assert out.startswith("unavailable: this would take about") and "do it yourself, or narrow it down." in out
    assert client.asked == []


def test_classify_is_refused_up_front_and_extract_only_when_one_part_cannot_fit(env):
    root, data = env
    (root / "inv.txt").write_text(invoice(10))
    (root / "f.txt").write_text("\n".join(f"item {chr(97 + i % 26)}{chr(97 + i // 26)} " + "y" * 280 for i in range(500)))
    client = FakeClient(lambda user: json.dumps({"a": "x"}))
    tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a"])  # a big file is fine: it is read part by part
    assert len(client.asked) == 1
    client.asked.clear()
    log_rows(data, rows=[(1000, 100000, True)])  # 10 tokens/s: 12000 chars (4000 tokens) is 400 s
    with pytest.raises(tasks.Unavailable):
        tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a"])
    with pytest.raises(tasks.Unavailable):
        tasks.classify(runtime(client, root, data), str(root / "f.txt"), "a, b")
    assert client.asked == []


# ---- the loops watch the clock

@pytest.fixture
def clock(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(tasks.time, "monotonic", lambda: now[0])
    return now


def test_extract_stops_when_the_time_budget_would_be_passed(env, clock):
    root, data = env
    (root / "inv.txt").write_text(invoice(4))

    def reply(user):
        clock[0] += 100  # every model call takes 100 s
        return json.dumps({"a": None, "b": "found"})

    client = FakeClient(reply)
    out = tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a", "b"])
    total = len(tasks._pack(tasks.chunk_text(invoice(4))))
    assert len(client.asked) == 2  # 3rd would end at 320 s with the 1.2 margin
    lines = out.splitlines()
    assert json.loads(lines[0]) == {"a": None, "b": "found"}
    assert lines[1] == f"(read 2 of {total} parts; not found: a; stopped: time budget)"


def test_extract_returns_a_partial_result_on_a_mid_loop_engine_error(env):
    root, data = env
    (root / "inv.txt").write_text(invoice(3))

    def reply(user):
        if len(client.asked) > 1:
            raise EngineError("the model server went away")
        return json.dumps({"a": 1, "b": None})

    client = FakeClient(reply)
    out = tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a", "b"])
    lines = out.splitlines()
    assert json.loads(lines[0]) == {"a": 1, "b": None}
    assert "read 1 of" in lines[1] and "not found: b" in lines[1] and "stopped: the model server went away" in lines[1]


def test_extract_engine_error_on_the_first_part_still_raises(env):
    root, data = env
    (root / "inv.txt").write_text("text")

    def reply(user):
        raise EngineError("down")

    with pytest.raises(EngineError):
        tasks.extract(runtime(FakeClient(reply), root, data), str(root / "inv.txt"), ["a"])


def test_extract_treats_placeholders_as_missing(env):
    root, data = env
    (root / "inv.txt").write_text(invoice(2))
    answers = iter([{"a": "N/A", "b": " Unknown ", "c": "", "d": "not specified"}, {"a": "x", "b": "-", "c": "NONE", "d": "null"},
                    {"b": "y", "c": "z", "d": "w"}])
    client = FakeClient(lambda user: json.dumps(next(answers)))
    out = tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a", "b", "c", "d"])
    assert json.loads(out.splitlines()[0]) == {"a": "x", "b": "y", "c": "z", "d": "w"}
    assert 'Fields: ["b", "c", "d"]' in client.asked[2]


def test_summarise_returns_what_it_has_when_time_runs_out(env, clock):
    root, data = env
    (root / "big.log").write_text("\n".join(f"event {chr(97 + i % 26)}{chr(97 + i // 26)} " + "x" * 50 for i in range(600)))

    def reply(user):
        clock[0] += 100
        return "part summary"

    client = FakeClient(reply)
    out = tasks.summarise(runtime(client, root, data), str(root / "big.log"))
    assert out.startswith("part summary\npart summary") and "(stopped: time budget; read 2 of " in out


def test_summarise_with_nothing_done_still_errors(env, clock, monkeypatch):
    root, data = env
    (root / "a.log").write_text("x " * 100)
    monkeypatch.setattr(pacing, "check_time", lambda *a, **k: None)
    monkeypatch.setattr(pacing, "TIME_BUDGET", -1)
    with pytest.raises(tasks.TaskError, match="took too long"):
        tasks.summarise(runtime(FakeClient(), root, data), str(root / "a.log"))


def test_classify_returns_partial_counts_when_time_runs_out(env, clock):
    root, data = env
    (root / "f.txt").write_text("\n".join(f"item {chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(100)))

    def reply(user):
        clock[0] += 100
        return json.dumps({"labels": ["a"] * sum(1 for l in user.splitlines() if l[:1].isdigit())})

    out = tasks.classify(runtime(FakeClient(reply), root, data), str(root / "f.txt"), "a, b")
    assert out.splitlines()[0] == "Sorted 40 of 100 items (stopped: time budget): a=40."


# ---- the ledger records the host

def test_ledger_records_only_the_host_and_speed_matches_it(env):
    _, data = env
    ledger.record("t", "ollama", "small", 1000, 5, 10, 10000, True, data, host="desk.tail1234.ts.net")
    ledger.record("t", "ollama", "small", 3000, 5, 10, 10000, True, data, host="laptop")
    ledger.record("t", "ollama", "small", 2000, 5, 10, 10000, True, data)  # an old line without a host counts for any
    row = ledger.read_lines(data)[0]
    assert row["host"] == "desk.tail1234.ts.net"
    assert "host" not in ledger.read_lines(data)[2]
    assert ledger.reading_speed("ollama", "small", data, host="laptop") == 250  # median of 300 and 200
    assert ledger.reading_speed("ollama", "small", data, host="desk.tail1234.ts.net") == 150  # median of 100 and 200
    assert ledger.reading_speed("ollama", "small", data) == 200


def test_call_writes_the_host_from_the_config_without_a_token_or_port(env):
    root, data = env
    config = cfg.LocalConfig(mode="this", engine="ollama", url="http://desk.example:11434/", models=MODELS)
    rt = tasks.Runtime(config, FakeClient(), Guard([root]), data)
    tasks.call("t", "summarise", lambda r: "x", make=lambda t: rt)
    assert ledger.read_lines(data)[0]["host"] == "desk.example"


def test_time_budget_is_five_minutes():
    assert pacing.TIME_BUDGET == 300


# ---- review round 3

def test_collapse_lists_the_values_of_a_blanked_slot_with_counts():
    counts = ((200, 400), (201, 20), (204, 20), (301, 20), (304, 20), (404, 5), (500, 2))
    text = "\n".join(f"GET /api/items {code} ok" for code, n in counts for _ in range(n))
    assert collapse.collapse_repeats(text) == ("GET /api/items 200 ok (×487; numbers vary: 200×400, 201×20, 204×20, "
                                               "301×20, 304×20, 404×5, 500×2)")


def test_collapse_does_not_list_more_than_20_values_and_bounds_the_length():
    text = "\n".join(f"worker {i} done" for i in range(40))
    assert collapse.collapse_repeats(text) == "worker 0 done (×40; numbers vary)"
    twenty = "\n".join(f"code {c} seen" for c in range(1000, 1020) for _ in range(2))
    out = collapse.collapse_repeats(twenty)
    assert out.startswith("code 1000 seen (×40; numbers vary: 1000×2") and len(out) < 260


def test_collapse_strips_trailing_spaces_before_the_count():
    assert collapse.collapse_repeats("retrying   \n" * 10) == "retrying (×10)"


def test_extract_is_refused_when_one_part_cannot_fit_with_the_pacing_margin(env):
    root, data = env
    (root / "inv.txt").write_text(invoice(3))
    log_rows(data, rows=[(1500, 100000, True)])  # 15 tokens/s: a 12 KB part is 267 s, 320 s with the 1.2 margin
    client = FakeClient()
    out = tasks.call("local_extract", "extract", lambda rt: tasks.extract(rt, str(root / "inv.txt"), ["a"]),
                     make=lambda t: runtime(client, root, data))
    assert out.startswith("unavailable: this would take about") and client.asked == []
    assert not ledger.read_lines(data)[-1]["ok"]


def test_extract_that_read_nothing_is_unavailable_not_all_null(env, clock, monkeypatch):
    root, data = env
    (root / "inv.txt").write_text(invoice(2))
    monkeypatch.setattr(pacing, "check_time", lambda *a, **k: None)
    monkeypatch.setattr(pacing, "TIME_BUDGET", 1)
    client = FakeClient()
    with pytest.raises(tasks.Unavailable, match="would take too long"):
        tasks.extract(runtime(client, root, data), str(root / "inv.txt"), ["a"])
    assert client.asked == []


def test_more_placeholders_count_as_missing():
    assert all(tasks._missing_value(v) for v in ("Not found", " not mentioned ", "NOT AVAILABLE", "not provided", "n/a"))
    assert not tasks._missing_value(0) and not tasks._missing_value("0")


def test_the_pacer_uses_the_larger_of_the_last_call_and_the_size_estimate(env, clock):
    root, data = env
    pacer = pacing.Pacer(runtime(FakeClient(), root, data), "summarise")
    pacer.last = 1.0  # a quick last call, but the next prompt is big: 60000 chars = 20000 tokens = 333 s at 60/s
    assert not pacer.allow(60000) and pacer.allow(6000)


def big_log(root):
    (root / "big.log").write_text("\n".join(f"event {chr(97 + i % 26)}{chr(97 + i // 26)} " + "x" * 50 for i in range(600)))


def test_summarise_keeps_the_last_whole_round_when_round_two_cannot_start(env, clock):
    root, data = env
    big_log(root)

    def reply(user):
        clock[0] += 80
        return "S" * 7000  # three summaries that do not pack into one part: a second round is needed

    out = tasks.summarise(runtime(FakeClient(reply), root, data), str(root / "big.log"))
    assert "(not combined: time budget)" in out and "stopped: time budget; read" not in out
    assert out.startswith("S" * 100)


def test_summarise_says_how_many_part_summaries_it_shows_when_capped(env, clock):
    root, data = env
    big_log(root)

    def reply(user):
        clock[0] += 100
        return "P" * 900

    out = tasks.summarise(runtime(FakeClient(reply), root, data), str(root / "big.log"))
    assert "(stopped: time budget; read 2 of 3 parts)" in out and "(showing the first 1 of 2 part summaries)" in out


def test_summarise_labels_a_run_out_at_the_final_combine(env, clock):
    root, data = env
    big_log(root)

    def reply(user):
        clock[0] += 80
        return "short summary"

    out = tasks.summarise(runtime(FakeClient(reply), root, data), str(root / "big.log"))
    assert out.startswith("short summary\nshort summary") and out.count("(not combined: time budget)") == 1
