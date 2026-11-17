"""Tests for caezen_model_mix: each model's share of Claude Code tokens over a window, read from the transcripts.

Transcripts are real files in a temp folder. The scan's line reader is wrapped to count what it reads, which is how
the incremental behaviour is checked.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import caezen_model_mix
from caezen_memory import encode
from caezen_model_mix import WINDOWS, ModelMix, friendly_name, window_bounds
from caezen_move_paths import long_path, make_dirs

HOUR = 3_600_000
DAY = 86_400_000
T0 = int(datetime(2026, 11, 17, 10, 0, tzinfo=timezone.utc).timestamp() * 1000)
OPUS = "claude-opus-5-5-20260101"
SONNET = "claude-sonnet-5-5"


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def line(at, mid, model=OPUS, inp=10, out=20, cc=5, cr=100, typ="assistant", rid="req-1") -> str:
    row = {"type": typ, "timestamp": iso(at), "requestId": rid, "sessionId": "s",
           "message": {"id": mid, "model": model,
                       "usage": {"input_tokens": inp, "output_tokens": out,
                                 "cache_creation_input_tokens": cc, "cache_read_input_tokens": cr}}}
    return json.dumps(row) + "\n"


def write(path: Path, text: str, mode="w") -> None:
    make_dirs(path.parent)
    with open(long_path(path), mode, encoding="utf-8", newline="") as fh:
        fh.write(text)


def model_row(summary, name):
    return next(m for m in summary["models"] if m["name"] == name)


@pytest.fixture
def counted(monkeypatch):
    """Counts how many lines the scan has read (lines with an assistant usage record are the ones that matter)."""
    calls = []
    original = caezen_model_mix._take_line

    def spy(raw, db):
        calls.append(raw)
        return original(raw, db)

    monkeypatch.setattr(caezen_model_mix, "_take_line", spy)
    return calls


# ----- names and windows -----

@pytest.mark.parametrize("model, name", [
    ("claude-opus-5-5-20260101", "Opus 5.5"),
    ("claude-opus-5-5", "Opus 5.5"),
    ("claude-sonnet-5-5", "Sonnet 5.5"),
    ("claude-haiku-5-5", "Haiku 5.5"),
    ("claude-fable-5-2", "Fable 5.2"),
    ("claude-3-5-sonnet-20241022", "Sonnet 3.5"),
    ("gpt-something", "gpt-something"),
])
def test_model_ids_read_as_family_and_version_and_unknown_ids_stay_raw(model, name):
    assert friendly_name(model) == name


def test_session_and_week_start_where_the_usage_windows_reset_and_fall_back_to_the_span_without_them():
    windows = [{"key": "five_hour", "resets_at": iso(T0 + 4 * HOUR)}, {"key": "seven_day", "resets_at": iso(T0 + 4 * DAY)}]
    start, end, label = window_bounds("session", T0, windows)  # resets 4h from now, so the window began 1h ago
    assert (start, end, label) == (T0 - HOUR, T0, "This session window")
    start, end, label = window_bounds("week", T0, windows)  # resets in 4 days, so the week began 3 days ago
    assert (start, end, label) == (T0 - 3 * DAY, T0, "This week")
    assert window_bounds("session", T0, []) == (T0 - 5 * HOUR, T0, "This session window")
    assert window_bounds("week", T0, [])[0] == T0 - 7 * DAY
    assert window_bounds("30d", T0, windows) == (T0 - 30 * DAY, T0, "Last 30 days")


# ----- scanning -----

def _sample_tree(root: Path) -> None:
    write(root / "proj" / "session.jsonl",
          line(T0, "m1")                                   # counted: 35 tokens, 100 cache reads
          + line(T0, "m1")                                 # the same message written again while streaming
          + json.dumps({"type": "user", "timestamp": iso(T0), "message": {"content": "hi"}}) + "\n"
          + line(T0 + 60_000, "m2", model=SONNET, inp=1, out=2, cc=3, cr=0)  # counted: 6 tokens
          + line(T0 + 61_000, "m9", model="<synthetic>", inp=500, out=500)    # skipped: synthetic
          + line(T0 + 61_500, "m1-user", model=OPUS, typ="user"))            # skipped: not an assistant line
    write(root / "proj" / "subagents" / "agent-1.jsonl",
          line(T0 + 120_000, "m3", model=SONNET, inp=4, out=4, cc=0, cr=10))  # counted: 8 tokens


def test_tokens_are_counted_per_model_without_cache_reads_and_duplicates_once(short_tmp):
    root = short_tmp / "projects"
    _sample_tree(root)
    summary = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    opus = model_row(summary, "Opus 5.5")
    sonnet = model_row(summary, "Sonnet 5.5")
    assert (opus["tokens"], opus["messages"], opus["cache_read"]) == (35, 1, 100)
    assert (sonnet["tokens"], sonnet["messages"], sonnet["cache_read"]) == (14, 2, 10)  # m2 and the subagent's m3
    assert summary["total_tokens"] == 49
    assert opus["tokens_percent"] == pytest.approx(71.4) and sonnet["tokens_percent"] == pytest.approx(28.6)
    assert [m["name"] for m in summary["models"]] == ["Opus 5.5", "Sonnet 5.5"]  # largest first


def test_window_edges_are_by_minute_start_and_end_excluded(short_tmp):
    root = short_tmp / "projects"
    _sample_tree(root)
    mix = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR)
    only_first = mix.summary(T0, T0 + 60_000)  # the window ends where m2 starts
    assert model_row(only_first, "Opus 5.5")["messages"] == 1
    assert [m["name"] for m in only_first["models"]] == ["Opus 5.5"]
    later = mix.summary(T0 + 60_000, T0 + HOUR)  # starts on m2's minute: m1 excluded
    assert [m["name"] for m in later["models"]] == ["Sonnet 5.5"]
    assert later["total_tokens"] == 14


def test_a_second_scan_reads_only_the_lines_that_were_appended(short_tmp, counted):
    root = short_tmp / "projects"
    _sample_tree(root)
    mix = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR)
    mix.summary(T0 - HOUR, T0 + HOUR)
    first_pass = len(counted)
    assert first_pass > 0
    session = root / "proj" / "session.jsonl"
    write(session, line(T0 + 180_000, "m4", inp=100, out=0, cc=0, cr=0), mode="a")
    counted.clear()
    summary = mix.summary(T0 - HOUR, T0 + HOUR)
    assert len(counted) == 1  # only the new line
    assert model_row(summary, "Opus 5.5")["tokens"] == 35 + 100


def test_a_line_still_being_written_counts_once_it_is_complete(short_tmp):
    root = short_tmp / "projects"
    session = root / "proj" / "s.jsonl"
    full = line(T0, "partial-1")
    write(session, full[:-1])  # no newline yet: the writer is mid-line
    mix = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR)
    assert mix.summary(T0 - HOUR, T0 + HOUR)["total_tokens"] == 0
    write(session, "\n", mode="a")
    assert mix.summary(T0 - HOUR, T0 + HOUR)["total_tokens"] == 35


def test_a_message_split_across_two_scans_is_counted_once(short_tmp):
    root = short_tmp / "projects"
    session = root / "proj" / "s.jsonl"
    write(session, line(T0, "streamed"))
    mix = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR)
    mix.summary(T0 - HOUR, T0 + HOUR)
    write(session, line(T0, "streamed"), mode="a")  # the same message again, later
    assert mix.summary(T0 - HOUR, T0 + HOUR)["total_tokens"] == 35


def test_the_cache_is_reused_by_a_new_instance_with_no_rereading(short_tmp, counted):
    root = short_tmp / "projects"
    _sample_tree(root)
    cache = short_tmp / "cache.json"
    ModelMix(root, cache, lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    counted.clear()
    again = ModelMix(root, cache, lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    assert counted == []
    assert again["total_tokens"] == 49
    assert json.loads(cache.read_text(encoding="utf-8"))["version"] == 2


def test_a_damaged_cache_is_replaced_and_the_scan_still_answers(short_tmp):
    root = short_tmp / "projects"
    _sample_tree(root)
    cache = short_tmp / "cache.json"
    cache.write_text("{not json", encoding="utf-8")
    summary = ModelMix(root, cache, lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    assert summary["total_tokens"] == 49


def test_buckets_older_than_thirty_five_days_are_dropped_from_the_cache(short_tmp):
    root = short_tmp / "projects"
    write(root / "proj" / "old.jsonl", line(T0 - 40 * DAY, "ancient") + line(T0, "recent"))
    cache = short_tmp / "cache.json"
    ModelMix(root, cache, lambda: T0 + HOUR).summary(T0 - 41 * DAY, T0 + HOUR)
    saved = json.loads(cache.read_text(encoding="utf-8"))
    kept = {int(m) for m in saved["minutes"]}
    assert all(m >= T0 - 35 * DAY for m in kept)
    assert T0 in kept


def test_a_missing_projects_folder_gives_an_empty_mix(short_tmp):
    summary = ModelMix(short_tmp / "absent", short_tmp / "cache.json", lambda: T0).summary(T0 - HOUR, T0 + HOUR)
    assert summary == {"models": [], "total_tokens": 0, "total_weighted": 0.0}


def test_a_transcript_in_a_path_longer_than_260_characters_is_read(short_tmp):
    deep = short_tmp / ("L" * 90) / ("M" * 90)
    root = deep / "projects"
    folder = root / encode("C:\\Work\\Apps\\" + "-".join(["Acorn Farms Horticulture"] * 4))
    write(folder / "session.jsonl", line(T0, "long-1"))
    assert len(str(folder / "session.jsonl")) > 260  # the plain path is past MAX_PATH; only the long form opens it
    summary = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    assert summary["total_tokens"] == 35


# ----- price weighting -----

def test_each_model_row_carries_tokens_weight_and_both_shares(short_tmp):
    root = short_tmp / "projects"
    _sample_tree(root)
    summary = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    opus = model_row(summary, "Opus 5.5")
    # opus-5-5: 10 in x $4, 20 out x $20, 5 cache write x $5, 100 cache read x $0.20, per 1M
    assert opus["weighted"] == pytest.approx(485 / 1e6)
    assert opus["weighted_percent"] == pytest.approx(86.1, abs=0.05)
    assert opus["estimated_price"] is False
    sonnet = model_row(summary, "Sonnet 5.5")  # m2 29.5 + m3 49 (both at sonnet-5-5)
    assert sonnet["weighted"] == pytest.approx(78.5 / 1e6)
    assert sonnet["weighted_percent"] == pytest.approx(13.9, abs=0.05)
    assert summary["total_weighted"] == pytest.approx(563.5 / 1e6)


def test_haiku_heavy_tokens_carry_far_less_weight_than_opus(short_tmp):
    root = short_tmp / "projects"
    write(root / "proj" / "s.jsonl",
          line(T0, "h1", model="claude-haiku-5-5", inp=300_000, out=0, cc=0, cr=0)   # 0.03 USD-equivalent
          + line(T0 + 60_000, "o1", model=OPUS, inp=100_000, out=0, cc=0, cr=0))     # 0.40 USD-equivalent
    summary = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    haiku = model_row(summary, "Haiku 5.5")
    opus = model_row(summary, "Opus 5.5")
    assert haiku["tokens_percent"] == pytest.approx(75.0) and opus["tokens_percent"] == pytest.approx(25.0)
    assert haiku["weighted_percent"] == pytest.approx(7.0, abs=0.05)
    assert opus["weighted_percent"] == pytest.approx(93.0, abs=0.05)


def test_a_model_with_an_estimated_price_is_flagged_on_its_row(short_tmp):
    root = short_tmp / "projects"
    write(root / "proj" / "s.jsonl", line(T0, "x1", model="claude-opus-9-1", inp=10, out=0, cc=0, cr=0))
    summary = ModelMix(root, short_tmp / "cache.json", lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    assert model_row(summary, "Opus 9.1")["estimated_price"] is True


# ----- cache shape -----

def test_the_cache_keeps_the_four_token_types_apart_per_minute(short_tmp):
    root = short_tmp / "projects"
    _sample_tree(root)
    cache = short_tmp / "cache.json"
    ModelMix(root, cache, lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    saved = json.loads(cache.read_text(encoding="utf-8"))
    minute = saved["minutes"][str(T0)]
    assert minute[OPUS] == [10, 20, 5, 100, 1]  # input, output, cache write, cache read, messages


def test_a_version_one_cache_is_rebuilt_not_read(short_tmp):
    root = short_tmp / "projects"
    _sample_tree(root)
    cache = short_tmp / "cache.json"
    stale = {"version": 1, "files": {}, "seen": {}, "minutes": {str(T0): {OPUS: [999, 0, 1]}}}
    cache.write_text(json.dumps(stale), encoding="utf-8")
    summary = ModelMix(root, cache, lambda: T0 + HOUR).summary(T0 - HOUR, T0 + HOUR)
    assert model_row(summary, "Opus 5.5")["tokens"] == 35  # the 999 from the old shape is gone


# ----- Today -----

TZ_PLUS_ONE = timezone(timedelta(hours=1))


def _local(y, mo, d, h, mi, tz):
    return int(datetime(y, mo, d, h, mi, tzinfo=tz).timestamp() * 1000)


def test_today_starts_at_local_midnight_and_ends_now():
    now = _local(2026, 11, 17, 10, 30, TZ_PLUS_ONE)
    start, end, label = window_bounds("today", now, [], tz=TZ_PLUS_ONE)
    assert (start, end, label) == (_local(2026, 11, 17, 0, 0, TZ_PLUS_ONE), now, "Today")


def test_today_just_after_midnight_starts_at_that_midnight_not_yesterday():
    now = _local(2026, 11, 17, 0, 1, TZ_PLUS_ONE)
    assert window_bounds("today", now, [], tz=TZ_PLUS_ONE)[0] == _local(2026, 11, 17, 0, 0, TZ_PLUS_ONE)


def test_today_ignores_the_usage_windows():
    now = _local(2026, 11, 17, 10, 30, TZ_PLUS_ONE)
    windows = [{"key": "five_hour", "resets_at": iso(now + HOUR)}]
    assert window_bounds("today", now, windows, tz=TZ_PLUS_ONE)[0] == _local(2026, 11, 17, 0, 0, TZ_PLUS_ONE)


def test_today_is_the_first_window_key():
    assert list(WINDOWS)[0] == "today"


def test_today_counts_only_messages_from_local_midnight_on(short_tmp):
    root = short_tmp / "projects"
    just_before = _local(2026, 11, 16, 23, 59, TZ_PLUS_ONE)
    just_after = _local(2026, 11, 17, 0, 0, TZ_PLUS_ONE)
    write(root / "proj" / "s.jsonl", line(just_before, "yesterday") + line(just_after, "today"))
    now = _local(2026, 11, 17, 10, 0, TZ_PLUS_ONE)
    start, end, _ = window_bounds("today", now, [], tz=TZ_PLUS_ONE)
    summary = ModelMix(root, short_tmp / "cache.json", lambda: now).summary(start, end)
    assert model_row(summary, "Opus 5.5")["messages"] == 1
