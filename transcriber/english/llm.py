"""A small Gemini client for translation and summaries, using only the standard library.

Requests go to Google's OpenAI-compatible Gemini endpoint. Only transcript *text* is sent (never audio). The key is
read from the GEMINI_API_KEY (or GOOGLE_API_KEY) environment variable and is deliberately not accepted as a
command-line argument, so it never appears in process listings or logs.
"""

from __future__ import annotations

import http.client
import json
import math
import os
import random
import re
import tempfile
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import transcriber.files.storage as storage
from transcriber.costs import ledger
from transcriber.files.textutil import write_json

try:
    import fcntl
except ImportError:  # not a Mac or Linux
    fcntl = None

DEFAULT_GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"  # override with --llm-model / VAANI_GEMINI_MODEL when a newer model is in use
RETRY_STATUS = {408, 409, 429, 500, 502, 503, 504}


class LLMError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class Completion:
    text: str
    truncated: bool = False  # the model stopped because it hit max_tokens


# Opt-in: the most requests the app sends to Gemini in a day (UTC). Unset or 0, the default: no limit.
CALLS_PER_DAY = "VAANI_GEMINI_CALLS_PER_DAY"
_COUNTING = threading.Lock()


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


@contextmanager
def _counting():
    """Lets one thread of one process on this computer count at a time (the hosted site runs a single copy)."""
    with _COUNTING:
        if fcntl is None:
            yield
            return
        name = f"vaani-gemini-requests-{os.getuid()}.lock"
        lock = os.open(Path(tempfile.gettempdir()) / name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield
        finally:
            os.close(lock)


def _count_request() -> None:
    """Count one request against VAANI_GEMINI_CALLS_PER_DAY, if it is set, and raise LLMError once today's are used
    up. The count is a file in the data folder, so it holds across restarts and is shared by the website and its
    worker scripts. A setting that is not a whole number stops every request: it was set to cap spending."""
    setting = os.environ.get(CALLS_PER_DAY, "").strip()
    try:
        limit = int(setting or 0)
    except ValueError:
        raise LLMError(f"{CALLS_PER_DAY} must be a whole number of requests a day, not {setting!r}.") from None
    if limit <= 0:
        return
    day = _today()
    path = storage.DATA / "usage" / "gemini" / f"{day}.json"
    try:
        with _counting():
            try:
                calls = int(json.loads(path.read_text(encoding="utf-8"))["calls"])
            except FileNotFoundError:
                calls = 0
            if calls >= limit:
                raise LLMError(
                    f"Today's Gemini allowance ({limit} requests, {CALLS_PER_DAY}) is used up. "
                    "It starts again at midnight UTC."
                )
            path.parent.mkdir(parents=True, exist_ok=True)
            write_json(path, {"day": day, "calls": calls + 1, "limit": limit})
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise LLMError(f"Could not count today's Gemini requests in {path}: {error}") from None


RATE_LIMIT_STATUS = {429}  # "slow down": worth waiting longer for than an ordinary server error
RATE_LIMIT_RETRIES = 6
MAX_WAIT_SECONDS = 60.0


def _wait_seconds(attempt: int, retry_after: str | None = None, max_wait: float = MAX_WAIT_SECONDS) -> float:
    """Honor a server's Retry-After (in seconds) when given; otherwise back off exponentially with jitter."""
    if retry_after:
        try:
            return min(max_wait, max(0.0, float(retry_after)))
        except ValueError:
            pass  # an HTTP date: fall back to backoff
    return min(max_wait, 2.0**attempt) * random.uniform(0.75, 1.25)


def _request(
    url: str,
    payload: dict | None,
    headers: dict,
    timeout: float,
    retries: int = 3,
    *,
    rate_limit_retries: int = RATE_LIMIT_RETRIES,
    max_wait: float = MAX_WAIT_SECONDS,
    cost: dict | None = None,
) -> dict:
    """POST `payload` (GET when None) and return the JSON reply. Server errors are retried `retries` times, "slow down"
    replies up to `rate_limit_retries` times, waiting at most `max_wait` seconds between tries. Every request to
    Gemini goes through here, so this is where the daily limit (VAANI_GEMINI_CALLS_PER_DAY) is kept, and where a
    reply is written to the cost ledger when the caller passes `cost` (what the call was for: its stage, run and
    recording)."""
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    attempt = timeouts = 0
    while True:
        method = "GET" if data is None else "POST"
        request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
        for name, value in headers.items():  # the key: sent to `url` only, never on to where a redirect points
            request.add_unredirected_header(name, value)
        _count_request()  # each try, as each may be billed
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                value = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", errors="replace")[:1000]
            error.close()
            limit = max(retries, rate_limit_retries) if retries and error.code in RATE_LIMIT_STATUS else retries
            if error.code in RETRY_STATUS and attempt < limit:
                time.sleep(
                    _wait_seconds(attempt, error.headers.get("Retry-After") if error.headers else None, max_wait)
                )
                attempt += 1
                continue
            raise LLMError(f"HTTP {error.code} from {url}: {body}", error.code, body) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as error:
            reason = getattr(error, "reason", error)
            timed_out = isinstance(reason, TimeoutError)
            timeouts += timed_out
            # A refused connection means nothing is listening: fail at once.
            # A timeout is retried only once: each attempt already waited the full timeout, and a paid API may have
            # processed (and billed) the request anyway.
            if attempt < retries and not isinstance(reason, ConnectionRefusedError) and timeouts <= 1:
                time.sleep(_wait_seconds(attempt, max_wait=max_wait))
                attempt += 1
                continue
            raise LLMError(f"Could not reach {url}: {reason or type(error).__name__}") from None
        except ValueError as error:
            raise LLMError(f"Unreadable response from {url}: {error}") from None
        if not isinstance(value, dict):
            raise LLMError(f"Unexpected response from {url}: {str(value)[:300]}")
        if isinstance(cost, dict):
            _keep_cost(url, payload, value, cost, attempt + 1)
        return value


def _keep_cost(url: str, payload: object, reply: dict, cost: dict, attempts: int) -> None:
    """Record a paid reply in the cost ledger. Google has already billed it, so nothing here may stop it being used."""
    try:
        model = payload.get("model") if isinstance(payload, dict) else None
        if not isinstance(model, str) or not model:
            found = re.search(r"/models/([^/:?]+)", url)
            model = found.group(1) if found else None
        ledger.keep("gemini", {**cost, "model": model, **usage_units(payload, reply), "attempts": attempts})
    except Exception as error:  # noqa: BLE001 - a record is never worth failing a reply that has been paid for
        ledger.record_failed("gemini", error)


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _texts(value: object) -> list[str]:
    """Every text in a request: "text" values and string "content" values, at any depth."""
    if isinstance(value, list):
        return [text for item in value for text in _texts(item)]
    if not isinstance(value, dict):
        return []
    found = []
    for key, item in value.items():
        if key in ("text", "content") and isinstance(item, str):
            found.append(item)
        else:
            found += _texts(item)
    return found


def usage_units(payload: object, reply: dict) -> dict:
    """The tokens a reply used, from its `usage` (OpenAI-compatible) or `usageMetadata` (Gemini's own API). Thinking is
    billed as output, so output is the total less the prompt when the total is given. A reply with no counts (some
    embedding replies) is estimated from the length of the texts sent, at about 4 characters a token."""
    usage = reply.get("usage") if isinstance(reply.get("usage"), dict) else {}
    native = reply.get("usageMetadata") if isinstance(reply.get("usageMetadata"), dict) else {}
    details = usage.get("prompt_tokens_details") if isinstance(usage.get("prompt_tokens_details"), dict) else {}
    prompt = _count(usage.get("prompt_tokens")) or _count(native.get("promptTokenCount"))
    if not prompt:
        characters = sum(len(text) for text in _texts(payload))
        return {"input_tokens": math.ceil(characters / 4), "output_tokens": 0, "cached_tokens": 0, "estimated": True}
    total = _count(usage.get("total_tokens")) or _count(native.get("totalTokenCount"))
    output = total - prompt if total > prompt else (
        _count(usage.get("completion_tokens"))
        or _count(native.get("candidatesTokenCount")) + _count(native.get("thoughtsTokenCount"))
    )  # fmt: skip
    cached = _count(details.get("cached_tokens")) or _count(native.get("cachedContentTokenCount"))
    return {"input_tokens": prompt, "output_tokens": output, "cached_tokens": cached, "estimated": False}


def _message_text(content: object) -> str:
    """OpenAI-compatible content is usually a string, but some servers send a list of {type, text} parts."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") == "text"
        )
    raise TypeError(type(content).__name__)


def strip_reasoning(text: str) -> str:
    """Drop any <think>…</think> reasoning block a model emits before the answer."""
    return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE).strip()


def parse_json_object(text: str) -> dict:
    """Extract the first JSON object from model output, tolerating code fences and surrounding prose."""
    text = strip_reasoning(text)
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise LLMError("The model did not return a JSON object")
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError as error:
        raise LLMError(f"The model returned invalid JSON: {error}") from None
    if not isinstance(value, dict):
        raise LLMError("The model returned JSON that is not an object")
    return value


class GeminiLLM:
    token_headroom = 4096  # Gemini's internal reasoning can use the output budget before any answer text appears
    # Translation needs fluency, not deep reasoning. "low" is the lowest level Gemini 3.x accepts ("minimal" errors);
    # through the OpenAI-compatible endpoint it maps to thinking_level low. No temperature is sent: Google's
    # Gemini 3.8 migration notes say to remove temperature/top_p/top_k.
    extra_payload = {"reasoning_effort": "low"}
    cost: dict | None = None  # set by the caller to record each reply in the cost ledger: its stage, run and recording

    def __init__(self, model: str | None = None, base_url: str | None = None, api_key: str | None = None):
        self.model = model or os.environ.get("VAANI_GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        self.base_url = (base_url or os.environ.get("VAANI_GEMINI_URL") or DEFAULT_GEMINI_URL).rstrip("/")
        self.timeout = 300.0
        # Tries after a failed request: long work waits for Gemini; a person waiting for an answer is told sooner.
        self.retries, self.rate_limit_retries, self.max_wait = 3, RATE_LIMIT_RETRIES, MAX_WAIT_SECONDS
        self._api_key = api_key if api_key is not None else gemini_key()

    def prepare(self) -> None:
        if not self._api_key:
            raise LLMError("Set the GEMINI_API_KEY environment variable to translate and summarize (see the README).")

    @property
    def label(self) -> str:
        return f"gemini:{self.model}"

    def describe(self) -> str:
        return f"Gemini API model {self.model} (transcript text is sent to Google; audio is not)"

    def complete(self, system: str, user: str, *, max_tokens: int = 2048, temperature: float = 0.2) -> Completion:
        """`temperature` is accepted for interface stability but not sent (see the class note)."""
        self.prepare()
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "max_tokens": max_tokens + self.token_headroom,
            "stream": False,
            **self.extra_payload,
        }
        headers = {"Authorization": f"Bearer {self._api_key}"}
        data = _request(
            f"{self.base_url}/chat/completions", payload, headers, self.timeout, self.retries,
            rate_limit_retries=self.rate_limit_retries, max_wait=self.max_wait, cost=self.cost,
        )  # fmt: skip
        try:
            choice = data["choices"][0]
            text = _message_text(choice["message"]["content"])
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"Unexpected response from Gemini: {str(data)[:300]}") from None
        return Completion(strip_reasoning(text), choice.get("finish_reason") == "length")


def gemini_key() -> str:
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or ""


def gemini_available() -> bool:
    return bool(gemini_key())
