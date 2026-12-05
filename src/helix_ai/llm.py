"""OpenAI-compatible chat client for Apertus.

- Retries with exponential backoff on 429/5xx/timeouts.
- Disk cache keyed by sha256(model + messages + params): reruns reproduce exactly (temperature 0).
- chat_json(): structured output via response_format json_schema, with automatic fallback to
  json_object and then to prompt-only JSON if the gateway rejects a mode.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from .config import assert_host_allowed, settings

# Benchmarks set READ_CACHE False to measure real latency. They also set WRITE_CACHE False: the gateway is not
# bit-deterministic at temperature 0, and a benchmark re-sample must not overwrite the answer the eval was scored on
# (that is how dev FS-X02 changed between v9 and v10 without a code change).
READ_CACHE = os.environ.get("LLM_CACHE_READ", "1") != "0"
WRITE_CACHE = True
# measurement scripts (eval/recall.py) set CACHE_ONLY: a cache miss raises instead of calling the gateway
CACHE_ONLY = False

# endpoint → time.monotonic() until which it is considered down (connection refused / DNS failure)
_down_until: dict[str, float] = {}
OFFLINE = settings.offline  # runtime toggle (api: POST /api/offline)

_JSON_MODES = ("json_schema", "json_object", "prompt")
_json_mode_lock = threading.Lock()
_json_mode = settings.llm_json_mode if settings.llm_json_mode in _JSON_MODES else "json_schema"

_client: httpx.Client | None = None


class LLMError(RuntimeError):
    def __init__(self, msg: str, status: int | None = None, body: str = ""):
        super().__init__(msg)
        self.status = status
        self.body = body


class LLMTimeout(LLMError):
    """The call's hard deadline passed (pipeline falls back to the fast model)."""


class LLMUnavailable(LLMError):
    """Offline mode, or the endpoint refused the connection recently: fail fast, the pipeline moves on."""


LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "host.docker.internal"}


def is_local(base_url: str) -> bool:
    from urllib.parse import urlparse
    return (urlparse(base_url).hostname or "") in LOCAL_HOSTS


def endpoint_down(base_url: str) -> bool:
    return _down_until.get(base_url.rstrip("/"), 0.0) > time.monotonic()


def mark_down(base_url: str) -> None:
    _down_until[base_url.rstrip("/")] = time.monotonic() + settings.llm_down_s


@dataclass
class ChatResult:
    text: str
    model: str
    latency_s: float
    cached: bool
    usage: dict = field(default_factory=dict)
    logprobs: Any = None
    finish_reason: str | None = None
    raw: dict = field(default_factory=dict)


def _http() -> httpx.Client:
    global _client
    if _client is None:
        _client = httpx.Client(timeout=settings.llm_timeout_s, limits=httpx.Limits(max_connections=16))
    return _client


def _cache_path(key: str) -> Path:
    return settings.cache_dir / "llm" / key[:2] / f"{key}.json"


def cache_key(model: str, messages: list, params: dict) -> str:
    blob = json.dumps({"model": model, "messages": messages, "params": params}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


_THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def _clean_text(text: str) -> str:
    return _THINK_RE.sub("", text or "").strip()


def chat(
    messages: list[dict],
    model: str | None = None,
    *,
    temperature: float = 0.0,
    max_tokens: int = 1024,
    response_format: dict | None = None,
    logprobs: bool = False,
    top_logprobs: int | None = None,
    extra_body: dict | None = None,
    use_cache: bool = True,
    base_url: str | None = None,
    api_key: str | None = None,
    retries: int = 4,
    deadline: float | None = None,
) -> ChatResult:
    """deadline: absolute time.monotonic() after which the call is abandoned (LLMTimeout), retries included."""
    model = model or settings.llm_name
    base_url = (base_url or settings.llm_base_url).rstrip("/")
    api_key = api_key if api_key is not None else settings.llm_api_key
    if not base_url:
        raise LLMError("LLM_BASE_URL is not set (copy .env.example to .env and fill it in)")
    assert_host_allowed(base_url)

    params: dict[str, Any] = {"temperature": temperature, "max_tokens": max_tokens}
    if response_format:
        params["response_format"] = response_format
    if logprobs:
        params["logprobs"] = True
        if top_logprobs:
            params["top_logprobs"] = top_logprobs
    if extra_body:
        params.update(extra_body)

    key = cache_key(model, messages, params)
    path = _cache_path(key)
    if OFFLINE and not is_local(base_url):  # offline: no remote calls, not even cached answers (matches an outage);
        raise LLMUnavailable("offline mode: remote LLM calls are disabled")  # an on-device endpoint keeps working
    if use_cache and READ_CACHE and path.exists():
        d = json.loads(path.read_text(encoding="utf-8"))
        return ChatResult(text=d["text"], model=model, latency_s=0.0, cached=True, usage=d.get("usage", {}),
                          logprobs=d.get("logprobs"), finish_reason=d.get("finish_reason"), raw=d.get("raw", {}))

    if CACHE_ONLY:
        raise LLMUnavailable("cache-only mode: no cached response")
    if endpoint_down(base_url):
        raise LLMUnavailable(f"endpoint marked down after a connection failure ({model})")
    payload = {"model": model, "messages": messages, **params}
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    delay = 1.0
    last_err: Exception | None = None
    for attempt in range(retries):
        t0 = time.perf_counter()
        timeout = settings.llm_timeout_s
        if deadline is not None:
            timeout = min(timeout, deadline - time.monotonic())
            if timeout <= 0.2:
                raise LLMTimeout(f"deadline passed before attempt {attempt + 1} ({model})")
        try:
            r = _http().post(f"{base_url}/chat/completions", json=payload, headers=headers, timeout=timeout)
        except httpx.TimeoutException as e:
            if deadline is not None and time.monotonic() >= deadline - 0.2:
                raise LLMTimeout(f"hard timeout ({model}): {e!r}") from e
            last_err = LLMError(f"transport error: {e!r}")
        except (httpx.ConnectError, httpx.UnsupportedProtocol) as e:  # nothing listens there: no retries
            mark_down(base_url)
            raise LLMUnavailable(f"cannot connect to the LLM endpoint ({model}): {e!r}") from e
        except httpx.TransportError as e:
            last_err = LLMError(f"transport error: {e!r}")
        else:
            latency = time.perf_counter() - t0
            if r.status_code == 200:
                d = r.json()
                choice = (d.get("choices") or [{}])[0]
                msg = choice.get("message") or {}
                text = _clean_text(msg.get("content") or "")
                res = ChatResult(text=text, model=d.get("model", model), latency_s=latency, cached=False,
                                 usage=d.get("usage") or {}, logprobs=choice.get("logprobs"),
                                 finish_reason=choice.get("finish_reason"), raw=d)
                if use_cache and WRITE_CACHE:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(json.dumps({"text": res.text, "usage": res.usage, "logprobs": res.logprobs,
                                                "finish_reason": res.finish_reason, "raw": d}, ensure_ascii=False), encoding="utf-8")
                return res
            body = r.text[:2000]
            if r.status_code in (429, 500, 502, 503, 504):
                last_err = LLMError(f"HTTP {r.status_code}", r.status_code, body)
            else:
                raise LLMError(f"HTTP {r.status_code}: {body}", r.status_code, body)
        if attempt < retries - 1:
            if deadline is not None and time.monotonic() + delay >= deadline:
                raise LLMTimeout(f"deadline would pass during retry backoff ({model})") from last_err
            time.sleep(delay)
            delay = min(delay * 2, 16)
    raise last_err or LLMError("unknown LLM failure")


# ---------------------------------------------------------------- JSON output

def extract_json(text: str) -> Any:
    """Parse the first JSON object/array in text (tolerates ```json fences and leading prose)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    start = min([i for i in (t.find("{"), t.find("[")) if i >= 0], default=-1)
    if start < 0:
        raise ValueError(f"no JSON found in: {text[:200]!r}")
    opener = t[start]
    closer = "}" if opener == "{" else "]"
    depth, in_str, esc = 0, False, False
    for i in range(start, len(t)):
        c = t[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                return json.loads(t[start:i + 1])
    raise ValueError(f"unbalanced JSON in: {text[:200]!r}")


def _schema_instruction(schema: dict) -> str:
    return ("Respond with a single JSON object only, no prose, matching this JSON schema:\n"
            + json.dumps(schema, ensure_ascii=False))


def get_json_mode() -> str:
    return _json_mode


def set_json_mode(mode: str) -> None:
    global _json_mode
    if mode not in _JSON_MODES:
        raise ValueError(mode)
    with _json_mode_lock:
        _json_mode = mode


def chat_json(messages: list[dict], schema: dict, *, name: str = "output", model: str | None = None,
              **kw) -> tuple[Any, ChatResult]:
    """Structured output. Returns (parsed_json, ChatResult). Falls back json_schema → json_object → prompt."""
    global _json_mode
    modes = list(_JSON_MODES[_JSON_MODES.index(_json_mode):])
    last: Exception | None = None
    for mode in modes:
        msgs = [dict(m) for m in messages]
        rf = None
        if mode == "json_schema":
            rf = {"type": "json_schema", "json_schema": {"name": name, "schema": schema, "strict": True}}
        else:
            instr = _schema_instruction(schema)
            if msgs and msgs[0]["role"] == "system":
                msgs[0]["content"] = f"{msgs[0]['content']}\n\n{instr}"
            else:
                msgs.insert(0, {"role": "system", "content": instr})
            if mode == "json_object":
                rf = {"type": "json_object"}
        try:
            res = chat(msgs, model, response_format=rf, **kw)
        except LLMError as e:
            # 400/422: the gateway doesn't support this response_format, so downgrade permanently.
            if e.status in (400, 422) and mode != "prompt":
                set_json_mode(modes[modes.index(mode) + 1])
                last = e
                continue
            raise
        try:
            return extract_json(res.text), res
        except (ValueError, json.JSONDecodeError) as e:
            last = e
            # One retry without cache in the same mode is pointless at temp 0; fall to next mode.
            if mode == "prompt":
                break
    raise LLMError(f"could not obtain JSON output: {last!r}")


def list_models(base_url: str | None = None, api_key: str | None = None) -> list[str]:
    base_url = (base_url or settings.llm_base_url).rstrip("/")
    api_key = api_key if api_key is not None else settings.llm_api_key
    assert_host_allowed(base_url)
    r = _http().get(f"{base_url}/models", headers={"Authorization": f"Bearer {api_key}"} if api_key else {})
    r.raise_for_status()
    return [m.get("id") for m in r.json().get("data", [])]
