"""Runtime configuration. Everything comes from environment variables (.env supported)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(REPO_ROOT / ".env")
# Hugging Face's Xet transfer stalls on this network; plain HTTP is reliable. Set HF_HUB_OFFLINE=1 at runtime
# (Docker / air-gapped) once the models are in the cache.
os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_OFFLINE", "1")  # runtime never calls the Hub; download with HF_HUB_OFFLINE=0
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    # Apertus (core answering, routing, extraction, judging)
    llm_name: str = field(default_factory=lambda: _env("LLM_NAME", "swiss-ai/Apertus-v1.5-70B"))
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL").rstrip("/"))
    llm_api_key: str = field(default_factory=lambda: _env("LLM_API_KEY"))
    llm_fast_name: str = field(default_factory=lambda: _env("LLM_FAST_NAME", "swiss-ai/Apertus-v1.5-8B"))
    # json_schema | json_object | prompt. Set by the smoke test result; json_schema is the target.
    llm_json_mode: str = field(default_factory=lambda: _env("LLM_JSON_MODE", "json_schema"))
    llm_timeout_s: float = field(default_factory=lambda: float(_env("LLM_TIMEOUT_S", "120")))
    llm_main_timeout_s: float = field(default_factory=lambda: float(_env("LLM_MAIN_TIMEOUT_S", "25")))  # hard cap on 70B calls
    # Optional second Apertus endpoint, tried after 70B and 8B on the main gateway failed. Empty = not configured.
    # It must serve an Apertus model (all answer text is written by Apertus); other model names are refused.
    llm_fallback_base_url: str = field(default_factory=lambda: _env("LLM_FALLBACK_BASE_URL").rstrip("/"))
    llm_fallback_name: str = field(default_factory=lambda: _env("LLM_FALLBACK_NAME") or _env("LLM_NAME", "swiss-ai/Apertus-v1.5-70B"))
    llm_fallback_api_key: str = field(default_factory=lambda: _env("LLM_FALLBACK_API_KEY"))
    # an endpoint that refused the connection is skipped for this long (no retry storm during an outage)
    llm_down_s: float = field(default_factory=lambda: float(_env("LLM_DOWN_S", "30")))
    # offline mode: no LLM calls at all; templates, registry lookups, photo check and safety checks still work
    offline: bool = field(default_factory=lambda: _env("HELIX_OFFLINE", "0") in ("1", "true", "yes"))

    # Vision (defaults to the Apertus endpoint)
    vision_base_url: str = field(default_factory=lambda: (_env("VISION_BASE_URL") or _env("LLM_BASE_URL")).rstrip("/"))
    vision_model: str = field(default_factory=lambda: _env("VISION_MODEL") or _env("LLM_NAME", "swiss-ai/Apertus-v1.5-70B"))
    vision_api_key: str = field(default_factory=lambda: _env("VISION_API_KEY") or _env("LLM_API_KEY"))

    # Voice
    tts_provider: str = field(default_factory=lambda: _env("TTS_PROVIDER", "none").lower())
    elevenlabs_api_key: str = field(default_factory=lambda: _env("ELEVENLABS_API_KEY"))
    elevenlabs_voice_id: str = field(default_factory=lambda: _env("ELEVENLABS_VOICE_ID"))

    # Paths
    data_dir: Path = field(default_factory=lambda: (REPO_ROOT / _env("HELIX_DATA_DIR", "data")).resolve())

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def parsed_dir(self) -> Path:
        return self.data_dir / "parsed"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def registry_path(self) -> Path:
        return self.data_dir / "registry.sqlite"

    @property
    def index_dir(self) -> Path:
        return self.data_dir / "index"

    @property
    def outputs_dir(self) -> Path:
        return REPO_ROOT / "outputs"

    @property
    def practice_dir(self) -> Path:
        return REPO_ROOT / "practice_set"

    def allowed_hosts(self) -> set[str]:
        """Runtime network allow-list: the Apertus gateway, the vision endpoint, and TTS only if enabled."""
        hosts = {urlparse(u).hostname for u in (self.llm_base_url, self.vision_base_url, self.llm_fallback_base_url) if u}
        if self.tts_provider == "elevenlabs":
            hosts.add("api.elevenlabs.io")
        hosts |= {"localhost", "127.0.0.1"}
        return {h for h in hosts if h}


settings = Settings()


def assert_host_allowed(url: str) -> None:
    host = urlparse(url).hostname
    if host not in settings.allowed_hosts():
        raise PermissionError(f"Host {host!r} is not on the runtime allow-list {sorted(settings.allowed_hosts())}")
