"""AI assistant configuration + OpenAI-compatible LLM client shared by chat, narration and guidance.

Configuration precedence: config/assistant.yaml < environment (LLM_BASE_URL, LLM_MODEL) < admin
overrides stored in the database (Settings → Assistant). The API key only ever comes from the
environment; it is never persisted and never returned by the API.
"""

from __future__ import annotations

import logging
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from .config import AppSettings, load_assistant_config


logger = logging.getLogger(__name__)
SETTINGS_KEY = "assistant"

# Editable fields and their validation: (type, min, max)
EDITABLE: dict[str, tuple[type, float | None, float | None]] = {
    "enabled": (bool, None, None),
    "base_url": (str, None, None),
    "model": (str, None, None),
    "api_key_required": (bool, None, None),
    "temperature": (float, 0.0, 2.0),
    "max_tokens": (int, 16, 8192),
    "timeout_s": (float, 1.0, 120.0),
    "history_turns": (int, 0, 50),
    "citation_mode": (str, None, None),
    "system_prompt": (str, None, None),
    "narrator_prompt": (str, None, None),
}
BUILTIN_DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
    "model": "gemini-3.5-flash-lite",
    "api_key_required": True,
    "temperature": 0.1,
    "max_tokens": 400,
    "timeout_s": 20.0,
    "history_turns": 6,
    "citation_mode": "lenient",
    "system_prompt": "You are a risk investigation assistant. Answer only from the evidence provided and cite IDs.",
    "narrator_prompt": "Summarize only the facts below in 2 sentences, citing only Allowed IDs.",
}


class ConfigError(ValueError):
    pass


def validate_overrides(patch: dict[str, Any]) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for key, value in patch.items():
        if key not in EDITABLE:
            raise ConfigError(f"Unknown assistant setting '{key}'.")
        typ, lo, hi = EDITABLE[key]
        try:
            if typ is bool:
                if not isinstance(value, bool):
                    raise TypeError
                v: Any = value
            elif typ is int:
                v = int(value)
            elif typ is float:
                v = float(value)
            else:
                v = str(value).strip()
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"'{key}' must be a {typ.__name__}.") from exc
        if lo is not None and v < lo or hi is not None and v > hi:
            raise ConfigError(f"'{key}' must be between {lo} and {hi}.")
        if key == "base_url":
            parsed = urlparse(v)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                raise ConfigError("'base_url' must be an http(s) URL, e.g. https://api.openai.com/v1.")
            v = v.rstrip("/")
        if key == "model" and not v:
            raise ConfigError("'model' cannot be empty.")
        if key == "citation_mode" and v not in {"strict", "lenient"}:
            raise ConfigError("'citation_mode' must be 'strict' or 'lenient'.")
        if key in {"system_prompt", "narrator_prompt"} and len(v) > 8000:
            raise ConfigError(f"'{key}' is limited to 8000 characters.")
        clean[key] = v
    return clean


class AssistantService:
    """Resolves the effective assistant configuration and talks to the LLM endpoint."""

    def __init__(self, settings: AppSettings, db: Any | None = None) -> None:
        self.settings = settings
        self.db = db
        self.last_error: str | None = None

    # ---- configuration ----------------------------------------------------------------------
    def defaults(self) -> dict[str, Any]:
        cfg = dict(BUILTIN_DEFAULTS)
        cfg.update({k: v for k, v in load_assistant_config(self.settings.config_dir / "assistant.yaml").items() if k in EDITABLE})
        if self.settings.llm_base_url:
            cfg["base_url"] = self.settings.llm_base_url
        if self.settings.llm_model:
            cfg["model"] = self.settings.llm_model
        return cfg

    def overrides(self) -> dict[str, Any]:
        if self.db is None:
            return {}
        try:
            return self.db.get_setting(SETTINGS_KEY) or {}
        except Exception:  # database unavailable: fall back to file/env defaults
            logger.exception("Could not read assistant overrides")
            return {}

    def effective(self) -> dict[str, Any]:
        cfg = self.defaults()
        cfg.update({k: v for k, v in self.overrides().items() if k in EDITABLE})
        return cfg

    def public_view(self) -> dict[str, Any]:
        cfg = self.effective()
        return {
            "config": cfg,
            "overridden": sorted(self.overrides().keys()),
            "api_key_configured": bool(self.settings.llm_api_key),
            "llm_available": self.llm_available(cfg),
            "mode": "llm" if self.llm_available(cfg) else "deterministic",
            "last_error": self.last_error,
        }

    def update(self, patch: dict[str, Any], updated_by: str | None) -> dict[str, Any]:
        if self.db is None:
            raise ConfigError("Saving assistant settings needs the database.")
        merged = {**self.overrides(), **validate_overrides(patch)}
        self.db.put_setting(SETTINGS_KEY, merged, updated_by=updated_by)
        return self.public_view()

    def reset(self) -> dict[str, Any]:
        if self.db is not None:
            self.db.delete_setting(SETTINGS_KEY)
        return self.public_view()

    def llm_available(self, cfg: dict[str, Any] | None = None) -> bool:
        cfg = cfg or self.effective()
        if not cfg.get("enabled"):
            return False
        if cfg.get("api_key_required", True) and not self.settings.llm_api_key:
            return False
        return bool(cfg.get("base_url") and cfg.get("model"))

    # ---- completion -------------------------------------------------------------------------
    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        system: str | None = None,
        max_tokens: int | None = None,
        cfg: dict[str, Any] | None = None,
    ) -> str | None:
        """Return the model's reply, or None when no model is configured/reachable (callers fall back)."""
        cfg = cfg or self.effective()
        if not self.llm_available(cfg):
            return None
        payload_msgs = ([{"role": "system", "content": system}] if system else []) + messages
        headers = {"Content-Type": "application/json"}
        if self.settings.llm_api_key:
            headers["Authorization"] = f"Bearer {self.settings.llm_api_key}"
        payload = {
            "model": cfg["model"],
            "messages": payload_msgs,
            "temperature": float(cfg.get("temperature", 0.1)),
            "max_tokens": int(max_tokens or cfg.get("max_tokens", 400)),
        }
        url = str(cfg["base_url"]).rstrip("/") + "/chat/completions"
        try:
            with httpx.Client(timeout=float(cfg.get("timeout_s", 20))) as client:
                resp = client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
            self.last_error = None
            return str(content or "").strip() or None
        except Exception as exc:  # network, auth, schema: never break the analyst flow
            self.last_error = f"{type(exc).__name__}: {str(exc)[:200]}"
            logger.warning("LLM call failed: %s", self.last_error)
            return None

    def test_connection(self) -> dict[str, Any]:
        cfg = self.effective()
        if not self.llm_available(cfg):
            reason = (
                "Assistant is disabled."
                if not cfg.get("enabled")
                else "No API key configured (set LLM_API_KEY in the environment)."
                if cfg.get("api_key_required", True) and not self.settings.llm_api_key
                else "Base URL or model missing."
            )
            return {"ok": False, "mode": "deterministic", "message": reason}
        started = time.perf_counter()
        reply = self.complete([{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=8, cfg=cfg)
        ms = int((time.perf_counter() - started) * 1000)
        if reply is None:
            return {"ok": False, "mode": "deterministic", "message": self.last_error or "No reply.", "latency_ms": ms}
        return {"ok": True, "mode": "llm", "message": f"Model replied: {reply[:60]}", "latency_ms": ms, "model": cfg["model"]}
