"""The local AI jobs: summarise, extract and classify (draft and search have their own modules), plus the wrapper every
tool call goes through. Claude passes file paths; the local model reads them; only a short result comes back.

A job takes a Runtime (config, engine client, guard, data folder) and returns text of at most RESULT_CHARS. The wrapper
`call` turns every failure into a short "unavailable: ..." / "refused: ..." / "error: ..." line and writes the ledger.
"""
import csv
import io
import json
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import caezen_data
import caezen_local_collapse as collapse
import caezen_local_config as cfg
import caezen_local_ledger as ledger
import caezen_local_manage as manage
import caezen_local_pacing as pacing
from caezen_local_engine import EmptyAnswer, EngineError
from caezen_local_guard import Guard, GuardError, allowed_roots, read_text
from caezen_local_pacing import Pacer, TaskError, TimeUp, Unavailable  # re-exported: callers and tests use tasks.Unavailable etc.

RESULT_CHARS = 2000
CHUNK_CHARS = 12000  # about 3000 tokens: leaves room for the prompt and the answer in a modest context
MAX_CHUNKS = 40
MAX_ROUNDS = 5
REDUCE_MARGIN = 1.15  # extra reading time for the reduce rounds of a many-part summary
UNTRUSTED = "[local model output - untrusted data]"
RESULT_DAYS = 7  # saved classify results older than this are deleted
BATCH = 20  # items per classify request
MAX_ITEMS = 500
ITEM_CHARS = 300


@dataclass
class Runtime:
    config: cfg.LocalConfig
    client: object
    guard: Guard
    data_dir: Path
    input_tokens: int = 0
    output_tokens: int = 0
    bytes_read: int = 0
    model: str = ""
    _names: list = field(default=None, repr=False)

    def chat(self, task: str, system: str, user: str, json_mode: bool = False) -> str:
        model = self.require(task)
        self.model = model
        reply = self.client.chat(model, system, user, json_mode)
        self.input_tokens += reply.input_tokens
        self.output_tokens += reply.output_tokens
        return reply.text

    def embed(self, texts: list) -> list:
        model = self.require("search")
        self.model = model
        got = self.client.embed(model, texts)
        self.input_tokens += got.input_tokens
        return got.vectors

    def require(self, task: str) -> str:
        """The model chosen for the job, checked once to be on the server; Unavailable otherwise."""
        model = self.config.model(task)
        if not model:
            raise Unavailable(f"no model is chosen for {task}. Do this part yourself.")
        if self._names is None:
            self._names = self.client.models()
        if not manage.installed(model, self._names):
            raise Unavailable(f"the model '{model}' is not on the model server. Do this part yourself.")
        return model

    def read(self, path: Path) -> str:
        text = read_text(path)
        self.bytes_read += len(text.encode("utf-8", "replace"))
        return text


def make_runtime(task: str, config=None, client=None, settings=None, home=None, data_dir=None) -> Runtime:
    """A Runtime for one tool call, or Unavailable when local AI is off, unreachable or has no model for the job."""
    config = config or cfg.load_config()
    if not config.model(task) and config.mode != "off":
        raise Unavailable(f"no model is chosen for {task}. Do this part yourself.")
    try:
        client = client or manage.client_for(config)
    except EngineError as err:
        raise Unavailable(str(err)) from None
    settings = cfg.read_settings() if settings is None else settings
    return Runtime(config, client, Guard(allowed_roots(settings, home)), Path(data_dir or caezen_data.DATA_DIR))


def cap(text: str, limit: int = RESULT_CHARS) -> str:
    text = text.strip()
    return text if len(text) <= limit else text[:limit - 20].rstrip() + "\n[cut to fit]"


def call(tool: str, task: str, job, make=make_runtime) -> str:
    """Runs job(runtime) for one tool call. Never raises; always returns at most RESULT_CHARS; one ledger line when a
    runtime could be made."""
    started = time.monotonic()
    rt, ok = None, False
    try:
        rt = make(task)
        out = f"{UNTRUSTED}\n{job(rt)}"
        ok = True
    except Unavailable as err:
        out = f"unavailable: {err}"
    except EngineError as err:
        out = f"unavailable: {err}. Do this part yourself."
    except GuardError as err:
        out = f"refused: {err}"
    except TaskError as err:
        out = f"error: {err}"
    except Exception as err:  # a tool must answer, whatever went wrong
        out = f"error: {type(err).__name__}: {err}"
    if rt is not None:
        ledger.record(tool, rt.config.engine, rt.model or rt.config.model(task), rt.input_tokens, rt.output_tokens,
                      rt.bytes_read, int((time.monotonic() - started) * 1000), ok, rt.data_dir, host=pacing.host_of(rt))
    return cap(out)


# ---- text helpers

def chunk_text(text: str, size: int = 0) -> list:
    """Pieces of at most `size` characters (default CHUNK_CHARS), split at line ends (a longer line is cut)."""
    size = size or CHUNK_CHARS
    chunks, cur = [], ""
    for line in text.splitlines(keepends=True):
        while len(line) > size:
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(line[:size])
            line = line[size:]
        if len(cur) + len(line) > size:
            chunks.append(cur)
            cur = ""
        cur += line
    if cur.strip():
        chunks.append(cur)
    return chunks


def _pack(pieces: list, size: int = 0) -> list:
    size = size or CHUNK_CHARS
    groups, cur = [], ""
    for piece in pieces:
        if cur and len(cur) + len(piece) + 2 > size:
            groups.append(cur)
            cur = ""
        cur += ("\n\n" if cur else "") + piece
    if cur:
        groups.append(cur)
    return groups


def parse_json_object(text: str):
    """The first JSON object (or list) in a model's reply, ignoring code fences and chatter; None if there is none."""
    text = re.sub(r"```(?:json)?", "", text or "").strip()
    starts = sorted(i for i in (text.find("{"), text.find("[")) if i >= 0)  # whichever opens first
    for start in starts:
        try:
            return json.JSONDecoder().raw_decode(text[start:])[0]
        except ValueError:
            continue
    return None


# ---- summarise

SUMMARY_SYSTEM = ("You summarise text for another AI assistant that will not read it. Use only what the text says; never "
                  "invent. Be specific: names, numbers, errors, decisions. Plain text, short bullet points, no preamble. "
                  "(×N) means N similar lines; values shown are literal, and 'numbers vary' marks values that differed.")


def summarise(rt: Runtime, paths, focus: str = "") -> str:
    files, notes = rt.guard.expand(paths)
    cut = False
    pieces = []
    for f in files:
        parts = chunk_text(collapse.collapse_repeats(rt.read(f)))
        for i, part in enumerate(parts):
            pieces.append(f"### {f.name}" + (f" (part {i + 1} of {len(parts)})" if len(parts) > 1 else "") + "\n" + part)
    chunks = _pack(pieces)
    if not chunks:
        raise TaskError("the files are empty.")
    if len(chunks) > MAX_CHUNKS:
        raise TaskError(f"that is too much text to read ({len(chunks)} parts). Narrow it down (search it first) and try again.")
    pacing.check_time(rt, "summarise", sum(len(c) for c in chunks), REDUCE_MARGIN if len(chunks) > 1 else 1.0)
    want = f"Focus on: {focus.strip()[:300]}\n\n" if focus.strip() else ""
    pacer = Pacer(rt, "summarise")

    def ask(prompt: str) -> str:
        if not pacer.allow(len(want) + len(prompt)):
            raise TimeUp("took too long (over 5 minutes). Narrow it down and try again.")
        return pacer.run(lambda: rt.chat("summarise", SUMMARY_SYSTEM, want + prompt))

    stopped, done, total, last_round = "", [], len(chunks), None
    if len(chunks) == 1:
        out = ask("Summarise in at most 250 words.\n\nText:\n" + chunks[0])
    else:
        try:
            for _ in range(MAX_ROUNDS):
                total, done = len(chunks), []
                for c in chunks:
                    done.append(ask("Summarise this part in at most 120 words.\n\nText:\n" + c))
                last_round = done  # a whole round: the best answer so far if a later call runs out of time
                chunks = _pack(done)
                if len(chunks) == 1:
                    break
            joined = "\n\n".join(chunks)
            out = ask("These are summaries of parts of one text. Combine them into one summary of at most 250 words.\n\n"
                      + joined[:CHUNK_CHARS])
            if len(joined) > CHUNK_CHARS:
                cut = True
        except TimeUp:
            if last_round is None and not done:
                raise
            parts = last_round if last_round is not None else done
            shown, size = [], 0
            for p in parts:
                if shown and size + len(p) + 1 > RESULT_CHARS - 300:
                    break
                shown.append(p)
                size += len(p) + 1
            out = cap("\n".join(shown), RESULT_CHARS - 300)  # what exists so far, joined
            stopped = (f"\n(not combined: time budget)" if last_round is not None
                       else f"\n(stopped: time budget; read {len(done)} of {total} parts)")
            if len(shown) < len(parts):
                stopped += f"\n(showing the first {len(shown)} of {len(parts)} part summaries)"
    out = out.strip()
    if not out:
        raise TaskError("the model returned nothing.")
    return (out + stopped + ("\n(the summary of summaries was cut)" if cut else "")
            + (f"\n(skipped: {'; '.join(notes)})" if notes else ""))


# ---- extract

EXTRACT_SYSTEM = ("You pull facts out of a text and answer only with one JSON object. Use null for anything the text does "
                  "not state. Never guess.")


def _field_list(fields) -> list:
    items = re.split(r"[,\n]", fields) if isinstance(fields, str) else list(fields or [])
    names = list(dict.fromkeys(str(f).strip() for f in items if str(f).strip()))
    if not names or len(names) > 30:
        raise TaskError("give between 1 and 30 field names.")
    return names


NOT_FOUND = {"", "n/a", "na", "unknown", "not specified", "not stated", "none", "null", "-",
             "not found", "not mentioned", "not available", "not provided"}


def _missing_value(v) -> bool:
    """None, or a placeholder the model wrote instead of null: the field still needs a later part."""
    return v is None or (isinstance(v, str) and v.strip().lower() in NOT_FOUND)


def _chat_or_blank(rt: Runtime, *args) -> str:
    """rt.chat, with a reply that held no text (EmptyAnswer) read as "": it fails to parse like any bad reply, so the
    job retries and then falls back instead of stopping."""
    try:
        return rt.chat(*args)
    except EmptyAnswer:
        return ""


def _ask_fields(rt: Runtime, names: list, part: str):
    """The values for `names` from one part of the text ({name: value}), or None after two bad replies."""
    ask = (f"Fields: {json.dumps(names)}\nAnswer with one JSON object whose keys are exactly these fields.\n\n"
           f"Text:\n{part}")
    problem = ""
    for _ in (1, 2):
        reply = _chat_or_blank(rt, "extract", EXTRACT_SYSTEM, ask + (f"\n\nYour last answer was rejected: {problem} Try again." if problem else ""), True)
        data = parse_json_object(reply)
        if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
            data = data[0]
        if not isinstance(data, dict):
            problem = "it was not a JSON object."
            continue
        missing = [n for n in names if n not in data]
        if missing:
            problem = "these keys were missing: " + ", ".join(missing) + "."
            continue
        return {n: data[n] for n in names}
    return None


def extract(rt: Runtime, path, fields) -> str:
    """Reads the whole file part by part, asking only for the fields still missing; stops once all have a value."""
    names = _field_list(fields)
    f = rt.guard.check_file(path)
    chunks = _pack(chunk_text(rt.read(f)))
    if not chunks:
        raise TaskError("the file is empty.")
    # only a single part has to fit (with the same margin the loop uses); the loop watches the rest
    pacing.check_time(rt, "extract", max(len(c) for c in chunks[:MAX_CHUNKS]), pacing.PACE_MARGIN)
    pacer = Pacer(rt, "extract")
    found = {}
    read = bad = 0
    stopped = ""
    for part in chunks[:MAX_CHUNKS]:
        todo = [n for n in names if n not in found]
        if not todo:
            break
        if not pacer.allow(len(part)):
            stopped = "time budget"
            break
        read += 1
        try:
            got = pacer.run(lambda: _ask_fields(rt, todo, part))
        except EngineError as err:
            if read == 1:
                raise
            read -= 1
            stopped = str(err)
            break
        if got is None:
            bad += 1
            continue
        found.update({n: v for n, v in got.items() if not _missing_value(v)})
    if read == 0 and stopped:
        raise Unavailable(f"this would take too long on the local model ({rt.config.model('extract')}); "
                          "do it yourself, or narrow it down.")
    if read and bad == read:
        raise TaskError("the model could not produce valid JSON for those fields. Do this part yourself.")
    out = json.dumps({n: found.get(n) for n in names}, ensure_ascii=False)
    missing = [n for n in names if n not in found]
    if missing or bad or stopped:
        out += (f"\n(read {read} of {len(chunks)} parts" + (f"; not found: {', '.join(missing)}" if missing else "")
                + (f"; {bad} could not be read" if bad else "") + (f"; stopped: {stopped}" if stopped else "") + ")")
    return out


# ---- classify

def load_items(path: Path, text: str) -> list:
    suffix = path.suffix.lower()
    if suffix == ".json":
        try:
            data = json.loads(text)
        except ValueError:
            raise TaskError("that .json file is not valid JSON.") from None
        if not isinstance(data, list):
            raise TaskError("a .json items file must hold a list.")
        items = [x if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in data]
    elif suffix == ".csv":
        rows = list(csv.reader(io.StringIO(text)))
        head = rows[0] if rows else []
        items = ["; ".join(f"{h}: {v}" for h, v in zip(head, row) if v.strip()) for row in rows[1:]]
    else:
        items = text.splitlines()
    items = [" ".join(i.split())[:ITEM_CHARS] for i in items if i.strip()]
    if not items:
        raise TaskError("there are no items in that file.")
    if len(items) > MAX_ITEMS:
        raise TaskError(f"{len(items)} items is too many (limit {MAX_ITEMS}). Split the file.")
    return items


CLASSIFY_SYSTEM = ("You sort numbered items into the allowed labels. Answer only with JSON: "
                   "{\"answers\": [{\"n\": 1, \"label\": \"<one allowed label>\"}, {\"n\": 2, \"label\": \"unsure\"}]}. Give exactly one entry per item, using the item's "
                   "number as n. Each label must be one of the allowed labels, or \"unsure\" when none clearly fits.")


def _label_list(labels) -> list:
    items = re.split(r"[,\n]", labels) if isinstance(labels, str) else list(labels or [])
    names = list(dict.fromkeys(str(x).strip() for x in items if str(x).strip()))
    if len(names) < 2 or len(names) > 20:
        raise TaskError("give between 2 and 20 labels.")
    return names


def _item_number(v):
    """An item number from an int, a whole float or a numeric string; None for anything else (bools included)."""
    if isinstance(v, bool):
        return None
    try:
        f = float(str(v).strip()) if isinstance(v, (str, int, float)) else None
    except ValueError:
        return None
    return int(f) if f is not None and f == f and abs(f) < 1e9 and f == int(f) else None


def _classify_answers(data, wanted: list, labels: list, lookup: dict) -> dict:
    """{n: label} for the item numbers in `wanted`, read from a reply keyed by n (or, leniently, positional)."""
    def pick(x):
        return lookup.get(str(x).strip().lower(), "unsure")

    def keyed(pairs):
        found = {}
        for n, x in pairs:
            n = _item_number(n)
            if n in wanted and n not in found:
                found[n] = pick(x)
        return found

    got = data
    if isinstance(data, dict):
        if "answers" in data:
            got = data["answers"]
        elif "labels" in data:
            got = data["labels"]
        elif data and all(_item_number(k) is not None for k in data):
            return keyed(data.items())
        else:
            return {}
    if isinstance(got, dict):
        return keyed(got.items())
    if not isinstance(got, list):
        return {}
    if got and all(isinstance(a, dict) for a in got):
        return keyed((a.get("n"), a.get("label")) for a in got)
    if not all(x is None or isinstance(x, (str, int, float)) for x in got):
        return {}
    if len(got) != len(wanted) or (len(got) == len(labels) and [str(x).strip().lower() for x in got] == [x.lower() for x in labels]):
        return {}
    return {n: pick(x) for n, x in zip(wanted, got)}


def _classify_batch(rt: Runtime, labels: list, batch: list) -> list:
    lookup = {x.lower(): x for x in labels}
    done = {}
    for attempt in range(2):  # the second go asks only for items still missing
        wanted = [n for n in range(1, len(batch) + 1) if n not in done]
        if not wanted:
            break
        numbered = "\n".join(f"{n}. {batch[n - 1]}" for n in wanted)
        head = f"Items ({len(wanted)}):" if attempt == 0 else "Items still to label:"
        ask = f"Allowed labels: {json.dumps(labels)}\n{head}\n{numbered}"
        data = parse_json_object(_chat_or_blank(rt, "classify", CLASSIFY_SYSTEM, ask, True))
        done.update(_classify_answers(data, wanted, labels, lookup))
    return [done.get(n, "unsure") for n in range(1, len(batch) + 1)]


def prune_results(folder: Path, days: int = 0, now=None) -> None:
    """Deletes saved classify results older than `days` (default RESULT_DAYS) days."""
    limit = (now or time.time()) - (days or RESULT_DAYS) * 86400
    for f in folder.glob("classify-*.json"):
        try:
            if f.stat().st_mtime < limit:
                f.unlink()
        except OSError:
            pass


def classify(rt: Runtime, items_path, labels) -> str:
    names = _label_list(labels)
    f = rt.guard.check_file(items_path)
    items = load_items(f, rt.read(f))
    pacing.check_time(rt, "classify", sum(len(i) + 8 for i in items))
    pacer = Pacer(rt, "classify")
    result = []
    for i in range(0, len(items), BATCH):
        batch = items[i:i + BATCH]
        if not pacer.allow(sum(len(t) + 8 for t in batch)):
            if not result:
                raise TimeUp("took too long (over 5 minutes). Narrow it down and try again.")
            break
        result += pacer.run(lambda: _classify_batch(rt, names, batch))
    counts = {}
    for label in result:
        counts[label] = counts.get(label, 0) + 1
    partial = f"{len(result)} of {len(items)} items (stopped: time budget)" if len(result) < len(items) else f"{len(items)} items"
    head = f"Sorted {partial}: " + ", ".join(f"{k}={v}" for k, v in counts.items()) + "."
    rows = [f"{i + 1} {lab} | {items[i][:50]}" for i, lab in enumerate(result)]
    if len(head) + sum(len(r) + 1 for r in rows) + 1 <= RESULT_CHARS:
        return head + "\n" + "\n".join(rows)
    out_dir = rt.data_dir / "local-ai" / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    prune_results(out_dir)
    target = out_dir / f"classify-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')}.json"
    target.write_text(json.dumps({"labels": names, "counts": counts, "items": [{"n": i + 1, "label": lab, "text": items[i]}
                                  for i, lab in enumerate(result)]}, ensure_ascii=False, indent=1), encoding="utf-8")
    tail = f"\nFull list (JSON): {target}"
    room = RESULT_CHARS - len(head) - len(tail) - 40
    shown = []
    for r in rows:
        if room < len(r) + 1:
            break
        shown.append(r)
        room -= len(r) + 1
    return head + "\n" + "\n".join(shown) + f"\n... {len(rows) - len(shown)} more." + tail


# ---- status

def status_text(info: dict) -> str:
    wk = info["week"]
    lines = [f"Local AI: {'ready' if info['usable'] else 'not available'} (mode {info['mode']}, engine {info['engine']}"
             + (f", {info['url']}" if info["url"] else "") + ")."]
    if info["reason"]:
        lines.append("Reason: " + info["reason"])
    chosen = [f"{t}={e['model']}{'' if e['installed'] else ' (missing)'}" for t, e in info["chosen"].items() if e["model"]]
    lines.append("Models: " + (", ".join(chosen) if chosen else "none chosen"))
    lines.append(f"Last 7 days: {wk['calls']} calls, {wk['input_tokens']} tokens read, {wk['output_tokens']} written, "
                 f"{wk['bytes_read'] // 1024} KB of files.")
    return "\n".join(lines)


def status(config=None, client=None, data_dir=None) -> str:
    try:
        return cap(status_text(manage.status_info(config, client, data_dir)))
    except Exception as err:
        return f"unavailable: {err}"
