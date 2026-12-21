"""Bounded DeepSeek chat client, per-run USD budget enforcement, and strict JSON response validation."""

from __future__ import annotations

import argparse
import functools
import json
import os
import urllib.error
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import delphi.core.taxonomy as TX
import delphi.db.store as store
from delphi.index.common import CATEGORIES, HERE, RECEPTION_CHARS, STANCES, facade

DEEPSEEK = "https://api.deepseek.com/chat/completions"
MODEL = "deepseek-flash"
MAX_OUTPUT_TOKENS = 4096
MAX_REQUEST_BYTES = 96_000
# Peak cache-miss rates from api-docs.deepseek.com/quick_start/pricing/, checked 2026-10-27.
INPUT_USD_PER_MILLION = Decimal("0.30")
OUTPUT_USD_PER_MILLION = Decimal("1.20")
DISABLED = "DeepSeek generation is disabled: explicitly authorize it and set a positive per-run USD budget"


class GenerationBudget:
    """A per-run spending cap. Each request reserves its worst-case cost; metered usage can lower it."""

    def __init__(self, enabled: bool = False, limit: Decimal = Decimal(0)):
        self.enabled, self.limit = enabled, limit
        self.calls: list[dict[str, Any]] = []

    @property
    def used(self) -> Decimal:
        return sum((c["cost"] for c in self.calls), Decimal(0))

    def require_enabled(self) -> None:
        if not self.enabled or self.limit <= 0:
            raise RuntimeError(DISABLED)

    def reserve(self, request_bytes: int) -> dict[str, Any]:
        self.require_enabled()
        ceiling = request_bytes + 1024  # input tokens are at most the UTF-8 byte count; the extra 1024 covers chat formatting
        cost = (ceiling * INPUT_USD_PER_MILLION + MAX_OUTPUT_TOKENS * OUTPUT_USD_PER_MILLION) / 1_000_000
        if self.used + cost > self.limit:
            raise RuntimeError("DeepSeek run budget exhausted: the next worst-case request would exceed the cap")
        reservation = {"input_ceiling": ceiling, "cost": cost, "state": "reserved"}
        self.calls.append(reservation)
        return reservation

    def settle(self, call: dict[str, Any], usage: Any) -> None:
        if not isinstance(usage, dict):
            return
        prompt, completion = usage.get("prompt_tokens"), usage.get("completion_tokens")
        if type(prompt) is not int or type(completion) is not int:
            return
        if 0 <= prompt <= call["input_ceiling"] and 0 <= completion <= MAX_OUTPUT_TOKENS:
            call.update(
                cost=(prompt * INPUT_USD_PER_MILLION + completion * OUTPUT_USD_PER_MILLION) / 1_000_000,
                state="metered_peak_upper_bound",
                prompt_tokens=prompt,
                completion_tokens=completion,
            )


GENERATION_BUDGET = GenerationBudget()  # disabled; index.main() or callers configure it


def _active_budget() -> GenerationBudget:
    fac = facade()
    if fac is not None and isinstance(getattr(fac, "GENERATION_BUDGET", None), GenerationBudget):
        return fac.GENERATION_BUDGET
    return GENERATION_BUDGET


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


def _arg_type(fn, *args):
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
    raise RuntimeError("no DeepSeek key: set DEEPSEEK_API_KEY, or the secret deepseek_api_key in Supabase Vault (see README)")


def _call_deepseek_key() -> str:
    fac = facade()
    fn = getattr(fac, "deepseek_key", None) if fac is not None else None
    if fn is not None and fn is not deepseek_key:
        return fn()
    return deepseek_key()


def chat(system: str, user: str) -> str:
    """The model's reply to one message."""
    body = json.dumps({
        "model": MODEL,
        "thinking": {"type": "disabled"},
        "temperature": 0,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "response_format": {"type": "json_object"},
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
    }).encode()
    if len(body) > MAX_REQUEST_BYTES:
        raise RuntimeError("DeepSeek request is too large for a bounded classification call")
    budget = _active_budget()
    budget.require_enabled()  # before resolving the key
    key = _call_deepseek_key()
    reservation = budget.reserve(len(body))
    req = urllib.request.Request(DEEPSEEK, body, {"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=45) as r:
        out = json.load(r)
    if not isinstance(out, dict):
        raise RuntimeError("DeepSeek gave no complete reply")
    budget.settle(reservation, out.get("usage"))
    choices = out.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise RuntimeError("DeepSeek gave no complete reply")
    message = choices[0].get("message")
    if choices[0].get("finish_reason") != "stop" or not isinstance(message, dict) or message.get("tool_calls"):
        raise RuntimeError("DeepSeek gave no complete reply")
    content = message.get("content")
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("DeepSeek gave an empty reply")
    return content


def _text(value: Any, limit: int) -> bool:
    """A non-blank string of at most limit characters."""
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def _check_reception(value: Any, data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != {"text", "links"} or not _text(value["text"], RECEPTION_CHARS):
        raise RuntimeError("DeepSeek gave an invalid reception draft")
    known = {r["url"] for r in data["responses"]}
    links = value["links"]
    if not isinstance(links, list) or not links or any(not isinstance(u, str) or u not in known for u in links) \
            or len(set(links)) != len(links):
        raise RuntimeError("DeepSeek reception references an unresolved response")
    return value


def _check_label(r: Any) -> None:
    fields = {"key", "category", "subject", "tags", "reason"}
    if not isinstance(r, dict) or set(r) != fields or not isinstance(r["category"], str) or r["category"] not in CATEGORIES:
        raise RuntimeError("DeepSeek gave an invalid classification")
    if not isinstance(r["key"], str) or not isinstance(r["subject"], str) or not TX.is_code(r["subject"]):
        raise RuntimeError("DeepSeek gave an invalid classification identity or subject")
    if not isinstance(r["tags"], list) or len(r["tags"]) > 4 or not all(_text(t, 80) for t in r["tags"]):
        raise RuntimeError("DeepSeek gave invalid classification tags")
    if not _text(r["reason"], 200):
        raise RuntimeError("DeepSeek gave no valid classification reason")


def _check_stance(r: Any) -> None:
    if not isinstance(r, dict) or set(r) != {"url", "stance", "reason"}:
        raise RuntimeError("DeepSeek gave an invalid stance proposal")
    stance = r["stance"]
    if stance is not None and not (isinstance(stance, str) and stance in STANCES):
        raise RuntimeError("DeepSeek gave an invalid stance proposal")
    if not isinstance(r["url"], str) or not _text(r["reason"], 200):
        raise RuntimeError("DeepSeek gave no valid stance identity or reason")


def _call_chat(system: str, user: str) -> str:
    fac = facade()
    fn = getattr(fac, "chat", None) if fac is not None else None
    if fn is not None and fn is not chat:
        return fn(system, user)
    return chat(system, user)


def ask(prompt_file: str, name: str, data: Any) -> Any:
    """The model's validated JSON reply to a prompt file, given the data between BEGIN_<name> and END_<name>."""
    fac = facade()
    base_dir = getattr(fac, "HERE", HERE) if fac is not None else HERE
    value = json.loads(_call_chat((base_dir / "prompts" / prompt_file).read_text(), f"BEGIN_{name}\n{json.dumps(data, ensure_ascii=False)}\nEND_{name}"))
    if prompt_file == "reception.md":
        return _check_reception(value, data)
    if not isinstance(value, dict) or set(value) != {"results"} or not isinstance(value["results"], list):
        raise RuntimeError("DeepSeek gave no results array")
    replies = value["results"]
    if prompt_file == "label.md":
        expected = {entry["key"] for entry in data}
        if len(expected) != len(data):
            raise RuntimeError("ambiguous entry keys in classification batch; split the batch")
        for r in replies:
            _check_label(r)
        returned = [r["key"] for r in replies]
    elif prompt_file == "stance.md":
        expected = {r["url"] for entry in data for r in entry["responses"]}
        for r in replies:
            _check_stance(r)
        returned = [r["url"] for r in replies]
    else:
        raise RuntimeError("unsupported structured DeepSeek prompt")
    if len(returned) != len(expected) or set(returned) != expected:
        raise RuntimeError("DeepSeek omitted, duplicated or invented a result identity")
    return replies


# Errors from ask(): the API fails or times out, or the reply is not valid JSON of the expected shape.
LABELER_ERRORS = (RuntimeError, json.JSONDecodeError, urllib.error.URLError, TimeoutError)


def canned_replies(labeler: str, allow_none: bool = False) -> Any:
    """For --labeler canned:<file.json> (tests), the replies in that file; else None."""
    validate_labeler(labeler, allow_none)
    return json.loads(Path(labeler.split(":", 1)[1]).read_text()) if labeler.startswith("canned:") else None
