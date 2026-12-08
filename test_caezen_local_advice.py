"""Advice after a slow test run: each rule, and the choice of a model to try instead. Invented numbers."""
import caezen_local_advice as adv
from caezen_local_fit import GB

HW_GPU8 = {"ram_total": 16 * GB, "gpus": [{"name": "Card", "vram": 8 * GB, "integrated": False, "unified": False, "vram_known": True}]}
HW_GPU4 = {"ram_total": 16 * GB, "gpus": [{"name": "Card", "vram": 4 * GB, "integrated": False, "unified": False, "vram_known": True}]}
HW_NONE = {"ram_total": 16 * GB, "gpus": [{"name": "Built-in", "vram": 1 * GB, "integrated": True, "unified": False, "vram_known": True}]}
INSTALLED = {"big:latest": int(9 * GB), "mid:latest": int(2.6 * GB), "tiny:latest": int(1.4 * GB), "nomic-embed-text:latest": int(0.3 * GB)}
OFFER = {"qwen3:4b": int(2.6 * GB), "llama3.2:3b": int(2.0 * GB), "qwen3:8b": int(5.2 * GB)}
FULL, PARTLY, CPU = "Ran fully on the graphics card", "Ran partly on the graphics card (40%)", "Ran on the processor"


def run(writing=5.0, reading=200.0, load=1.0, placement=CPU, hw=HW_GPU8, model="big:latest", installed=INSTALLED, offer=OFFER):
    trial = {"writing_tokens_per_second": writing, "reading_tokens_per_second": reading, "load_seconds": load, "placement": placement}
    return adv.advice(trial, hw, model, installed, offer)


def test_verdict_bands():
    assert adv.verdict(None) == "" and adv.verdict(1.9).startswith("Too slow") and adv.verdict(2).startswith("Slow")
    assert adv.verdict(7.9).startswith("Slow") and adv.verdict(8) == "Usable." and adv.verdict(19.9) == "Usable." and adv.verdict(20) == "Good."


def test_good_speed_gives_no_advice():
    assert run(writing=30, reading=500, placement=FULL) == [] and run(writing=8, reading=None) == []


def test_slow_reading_alone_gives_advice():
    assert run(writing=30, reading=49, placement=FULL)


def test_partly_on_the_card_suggests_the_largest_installed_model_that_fits():
    (item,) = run(placement=PARTLY)
    assert item["text"].startswith("This model is bigger than your graphics card's memory")
    assert item["action"] == {"kind": "use", "model": "mid:latest"}  # 2.6 GB fits an 8 GB card; the embedding model is skipped


def test_nothing_installed_fits_so_a_download_is_offered():
    (item,) = run(placement=PARTLY, installed={"big:latest": 9 * GB}, hw=HW_GPU4)
    assert item["action"] == {"kind": "download", "model": "qwen3:4b"} and "download of about 2.6 GB" in item["text"]


def test_on_the_processor_with_a_big_enough_card_says_the_card_is_unused():
    (item,) = run(placement=CPU, model="mid:latest")
    assert item["text"].startswith("Ollama isn't using your graphics card") and "action" not in item


def test_on_the_processor_with_no_card_blames_the_processor_and_offers_the_smallest_workable_model():
    (item,) = run(placement=CPU, hw=HW_NONE)
    assert "processor is the limit" in item["text"] and item["action"]["model"] == "tiny:latest"  # nothing is fast; smallest slow


def test_fully_on_the_card_but_slow_mentions_an_older_card():
    (item,) = run(placement=FULL, model="mid:latest")
    assert "older or unsupported card" in item["text"]


def test_unknown_placement_still_suggests_something_smaller():
    (item,) = run(placement="Couldn't tell where it ran")
    assert item["text"].startswith("A smaller model will be quicker")


def test_a_long_load_gets_its_own_item_even_when_the_speed_is_fine():
    (item,) = run(writing=30, reading=500, load=45.0, placement=FULL)
    assert "Loading took 45 s" in item["text"] and "keep_alive" in item["text"] and "action" not in item
    assert run(writing=30, reading=500, load=30.0, placement=FULL) == []


def test_picker_prefers_installed_fast_then_download_fast_then_smallest_slow_and_never_unrated():
    pick = adv.pick_model
    assert pick(HW_GPU8, "big:latest", 9 * GB, INSTALLED, OFFER)["model"] == "mid:latest"
    assert pick(HW_GPU8, "big:latest", 9 * GB, {"big:latest": 9 * GB}, OFFER)["model"] == "qwen3:8b"  # largest download that is fast on 8 GB
    assert pick(HW_NONE, "big:latest", 9 * GB, INSTALLED, OFFER)["model"] == "tiny:latest"
    assert pick({"ram_total": 6 * GB, "gpus": []}, "x", None, {}, {"qwen3:8b": 5 * GB}) is None  # too big: not a fix
    assert pick(HW_GPU8, "big:latest", 9 * GB, {"big:latest": 9 * GB, "odd:latest": 0}, {}) is None  # unknown size
    assert pick(HW_GPU8, "mid:latest", 2.6 * GB, {"mid:latest": 2.6 * GB, "same:latest": 2.6 * GB}, {}) is None  # not smaller
