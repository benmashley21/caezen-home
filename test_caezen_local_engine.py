import pytest

from caezen_local_engine import EngineError, make_client
from local_ai_fakes import FakeEngine


@pytest.fixture(params=["ollama", "openai"])
def engine(request):
    with FakeEngine(request.param, replies=["hello there"]) as fake:
        yield fake


def test_models_chat_and_token_counts(engine):
    c = engine.client()
    assert c.models() == ["embed:latest", "small:latest"]
    reply = c.chat("small:latest", "sys", "usr")
    assert (reply.text, reply.input_tokens, reply.output_tokens) == ("hello there", 11, 7)


def test_embeddings(engine):
    got = engine.client().embed("embed:latest", ["alpha alpha", "beta"])
    assert len(got.vectors) == 2 and got.vectors[0][0] > got.vectors[0][1] and got.input_tokens == 5


def test_ollama_version_and_json_mode():
    with FakeEngine("ollama") as fake:
        c = fake.client()
        assert c.version() == "0.0.test"
        c.chat("small", "s", "u", json_mode=True)
        body = fake.requests[-1]["body"]
        assert body["format"] == "json" and body["stream"] is False and body["options"]["num_ctx"] == 8192


def test_ollama_chat_turns_thinking_off_and_openai_chat_sends_no_think_field():
    with FakeEngine("ollama") as fake:
        fake.client().chat("small", "s", "u", max_tokens=50)
        assert fake.requests[-1]["body"]["think"] is False
    with FakeEngine("openai") as fake:
        fake.client().chat("small", "s", "u")
        assert "think" not in fake.requests[-1]["body"]


def test_openai_version_is_a_reachability_check():
    with FakeEngine("openai") as fake:
        assert fake.client().version() == ""


def test_token_is_sent_as_bearer_and_wrong_token_is_explained():
    with FakeEngine("ollama", token="s3cret") as fake:
        assert fake.client("s3cret").models()
        assert fake.requests[-1]["auth"] == "Bearer s3cret"
        with pytest.raises(EngineError, match="access token"):
            fake.client("wrong").models()
        with pytest.raises(EngineError, match="access token"):
            fake.client().models()


def test_http_error_message_includes_the_server_detail(engine):
    engine.fail_with = (500, {"error": "model crashed"})
    with pytest.raises(EngineError, match="500.*model crashed"):
        engine.client().chat("small", "s", "u")


def test_unreachable_server_has_a_plain_message():
    with FakeEngine() as fake:
        url = fake.url
    with pytest.raises(EngineError, match="cannot reach"):
        make_client("ollama", url).models()


def test_pull_reports_progress_then_finishes():
    with FakeEngine("ollama") as fake:
        seen = []
        fake.client().pull("small", lambda *a: seen.append(a))
        assert seen == [("pulling", 50, 100), ("pulling", 100, 100), ("success", 0, 0)]
        assert fake.requests[-1]["body"] == {"model": "small", "stream": True}


def test_pull_failure_line_raises():
    with FakeEngine("ollama") as fake:
        fake.pull_lines = [{"status": "pulling", "total": 10, "completed": 1}, {"error": "pull model manifest: file does not exist"}]
        with pytest.raises(EngineError, match="does not exist"):
            fake.client().pull("nope")


def test_pull_that_stops_early_raises():
    with FakeEngine("ollama") as fake:
        fake.pull_lines = [{"status": "pulling", "total": 10, "completed": 1}]
        with pytest.raises(EngineError, match="ended before"):
            fake.client().pull("half")


def test_pull_http_failure_and_openai_cannot_pull():
    with FakeEngine("ollama") as fake:
        fake.fail_with = (500, {"error": "disk full"})
        with pytest.raises(EngineError, match="disk full"):
            fake.client().pull("x")
    with FakeEngine("openai") as fake, pytest.raises(EngineError, match="cannot download"):
        fake.client().pull("x")


def test_ollama_sizes_and_ps():
    with FakeEngine("ollama") as fake:
        fake.sizes = {"small:latest": 2_000_000_000}
        fake.ps_models = [{"name": "small:latest", "size": 3000, "size_vram": 1500}, {"name": "x", "size": "junk"}, "nope"]
        c = fake.client()
        assert c.sizes() == {"embed:latest": 0, "small:latest": 2_000_000_000}  # no usable size is 0, not a guess
        assert c.models() == ["embed:latest", "small:latest"]
        assert c.ps() == [{"name": "small:latest", "size": 3000, "size_vram": 1500}, {"name": "x", "size": 0, "size_vram": None}]  # no figure is not "none on the card"
        assert fake.requests[-1]["method"] == "GET" and fake.requests[-1]["path"] == "/api/ps"


def test_ollama_ps_failure_is_an_engine_error():
    with FakeEngine("ollama") as fake:
        fake.fail_with = (500, {"error": "boom"})
        with pytest.raises(EngineError):
            fake.client().ps()


def test_ollama_chat_carries_its_own_timings():
    with FakeEngine("ollama") as fake:
        fake.timings = {"total_duration": 9_000_000_000, "load_duration": 4_000_000_000, "prompt_eval_duration": 500_000_000, "eval_duration": 3_000_000_000}
        c = fake.client().chat("small", "s", "u", max_tokens=120)
        assert (c.total_ns, c.load_ns, c.prompt_eval_ns, c.eval_ns) == (9_000_000_000, 4_000_000_000, 500_000_000, 3_000_000_000)
        assert fake.requests[-1]["body"]["options"]["num_predict"] == 120


def test_missing_or_garbage_timings_are_none():
    with FakeEngine("ollama") as fake:
        c = fake.client().chat("small", "s", "u")
        assert (c.total_ns, c.load_ns, c.prompt_eval_ns, c.eval_ns) == (None, None, None, None)
        assert "num_predict" not in fake.requests[-1]["body"]["options"]
        fake.timings = {"total_duration": True, "load_duration": "5", "prompt_eval_duration": -3, "eval_duration": 1.5, "eval_count": "x"}
        c = fake.client().chat("small", "s", "u")
        assert (c.total_ns, c.load_ns, c.prompt_eval_ns, c.eval_ns, c.output_tokens) == (None, None, None, None, 0)


def test_openai_chat_passes_the_reply_cap_and_has_no_timings():
    with FakeEngine("openai") as fake:
        c = fake.client().chat("small", "s", "u", max_tokens=4)
        assert fake.requests[-1]["body"]["max_tokens"] == 4 and c.eval_ns is None and c.load_ns is None


def test_ollama_empty_answer_after_generating_tokens_is_an_error_not_an_empty_reply():
    with FakeEngine("ollama", replies=[""]) as fake:  # the fake reports eval_count 7: tokens were spent but nothing was said
        with pytest.raises(EngineError, match="whole answer length on thinking"):
            fake.client().chat("small", "s", "u")
        fake.timings = {"message": {"content": "", "thinking": "hmm"}, "done_reason": "length"}
        with pytest.raises(EngineError, match="no answer"):
            fake.client().chat("small", "s", "u", max_tokens=50)


def test_ollama_empty_answer_with_no_tokens_generated_is_left_as_it_was():
    with FakeEngine("ollama", replies=[""]) as fake:
        fake.timings = {"eval_count": 0}
        assert fake.client().chat("small", "s", "u").text == ""


def test_openai_empty_answer_is_not_changed_by_the_guard():
    with FakeEngine("openai", replies=[""]) as fake:
        assert fake.client().chat("small", "s", "u").text == ""
