"""Tests for scripts/statusline_feed.py, the status-line command that feeds Caezen Home its usage figures.

Claude Code runs it with the session as JSON on stdin. It runs as a subprocess, the way Claude Code runs it,
with CAEZEN_HOME_DATA pointed at a temp folder, so the user's real usage feed is never touched.
"""
import ast
import json
import os
import subprocess
import sys
import time
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "scripts" / "statusline_feed.py"
RECEIVED = "2026-11-17T12:00:00Z"
PAYLOAD = {
    "session_id": "sess-1",
    "transcript_path": "C:/secret/transcript.jsonl",
    "cwd": "C:/work",
    "model": {"id": "claude-fable", "display_name": "Fable"},
    "cost": {"total_cost_usd": 1.23},
    "rate_limits": {
        "five_hour": {"used_percentage": 18, "resets_at": "2026-11-17T14:30:00Z"},
        "seven_day": {"used_percentage": 9, "resets_at": "2026-11-22T13:00:00Z"},
        "seven_day_sonnet": {"used_percentage": 4, "resets_at": "2026-11-22T13:00:00Z"},
        "model_scoped": [
            {"display_name": "Fable", "utilization": 63, "resets_at": "2026-11-22T13:00:00Z"},
            {"display_name": "Quiet", "utilization": 12, "resets_at": None},
        ],
    },
}


def run(stdin: str, data: Path, no_color=True):
    env = {**os.environ, "CAEZEN_HOME_DATA": str(data)}
    if no_color:
        env["NO_COLOR"] = "1"
    else:
        env.pop("NO_COLOR", None)
    return subprocess.run([sys.executable, str(SCRIPT)], input=stdin, capture_output=True, encoding="utf-8",
                          env=env, timeout=30)


def feed(data: Path) -> dict:
    return json.loads((data / "usage-feed.json").read_text(encoding="utf-8"))


def test_a_full_payload_writes_only_the_feed_fields_and_prints_the_bars(tmp_path):
    done = run(json.dumps(PAYLOAD), tmp_path)

    assert done.returncode == 0 and done.stderr == ""
    body = feed(tmp_path)
    assert set(body) == {"received_at", "source", "session_id", "model", "rate_limits"}
    assert body["source"] == "statusline" and body["session_id"] == "sess-1"
    assert body["model"] == {"id": "claude-fable", "display_name": "Fable"}
    assert body["rate_limits"] == PAYLOAD["rate_limits"]  # as received
    assert body["received_at"].endswith("Z") or "+00:00" in body["received_at"]
    assert "transcript" not in (tmp_path / "usage-feed.json").read_text(encoding="utf-8")
    # Session and Week, then the model bucket at 50% or more; Sonnet and low buckets stay off the bar
    assert done.stdout.strip("\n") == "Session 18% · Week 9% · Fable 63%"


def test_colour_is_amber_from_70_and_red_from_90_unless_no_color_is_set(tmp_path):
    hot = {**PAYLOAD, "rate_limits": {"five_hour": {"used_percentage": 75}, "seven_day": {"used_percentage": 92}}}
    coloured = run(json.dumps(hot), tmp_path, no_color=False).stdout
    assert "\x1b[33m75%" in coloured and "\x1b[31m92%" in coloured

    plain = run(json.dumps(hot), tmp_path).stdout
    assert "\x1b[" not in plain and plain.strip() == "Session 75% · Week 92%"


def test_a_null_rate_limits_writes_nothing_and_prints_the_model_name(tmp_path):
    (tmp_path / "usage-feed.json").write_text('{"keep": true}', encoding="utf-8")
    done = run(json.dumps({**PAYLOAD, "rate_limits": None}), tmp_path)

    assert done.returncode == 0
    assert done.stdout.strip() == "Fable"
    assert json.loads((tmp_path / "usage-feed.json").read_text(encoding="utf-8")) == {"keep": True}


def test_a_payload_with_no_rate_limits_key_prints_the_model_name_and_writes_nothing(tmp_path):
    done = run(json.dumps({"model": {"display_name": "Opus"}}), tmp_path)

    assert done.returncode == 0 and done.stdout.strip() == "Opus"
    assert not (tmp_path / "usage-feed.json").exists()


def test_garbage_and_empty_stdin_exit_zero_and_write_nothing(tmp_path):
    for stdin in ["not json at all", "", "[1, 2]", '"text"', "{"]:
        done = run(stdin, tmp_path)
        assert done.returncode == 0, stdin
        assert not (tmp_path / "usage-feed.json").exists(), stdin


def test_missing_and_odd_fields_do_not_crash_and_skip_what_is_unreadable(tmp_path):
    odd = {"rate_limits": {
        "five_hour": {"resets_at": "2026-11-17T14:30:00Z"},  # no percentage
        "seven_day": "not a window",
        "model_scoped": [{"display_name": "Fable", "utilization": None}, "junk", {"utilization": 80}],
    }}
    done = run(json.dumps(odd), tmp_path)

    assert done.returncode == 0
    assert feed(tmp_path)["rate_limits"] == odd["rate_limits"]
    assert done.stdout.strip("\n") == ""  # nothing readable to show, and no model name in this payload


def test_an_empty_rate_limits_object_is_written_and_shows_the_model(tmp_path):
    done = run(json.dumps({"model": {"display_name": "Fable"}, "rate_limits": {}}), tmp_path)

    assert done.returncode == 0 and done.stdout.strip() == "Fable"
    assert feed(tmp_path)["rate_limits"] == {}


def test_a_second_write_replaces_the_file_atomically_and_leaves_no_temp_files(tmp_path):
    run(json.dumps(PAYLOAD), tmp_path)
    later = {**PAYLOAD, "session_id": "sess-2"}
    run(json.dumps(later), tmp_path)

    assert feed(tmp_path)["session_id"] == "sess-2"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["usage-feed.json"]


def test_the_data_folder_is_created_when_missing(tmp_path):
    data = tmp_path / "new" / "caezen"
    done = run(json.dumps(PAYLOAD), data)

    assert done.returncode == 0
    assert feed(data)["source"] == "statusline"


def test_the_script_is_stdlib_only_and_light():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    assert names <= {"json", "os", "sys", "tempfile", "datetime", "pathlib"}, names


def test_a_run_is_quick(tmp_path):
    started = time.monotonic()
    run(json.dumps(PAYLOAD), tmp_path)
    assert time.monotonic() - started < 3.0  # interpreter start-up dominates; this only catches a heavy import


def test_model_scoped_fraction_is_shown_as_a_percentage(tmp_path):
    # Claude Code passes model_scoped utilization as a 0-1 fraction.
    import json as _json, os as _os, subprocess as _sp, sys as _sys
    payload = {"rate_limits": {"five_hour": {"used_percentage": 18}, "seven_day": {"used_percentage": 9},
                               "model_scoped": [{"display_name": "Fable", "utilization": 0.63}]}}
    script = _os.path.join(_os.path.dirname(__file__), "scripts", "statusline_feed.py")
    env = dict(_os.environ, CAEZEN_HOME_DATA=str(tmp_path), NO_COLOR="1")
    out = _sp.run([_sys.executable, script], input=_json.dumps(payload), capture_output=True, text=True, env=env, encoding="utf-8")
    assert out.returncode == 0
    assert "Fable 63%" in out.stdout


def test_model_scoped_is_always_a_fraction_and_low_windows_stay_low(tmp_path):
    import json as _json, os as _os, subprocess as _sp, sys as _sys
    script = _os.path.join(_os.path.dirname(__file__), "scripts", "statusline_feed.py")
    env = dict(_os.environ, CAEZEN_HOME_DATA=str(tmp_path), NO_COLOR="1")

    def line(limits):
        out = _sp.run([_sys.executable, script], input=_json.dumps({"rate_limits": limits}),
                      capture_output=True, text=True, env=env, encoding="utf-8")
        return out.stdout
    # 1.0 is a full bucket (100%); a value above 1 is not a fraction and is not inflated.
    assert "Fable 100%" in line({"model_scoped": [{"display_name": "Fable", "utilization": 1}]})
    assert "Fable 60%" in line({"model_scoped": [{"display_name": "Fable", "utilization": 60}]})
    # a 0.5% session is a percentage already: it is never scaled up to 50%
    assert "Session 0%" in line({"five_hour": {"used_percentage": 0.5}})
