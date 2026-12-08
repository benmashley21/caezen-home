"""API list prices per model, used to weight tokens into a share of a subscription's allowance.

USD per 1M tokens, Anthropic first-party list prices, cached 2026-11-03. Anthropic does not publish how a
subscription weights models, so these are an estimate: each model's tokens are weighted by what the API charges.
A model id that matches no row falls back by family word and is flagged estimated.
"""
import re

PRICES = {
    "fable-5-2": {"in": 8, "out": 40, "cw": 10, "cr": 0.20},
    "fable-5": {"in": 10, "out": 50, "cw": 12.5, "cr": 1.00},
    "opus-5-5": {"in": 4, "out": 20, "cw": 5, "cr": 0.20},
    "opus-5": {"in": 5, "out": 25, "cw": 6.25, "cr": 0.50},
    "sonnet-5-5": {"in": 2, "out": 10, "cw": 2.5, "cr": 0.10},
    "sonnet-5": {"in": 2, "out": 10, "cw": 2.5, "cr": 0.20},
    "sonnet-4": {"in": 3, "out": 15, "cw": 3.75, "cr": 0.30},
    "haiku-5-5": {"in": 0.10, "out": 0.50, "cw": 0.125, "cr": 0.01},
    "haiku": {"in": 1, "out": 5, "cw": 1.25, "cr": 0.10},
}
# id prefix -> row. The longest prefix that matches a whole id wins.
PREFIX_ROWS = {
    "claude-fable-5-2": "fable-5-2", "claude-mythos-5-2": "fable-5-2",
    "claude-fable-5": "fable-5", "claude-mythos-5": "fable-5",
    "claude-opus-5-5": "opus-5-5",
    "claude-opus-5": "opus-5", "claude-opus-4": "opus-5",
    "claude-sonnet-5-5": "sonnet-5-5",
    "claude-sonnet-5": "sonnet-5",
    "claude-sonnet-4": "sonnet-4",
    "claude-haiku-5-5": "haiku-5-5",
    "claude-haiku": "haiku",
}
# family word -> row used when no prefix matches
FAMILY_ROWS = {"fable": "fable-5-2", "mythos": "fable-5-2", "opus": "opus-5-5",
               "sonnet": "sonnet-5-5", "haiku": "haiku-5-5"}
_FAMILY = re.compile(r"\b(fable|mythos|opus|sonnet|haiku)\b")
_BY_LENGTH = sorted(PREFIX_ROWS, key=len, reverse=True)


def _matches(model: str, prefix: str) -> bool:
    """True when prefix is the whole id, or is followed by a dash or a bracket suffix (a date, [1m])."""
    return model == prefix or model.startswith((prefix + "-", prefix + "["))


def price_for(model: str) -> tuple:
    """(prices dict, estimated). estimated is True when the id matched no row and a family fallback was used."""
    for prefix in _BY_LENGTH:
        if _matches(model, prefix):
            return PRICES[PREFIX_ROWS[prefix]], False
    family = _FAMILY.search(model.lower())
    row = FAMILY_ROWS[family.group(1)] if family else "sonnet-5-5"  # no family word at all: priced as Sonnet
    return PRICES[row], True


def weighted_value(model: str, inp: int, out: int, cache_write: int, cache_read: int) -> float:
    """Tokens weighted by API price: sum of tokens x USD per 1M tokens, divided by a million. USD-equivalent."""
    prices, _ = price_for(model)
    return (inp * prices["in"] + out * prices["out"] + cache_write * prices["cw"] + cache_read * prices["cr"]) / 1_000_000


def cheapest_row() -> tuple:
    """(row name, prices) of the row with the lowest list price per token (input plus output). The local AI savings
    estimate uses it, so it never over-claims: the work is priced at the least a Claude model could have charged."""
    usable = {n: p for n, p in PRICES.items() if p["in"] > 0 and p["out"] > 0}
    name = min(usable, key=lambda n: PRICES[n]["in"] + PRICES[n]["out"])
    return name, usable[name]
