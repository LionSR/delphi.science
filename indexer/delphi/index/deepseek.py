"""DeepSeek for the indexer: one bounded chat call, a spending cap for each run, and many items asked side by side.

Every prompt file in delphi/data/prompts that ask_all() uses has one protocol. The items go in as a JSON array between
BEGIN_ITEMS and END_ITEMS, each with a number `n`; the answers come back as {"results": [{"n": 0, ...}]}. The caller's
check() decides whether an answer may be used, so nothing a model writes is stored unchecked."""

from __future__ import annotations

import argparse
import datetime as dt
import functools
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, NamedTuple

import delphi.db.store as store
from delphi.core.constants import DATA

DEEPSEEK = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"
MAX_OUTPUT_TOKENS = 4096
MAX_REQUEST_BYTES = 96_000
DISABLED = "DeepSeek generation is disabled: explicitly authorize it and set a positive per-run USD budget"
RETRY_SECONDS = 3
WORKERS = 8
GIVE_UP = 3  # batches that find the API down before any answer, after which the rest are not tried


class BudgetExhausted(RuntimeError):
    """The next request could pass the run's cap. An ordinary end of a run: the rest waits for the next one."""


class Refused(RuntimeError):
    """No key, a key that is not accepted, or an empty balance. A person has to act, so a run must fail on it."""


class Unreachable(RuntimeError):
    """The API failed twice in a row; the same request may work later."""


class Unusable(RuntimeError):
    """The request was not accepted, or its answer is blank, cut off or not what was asked for."""


class Blank(Unusable):
    """An empty answer, which JSON mode sometimes gives; DeepSeek's advice is to ask again."""


class Rates(NamedTuple):
    """USD per million tokens."""

    input: Decimal
    cached: Decimal
    output: Decimal


# api-docs.deepseek.com/quick_start/pricing/, read 2026-12-23. Off-peak is half. Chinese public holidays are off-peak
# all day; they are counted here as ordinary days, so the cap errs on the safe side.
PEAK = Rates(Decimal("0.30"), Decimal("0.006"), Decimal("1.20"))
OFF_PEAK = Rates(*(r / 2 for r in PEAK))


def is_peak(at: dt.datetime) -> bool:
    """01:00-04:00 and 06:00-10:00 UTC, Monday to Friday."""
    at = at.astimezone(dt.timezone.utc)
    return at.weekday() < 5 and (1 <= at.hour < 4 or 6 <= at.hour < 10)


def rates(now: dt.datetime | None = None) -> Rates:
    """The rates for a request sent now; the peak ones already if peak hours start before it must have ended."""
    now = now or dt.datetime.now(dt.timezone.utc)
    return PEAK if is_peak(now) or is_peak(now + dt.timedelta(minutes=2)) else OFF_PEAK


class GenerationBudget:
    """A per-run spending cap. Each request reserves its worst-case cost; metered usage can lower it. Requests may run
    side by side: one that does not fit waits for those under way, whose real cost is nearly always far lower."""

    def __init__(self, enabled: bool = False, limit: Decimal = Decimal(0)):
        self.enabled, self.limit = enabled, limit
        self.calls: list[dict[str, Any]] = []
        self._changed = threading.Condition()

    @property
    def used(self) -> Decimal:
        return sum((c["cost"] for c in list(self.calls)), Decimal(0))

    def require_enabled(self) -> None:
        if not self.enabled or self.limit <= 0:
            raise RuntimeError(DISABLED)

    def reserve(self, request_bytes: int) -> dict[str, Any]:
        self.require_enabled()
        ceiling = request_bytes + 1024  # input tokens are at most the UTF-8 byte count; the extra 1024 covers chat formatting
        with self._changed:
            while True:
                price = rates()
                cost = (ceiling * price.input + MAX_OUTPUT_TOKENS * price.output) / 1_000_000
                if self.used + cost <= self.limit:
                    break
                if not any(c["state"] == "reserved" for c in self.calls):
                    raise BudgetExhausted("DeepSeek run budget exhausted: the next worst-case request would exceed the cap")
                self._changed.wait()
            reservation = {"input_ceiling": ceiling, "cost": cost, "state": "reserved", "rates": price}
            self.calls.append(reservation)
        return reservation

    def settle(self, call: dict[str, Any], usage: Any) -> None:
        """Ends a request: at its metered cost, or without usable numbers at the whole reservation."""
        with self._changed:
            call["state"] = "unmetered"
            usage = usage if isinstance(usage, dict) else {}
            prompt, completion, cached = usage.get("prompt_tokens"), usage.get("completion_tokens"), usage.get("prompt_cache_hit_tokens", 0)
            if (type(prompt) is int and type(completion) is int and 0 <= prompt <= call["input_ceiling"]
                    and 0 <= completion <= MAX_OUTPUT_TOKENS):
                cached = cached if type(cached) is int and 0 <= cached <= prompt else 0
                price = call["rates"]
                call.update(
                    cost=((prompt - cached) * price.input + cached * price.cached + completion * price.output) / 1_000_000,
                    state="metered",
                    prompt_tokens=prompt,
                    completion_tokens=completion,
                )
            self._changed.notify_all()

    def __str__(self) -> str:
        return f"${self.used:.4f} of ${self.limit} over {len(self.calls)} requests"


GENERATION_BUDGET = GenerationBudget()  # disabled; index.main() or callers configure it


def parse_usd(value: str, error: str) -> Decimal:
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise ValueError(error) from None
    if not amount.is_finite() or amount < 0:
        raise ValueError(error)
    return amount


def generation_settings() -> tuple[bool, Decimal]:
    """ORI_DEEPSEEK_ENABLED and ORI_DEEPSEEK_MAX_RUN_USD; unset means disabled."""
    enabled = os.environ.get("ORI_DEEPSEEK_ENABLED", "").lower() == "true"
    limit = parse_usd(os.environ.get("ORI_DEEPSEEK_MAX_RUN_USD") or "0", "ORI_DEEPSEEK_MAX_RUN_USD must be a finite nonnegative number")
    return enabled, limit


def arg_type(fn, *args):
    """An argparse type from a function that raises ValueError; the error is the option's message."""
    def parse(value: str):
        try:
            return fn(value, *args)
        except ValueError as err:
            raise argparse.ArgumentTypeError(str(err)) from None
    return parse


def validate_labeler(labeler: str, allow_none: bool = False) -> str:
    canned = labeler.startswith("canned:") and labeler.split(":", 1)[1].strip()
    if labeler == "deepseek" or (allow_none and labeler == "none") or canned:
        return labeler
    raise ValueError("labeler must be deepseek" + (", none" if allow_none else "") + ", or canned:<file.json>; no other provider is supported")


@functools.cache
def deepseek_key() -> str:
    """DEEPSEEK_API_KEY, or else the secret deepseek_api_key in Supabase Vault."""
    key = os.environ.get("DEEPSEEK_API_KEY") or store.secret("deepseek_api_key")
    if isinstance(key, str) and key.strip():
        return key.strip()
    raise Refused("no DeepSeek key: set DEEPSEEK_API_KEY, or the secret deepseek_api_key in Supabase Vault (see README)")


def _answer(out: Any) -> str:
    """The text of a complete reply."""
    choices = out.get("choices") if isinstance(out, dict) else None
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise Unusable("DeepSeek gave no complete reply")
    message = choices[0].get("message")
    if choices[0].get("finish_reason") != "stop" or not isinstance(message, dict) or message.get("tool_calls"):
        raise Unusable("DeepSeek gave no complete reply")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise Blank("DeepSeek gave an empty reply")
    return content


def _request(body: bytes, key: str) -> str:
    """One paid request."""
    budget = GENERATION_BUDGET
    reservation = budget.reserve(len(body))
    usage = None
    try:
        req = urllib.request.Request(DEEPSEEK, body, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=45) as r:
            out = json.load(r)
        usage = out.get("usage") if isinstance(out, dict) else None
        return _answer(out)
    except urllib.error.HTTPError as err:
        if err.code < 500:  # not taken, so not billed
            usage = {"prompt_tokens": 0, "completion_tokens": 0}
        if err.code in (401, 402, 403):
            raise Refused(f"DeepSeek answered HTTP {err.code}" + (" (the balance is empty)" if err.code == 402 else " (the key is not accepted)")) from None
        if err.code == 429 or err.code >= 500:
            raise Unreachable(f"DeepSeek answered HTTP {err.code}") from None
        raise Unusable(f"DeepSeek answered HTTP {err.code}") from None
    except json.JSONDecodeError:
        raise Unusable("DeepSeek gave no JSON") from None
    except OSError as err:  # URLError and timeouts
        raise Unreachable(f"DeepSeek could not be reached: {err}") from None
    finally:
        budget.settle(reservation, usage)


def chat(system: str, user: str) -> str:
    """The model's reply to one message. A failure that may pass, or a blank answer, is tried once more."""
    body = json.dumps({
        "model": MODEL,
        "thinking": {"type": "disabled"},
        "temperature": 0,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }).encode()
    if len(body) > MAX_REQUEST_BYTES:
        raise Unusable("DeepSeek request is too large for a bounded classification call")
    GENERATION_BUDGET.require_enabled()  # before resolving the key
    key = deepseek_key()
    try:
        return _request(body, key)
    except Unreachable:
        time.sleep(RETRY_SECONDS)
    except Blank:
        pass
    return _request(body, key)


Item = dict[str, Any]
Check = Callable[[Item, dict[str, Any]], Any]  # the value to use for an item, given its answer; ValueError if it is unusable


def is_text(value: Any, limit: int) -> bool:
    """A non-blank string of at most limit characters."""
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def prompt(name: str) -> str:
    return (DATA / "prompts" / f"{name}.md").read_text(encoding="utf-8")


@dataclass
class Batch:
    """What became of the items of one batch."""

    answers: list[tuple[Item, Any]] = field(default_factory=list)
    failed: list[Item] = field(default_factory=list)  # asked alone, and still no usable answer
    unreached: list[Item] = field(default_factory=list)
    left: list[Item] = field(default_factory=list)  # the cap was reached first
    refused: Refused | None = None

    def __iadd__(self, other: "Batch") -> "Batch":
        self.answers += other.answers
        self.failed += other.failed
        self.unreached += other.unreached
        self.left += other.left
        self.refused = self.refused or other.refused
        return self


_UNSTORABLE = re.compile("[\x00\ud800-\udfff]")  # Postgres refuses these


def _storable(value: Any) -> Any:
    if isinstance(value, str):
        return _UNSTORABLE.sub("", value)
    if isinstance(value, list):
        return [_storable(v) for v in value]
    return {_storable(k): _storable(v) for k, v in value.items()} if isinstance(value, dict) else value


def _ask_batch(system: str, items: list[Item], check: Check) -> Batch:
    """Asks about the items together. Those without a usable answer are asked again in halves, down to one alone."""
    out = Batch()
    # A key that starts with "_" is for the caller only.
    data = [{"n": n, **{k: v for k, v in item.items() if not k.startswith("_")}} for n, item in enumerate(items)]
    try:
        reply = _storable(json.loads(chat(system, f"BEGIN_ITEMS\n{json.dumps(data, ensure_ascii=False)}\nEND_ITEMS")))
        results = reply.get("results") if isinstance(reply, dict) else None
    except BudgetExhausted:
        out.left += items
        return out
    except Refused as err:
        out.left += items
        out.refused = err
        return out
    except Unreachable:
        out.unreached += items
        return out
    except (Unusable, json.JSONDecodeError):
        results = None
    found: dict[int, dict[str, Any]] = {}
    twice: set[int] = set()
    for r in results if isinstance(results, list) else []:
        if isinstance(r, dict) and type(n := r.get("n")) is int:
            twice |= {n} & found.keys()
            found[n] = r
    again = []
    for n, item in enumerate(items):
        try:
            if n not in found or n in twice:
                raise ValueError("no single answer")
            out.answers.append((item, check(item, found[n])))
        except (ValueError, TypeError, KeyError, AttributeError):
            again.append(item)
    if len(items) == 1:
        out.failed += again
    elif again:
        half = (len(again) + 1) // 2
        for part in filter(None, (again[:half], again[half:])):
            out += _ask_batch(system, part, check)
    return out


@dataclass
class Tally:
    """How a question put to many items went."""

    answered: int = 0
    failed: int = 0
    unreached: int = 0
    left: int = 0

    def __str__(self) -> str:
        more = [f"{n} {what}" for n, what in ((self.failed, "without a usable answer"), (self.unreached, "not reached"),
                                              (self.left, "left for the next run")) if n]
        return ", ".join([f"{self.answered} answered", *more])


def ask_all(
    system: str,
    items: list[Item],
    check: Check,
    use: Callable[[list[tuple[Item, Any]], list[Item]], None],
    *,
    size: int = 20,
    workers: int = WORKERS,
) -> Tally:
    """Puts one question to every item, in batches side by side. As each batch ends, use(answers, failed) is called in
    the caller's thread, so what was paid for is stored even if the run ends early. Reaching the cap ends it normally;
    a refused key or an empty balance raises Refused, after the answers already received were used."""
    tally = Tally()
    if not items:
        return tally
    GENERATION_BUDGET.require_enabled()
    deepseek_key()  # once, before the threads
    batches = [items[i:i + size] for i in range(0, len(items), size)]
    refused: Refused | None = None
    stop, down = False, 0
    with ThreadPoolExecutor(workers) as pool:
        running: set[Future[Batch]] = set()
        while running or batches:
            while batches and not stop and len(running) < workers:
                running.add(pool.submit(_ask_batch, system, batches.pop(0), check))
            if stop:
                tally.left += sum(map(len, batches))
                batches = []
            if not running:
                break
            done, running = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                b = future.result()
                tally.answered += len(b.answers)
                tally.failed += len(b.failed)
                tally.unreached += len(b.unreached)
                tally.left += len(b.left)
                refused = refused or b.refused
                down += bool(b.unreached)
                stop = stop or bool(b.left) or (down >= GIVE_UP and not tally.answered)
                if b.answers or b.failed:
                    use(b.answers, b.failed)
    if refused:
        print(f"DeepSeek: {tally}", file=sys.stderr)
        raise refused
    return tally


def quoted(quote: Any, text: str, least: int = 8) -> bool:
    """True if the quote is really in the text, apart from case and spacing."""
    def plain(s: str) -> str:
        return " ".join(s.split()).casefold()

    return isinstance(quote, str) and len(plain(quote)) >= least and plain(quote) in plain(text)


# What a caller that asks about one thing reports instead of failing.
LABELER_ERRORS = (RuntimeError, json.JSONDecodeError, urllib.error.URLError, TimeoutError)


def canned_replies(labeler: str, allow_none: bool = False) -> Any:
    """For --labeler canned:<file.json> (tests), the replies in that file; else None."""
    validate_labeler(labeler, allow_none)
    return json.loads(Path(labeler.split(":", 1)[1]).read_text()) if labeler.startswith("canned:") else None
