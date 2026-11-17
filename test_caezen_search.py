"""Search inside chats: the transcript scan, the snippets, the cap, cancellation and the worker.

Transcripts are written to a temp folder shaped like ~/.claude/projects (<folder>/<chat id>.jsonl).
"""
import json

from caezen_search import MAX_HITS, SNIPPET, ChatSearch, search_chats, terms_of


def _write(root, chat_id, *messages, folder="proj"):
    path = root / folder / f"{chat_id}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(m) + "\n" for m in messages), encoding="utf-8")
    return path


def _user(text):
    return {"type": "user", "message": {"role": "user", "content": text}}


def _assistant(*blocks):
    return {"type": "assistant", "message": {"role": "assistant", "content": list(blocks)}}


def _row(chat_id, title="A chat", project="grp", archived=False, mtime=1000):
    return {"id": chat_id, "title": title, "project": project, "archived": archived, "mtime": mtime, "cwd": "C:\\x"}


def _text(snippet):
    return "".join(seg["text"] for seg in snippet)


def _hits_text(result):
    return [hit["id"] for hit in result["hits"]]


# ----- terms -----


def test_terms_are_lowercased_split_on_spaces_and_deduplicated():
    assert terms_of("  Alpha  beta ALPHA ") == ["alpha", "beta"]
    assert terms_of("   ") == []


# ----- what is searched -----


def test_a_user_message_and_an_assistant_text_block_are_both_searched(short_tmp):
    _write(short_tmp, "c1", _user("please fix the Gantt export"),
           _assistant({"type": "text", "text": "The Gantt export is fixed."}))
    _write(short_tmp, "c2", _user("unrelated"), _assistant({"type": "text", "text": "nothing here"}))
    result = search_chats([_row("c1"), _row("c2")], short_tmp, "gantt")
    assert _hits_text(result) == ["c1"]


def test_tool_output_thinking_and_tool_inputs_are_not_searched(short_tmp):
    _write(
        short_tmp, "c1",
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t", "content": "secret-token-123"}]}},
        _assistant({"type": "thinking", "thinking": "secret-token-123"},
                   {"type": "tool_use", "name": "Bash", "input": {"command": "secret-token-123"}}),
    )
    assert search_chats([_row("c1")], short_tmp, "secret-token-123")["hits"] == []


def test_matching_is_case_insensitive_and_substring(short_tmp):
    _write(short_tmp, "c1", _user("Refactored the MOVEMENT tracker"))
    assert _hits_text(search_chats([_row("c1")], short_tmp, "move")) == ["c1"]
    assert _hits_text(search_chats([_row("c1")], short_tmp, "TRACKER")) == ["c1"]


def test_several_words_must_all_appear_in_one_message(short_tmp):
    _write(short_tmp, "both", _user("alpha and beta together"))
    _write(short_tmp, "split", _user("only alpha"), _user("only beta"))
    result = search_chats([_row("both"), _row("split")], short_tmp, "alpha beta")
    assert _hits_text(result) == ["both"]


def test_a_chat_with_no_transcript_on_disk_is_skipped_without_error(short_tmp):
    result = search_chats([_row("missing")], short_tmp, "anything")
    assert result["hits"] == [] and result["scanned"] == 1


def test_a_malformed_line_is_skipped_and_the_rest_still_searched(short_tmp):
    path = _write(short_tmp, "c1", _user("the needle"))
    path.write_text("{not json\n" + path.read_text(encoding="utf-8"), encoding="utf-8")
    assert _hits_text(search_chats([_row("c1")], short_tmp, "needle")) == ["c1"]


# ----- snippets -----


def test_the_snippet_is_about_one_line_around_the_match_and_highlights_it(short_tmp):
    long_before = "x " * 200
    long_after = " y" * 200
    _write(short_tmp, "c1", _user(long_before + "the needle sits here" + long_after))
    hit = search_chats([_row("c1")], short_tmp, "needle")["hits"][0]
    text = _text(hit["snippet"])
    assert "needle" in text
    assert len(text) <= SNIPPET + 10  # the window plus the ellipses at either end
    highlighted = [seg["text"] for seg in hit["snippet"] if seg["hit"]]
    assert highlighted == ["needle"]


def test_snippet_text_is_raw_so_the_page_can_escape_it(short_tmp):
    _write(short_tmp, "c1", _user("look at <script>alert(1)</script> needle"))
    hit = search_chats([_row("c1")], short_tmp, "needle")["hits"][0]
    assert "<script>" in _text(hit["snippet"])  # nothing is escaped or marked up here


def test_every_word_of_a_multi_word_query_is_highlighted_in_the_snippet(short_tmp):
    _write(short_tmp, "c1", _user("the alpha and the beta are here"))
    hit = search_chats([_row("c1")], short_tmp, "alpha beta")["hits"][0]
    highlighted = sorted(seg["text"].lower() for seg in hit["snippet"] if seg["hit"])
    assert highlighted == ["alpha", "beta"]


def test_the_hit_carries_the_chat_title_project_and_date(short_tmp):
    _write(short_tmp, "c1", _user("needle"))
    hit = search_chats([_row("c1", title="Gantt fix", project="work1", mtime=12345)], short_tmp, "needle")["hits"][0]
    assert (hit["title"], hit["project"], hit["mtime"]) == ("Gantt fix", "work1", 12345)


# ----- the cap, progress and cancellation -----


def test_no_more_than_fifty_hits_are_returned_and_the_result_says_so(short_tmp):
    rows = []
    for n in range(MAX_HITS + 10):
        _write(short_tmp, f"c{n}", _user("needle here"))
        rows.append(_row(f"c{n}"))
    result = search_chats(rows, short_tmp, "needle")
    assert MAX_HITS == 50 and len(result["hits"]) == 50
    assert result["truncated"] is True


def test_progress_reports_each_chat_scanned(short_tmp):
    _write(short_tmp, "c1", _user("a"))
    seen = []
    search_chats([_row("c1"), _row("c2")], short_tmp, "a", on_scan=seen.append)
    assert seen == [1, 2]


def test_cancelling_stops_the_scan_at_the_next_chat(short_tmp):
    for n in range(5):
        _write(short_tmp, f"c{n}", _user("needle"))
    rows = [_row(f"c{n}") for n in range(5)]
    cancelled = {"flag": False}

    def stop_after_two(n):
        if n == 2:
            cancelled["flag"] = True

    result = search_chats(rows, short_tmp, "needle", cancelled=lambda: cancelled["flag"], on_scan=stop_after_two)
    assert result["cancelled"] is True
    assert result["scanned"] == 2


# ----- the worker -----


def test_a_worker_finishes_and_its_snapshot_holds_the_hits(short_tmp):
    _write(short_tmp, "c1", _user("needle"))
    job = ChatSearch(1, "needle", [_row("c1")], short_tmp)
    job.start()
    job._thread.join(5)
    snap = job.snapshot()
    assert snap["done"] is True and snap["cancelled"] is False
    assert [h["id"] for h in snap["hits"]] == ["c1"]
    assert snap["total"] == 1 and snap["scanned"] == 1


def test_a_worker_cancelled_before_it_starts_reports_cancelled(short_tmp):
    _write(short_tmp, "c1", _user("needle"))
    job = ChatSearch(2, "needle", [_row("c1")], short_tmp)
    job.cancel()
    job.start()
    job._thread.join(5)
    snap = job.snapshot()
    assert snap["done"] is True and snap["cancelled"] is True
    assert snap["hits"] == []


def test_a_worker_that_hits_an_error_still_finishes_with_no_hits(short_tmp, monkeypatch):
    import caezen_search

    def boom(*args, **kwargs):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(caezen_search, "search_chats", boom)
    job = ChatSearch(3, "needle", [_row("c1")], short_tmp)
    job.start()
    job._thread.join(5)
    assert job.snapshot()["done"] is True and job.snapshot()["hits"] == []
