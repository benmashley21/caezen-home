"""Verdicts per job, and advice after a slow test: each rule, and the choice of a model to try instead. Invented numbers."""
import caezen_local_advice as adv
from caezen_local_fit import GB

HW_GPU8 = {"ram_total": 16 * GB, "gpus": [{"name": "Card", "vram": 8 * GB, "integrated": False, "unified": False, "vram_known": True}]}
HW_GPU4 = {"ram_total": 16 * GB, "gpus": [{"name": "Card", "vram": 4 * GB, "integrated": False, "unified": False, "vram_known": True}]}
HW_NONE = {"ram_total": 16 * GB, "gpus": [{"name": "Built-in", "vram": 1 * GB, "integrated": True, "unified": False, "vram_known": True}]}
INSTALLED = {"big:latest": int(9 * GB), "mid:latest": int(2.6 * GB), "tiny:latest": int(1.4 * GB), "nomic-embed-text:latest": int(0.3 * GB)}
OFFER = {"llama3.2:3b": int(2.0 * GB), "qwen3:8b": int(5.2 * GB)}
FULL, PARTLY, CPU = "Ran fully on the graphics card", "Ran partly on the graphics card (40%)", "Ran on the processor"


def verdict(task, writing=None, reading=None, approximate=False):
    return adv.job_verdict(task, {"writing_tokens_per_second": writing, "reading_tokens_per_second": reading, "approximate": approximate})


def test_summarise_needs_reading_most_and_writing_at_least_8():
    assert verdict("summarise", 20, 100)["word"] == "Good"
    assert verdict("summarise", 20, 99)["word"] == "Fast enough" and verdict("summarise", 20, 50)["word"] == "Fast enough"
    assert verdict("summarise", 20, 49)["word"] == "Slow" and verdict("summarise", 20, 19)["word"] == "Too slow"
    slow_writing = verdict("summarise", 7.9, 500)
    assert slow_writing["word"] == "Slow" and "Writing is 7.9 tokens/s" in slow_writing["reason"]


def test_extract_classify_draft_and_search_have_their_own_needs():
    assert verdict("extract", 5, 50)["word"] == "Fast enough" and verdict("extract", 4.9, 500)["word"] == "Slow"
    assert verdict("classify", 2, 100)["word"] == "Good" and verdict("classify", 0.4, 100)["word"] == "Too slow"
    assert verdict("classify", 2, 49)["word"] == "Slow"
    assert verdict("draft", 8, None)["word"] == "Fast enough" and verdict("draft", 7, None)["word"] == "Slow" and verdict("draft", 20, 1)["word"] == "Good"
    assert verdict("search", None, 100)["word"] == "Fast enough" and verdict("search", None, 99)["word"] == "Slow" and verdict("search", None, 29)["word"] == "Too slow"


def test_a_figure_that_was_not_measured_is_left_out_and_nothing_measured_says_so():
    assert verdict("summarise", 20, None)["word"] == "Good"  # an OpenAI-compatible engine measures only writing
    none = verdict("summarise")
    assert none["level"] == "unknown" and none["word"] == "Not measured" and verdict("nonsense", 20, 20)["level"] == "unknown"


def test_an_approximate_figure_is_never_stated_as_fact():
    assert verdict("draft", 1.0, None, approximate=True)["word"] == "Looks too slow (approximate figure)"
    assert verdict("draft", 5.0, None, approximate=True)["word"] == "Looks slow (approximate figure)"
    assert verdict("draft", 30.0, None, approximate=True)["word"] == "Good"


def run(writing=5.0, reading=200.0, load=1.0, placement=CPU, hw=HW_GPU8, model="big:latest", installed=INSTALLED, offer=OFFER, **kw):
    trial = {"writing_tokens_per_second": writing, "reading_tokens_per_second": reading, "load_seconds": load, "placement": placement}
    return adv.advice(trial, hw, model, installed, offer, **kw)


def test_good_speed_gives_no_advice():
    assert run(slow=False, placement=FULL) == []


def test_partly_on_the_card_suggests_the_largest_installed_model_that_fits():
    (item,) = run(placement=PARTLY)
    assert item["text"].startswith("This model is bigger than your graphics card's memory")
    assert item["action"] == {"kind": "use", "model": "mid:latest"}  # 2.6 GB fits an 8 GB card; the embedding model is skipped


def test_nothing_installed_fits_so_a_download_is_offered():
    (item,) = run(placement=PARTLY, installed={"big:latest": 9 * GB}, hw=HW_GPU4)
    assert item["action"] == {"kind": "download", "model": "llama3.2:3b"} and "download of about 2.0 GB" in item["text"]


def test_on_the_processor_with_a_big_enough_card_says_the_card_is_unused():
    (item,) = run(placement=CPU, model="mid:latest")
    assert item["text"].startswith("Ollama isn't using your graphics card") and "action" not in item


def test_on_the_processor_with_no_card_blames_the_processor_and_offers_the_smallest_workable_model():
    (item,) = run(placement=CPU, hw=HW_NONE)
    assert "processor is the limit" in item["text"] and item["text"].startswith("This computer") and item["action"]["model"] == "tiny:latest"
    (other,) = run(placement=CPU, hw=HW_NONE, remote=True)
    assert other["text"].startswith("That computer")


def test_no_hardware_reading_makes_no_claim_about_the_graphics_card():
    (item,) = run(placement=CPU, hw=None)
    assert "no graphics card" not in item["text"] and "isn't using your graphics card" not in item["text"]


def test_fully_on_the_card_but_slow_mentions_an_older_card():
    (item,) = run(placement=FULL, model="mid:latest")
    assert "older or unsupported card" in item["text"]


def test_unknown_placement_still_suggests_something_smaller():
    (item,) = run(placement="Couldn't tell where it ran")
    assert item["text"].startswith("A smaller model will be quicker")


def test_a_long_load_gets_its_own_item_only_beyond_30_seconds():
    (item,) = run(load=45.0, slow=False, placement=FULL)
    assert "Loading took 45 s" in item["text"] and "keep_alive" in item["text"] and "action" not in item
    assert run(load=30.0, slow=False, placement=FULL) == []


def test_an_unknown_size_for_the_tested_model_offers_nothing():  # an OpenAI-compatible engine lists no sizes
    assert adv.pick_model(HW_GPU8, "qwen3:14b", {}, OFFER) is None
    (item,) = run(placement=PARTLY, installed={}, model="qwen3:14b")
    assert "action" not in item


def test_downloads_are_not_offered_when_the_engine_is_not_ollama():
    (item,) = run(placement=PARTLY, installed={"big:latest": 9 * GB}, hw=HW_GPU4, engine="openai")
    assert "action" not in item


def test_latest_tag_is_ignored_in_both_directions():
    inst = {"qwen3:latest": 5 * GB, "tiny:latest": 1 * GB}
    assert adv.pick_model(HW_GPU8, "qwen3", inst, {})["model"] == "tiny:latest"  # saved "qwen3", installed "qwen3:latest": size found
    assert adv.pick_model(HW_GPU8, "tiny", {"tiny:latest": 1 * GB, "other:latest": 2 * GB}, {}) is None  # nothing smaller than itself
    assert adv.pick_model(HW_GPU8, "big:latest", {"big:latest": 9 * GB, "qwen3:4b": 2.6 * GB}, {"qwen3": 2.6 * GB, "qwen3:4b": 2.6 * GB})["installed"] is True
    assert adv.pick_model(HW_GPU8, "qwen3:4b", {"qwen3:latest": 2.6 * GB, "x:1": 3 * GB}, {})  is None  # the same model under another tag is not a fix


def test_picker_prefers_installed_fast_then_download_fast_then_smallest_slow_and_never_unrated():
    pick = adv.pick_model
    assert pick(HW_GPU8, "big:latest", INSTALLED, OFFER)["model"] == "mid:latest"
    assert pick(HW_GPU8, "big:latest", {"big:latest": 9 * GB}, OFFER)["model"] == "llama3.2:3b"  # the quick default, even though qwen3:8b also fits 8 GB
    assert pick(HW_GPU8, "big:latest", {"big:latest": 9 * GB}, {"qwen3:8b": 5.2 * GB, "other:3b": 2.5 * GB})["model"] == "qwen3:8b"  # otherwise the largest fast one
    assert pick(HW_NONE, "big:latest", INSTALLED, OFFER)["model"] == "tiny:latest"
    assert pick({"ram_total": 6 * GB, "gpus": []}, "x", {"x": 9 * GB}, {"qwen3:8b": 5 * GB}) is None  # too big: not a fix
    assert pick(HW_GPU8, "big:latest", {"big:latest": 9 * GB, "odd:latest": 0}, {}) is None  # unknown size
    assert pick(HW_GPU8, "mid:latest", {"mid:latest": 2.6 * GB, "same:latest": 2.6 * GB}, {}) is None  # not smaller


def test_the_quick_model_is_preferred_for_every_job_but_classify():
    only_big = {"big:latest": 9 * GB}
    assert adv.pick_model(HW_GPU8, "big:latest", only_big, OFFER, "summarise")["model"] == "llama3.2:3b"
    assert adv.pick_model(HW_GPU8, "big:latest", only_big, OFFER, "draft")["model"] == "llama3.2:3b"
    assert adv.pick_model(HW_GPU8, "big:latest", only_big, OFFER, "classify")["model"] == "qwen3:8b"
    (item,) = run(placement=PARTLY, installed=only_big, task="classify")
    assert item["action"] == {"kind": "download", "model": "qwen3:8b"}
    (item,) = run(placement=PARTLY, installed=only_big, task="summarise")
    assert item["action"] == {"kind": "download", "model": "llama3.2:3b"}


def test_the_quick_model_also_matches_its_untagged_and_latest_names():
    only_big = {"big:latest": 9 * GB}
    for name in ("llama3.2", "llama3.2:latest"):
        assert adv.pick_model(HW_GPU8, "big:latest", only_big, {name: 2 * GB, "qwen3:8b": 5.2 * GB})["model"] == name


def test_an_installed_quick_model_beats_a_larger_installed_fast_one_and_no_card_picks_it_as_smallest_slow():
    inst = {"big:latest": 9 * GB, "llama3.2:3b": 2 * GB, "mid:latest": 3 * GB}
    got = adv.pick_model(HW_GPU8, "big:latest", inst, {})
    assert got["model"] == "llama3.2:3b" and got["installed"] is True
    assert adv.pick_model(HW_GPU8, "big:latest", inst, {}, "classify")["model"] == "mid:latest"
    assert adv.pick_model(HW_NONE, "big:latest", {"big:latest": 9 * GB}, OFFER)["model"] == "llama3.2:3b"
