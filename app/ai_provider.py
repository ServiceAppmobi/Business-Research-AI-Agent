"""Cheap text-AI provider (Qwen / DeepSeek) with Gemini fallback.

Policy (Pawel, 2026-12-16): Chinese AI is the default for public,
non-personal text tasks (research-report synthesis and company-level
lead qualification from public web snippets) to cut costs. Gemini stays
the fallback here and, elsewhere, for AI Receptionist voice / client
personal data / GDPR-LGPD work. Prompts sent to the Chinese provider
are stripped of e-mail addresses and phone numbers first.

Configuration (environment / .env, see app/config.py):
  QWEN_API_KEY     -> Qwen (Singapore, OpenAI-compatible), tried first
  DEEPSEEK_API_KEY -> DeepSeek (OpenAI-compatible), tried second
  QWEN_BASE_URL / QWEN_MODEL, DEEPSEEK_BASE_URL / DEEPSEEK_MODEL override
  AI_TEXT_PROVIDER = auto (default) | qwen | deepseek | gemini
                     ("gemini" disables the Chinese provider entirely)
With no Chinese key configured, behaviour is exactly as before (Gemini).
"""
from __future__ import annotations

import json
import re
import urllib.request
from typing import Optional, Tuple

from app.config import settings

QWEN_BASE_URL = "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"  # Singapore
DEEPSEEK_BASE_URL = "https://api.deepseek.com"

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# International, grouped (e.g. +55 11 98765-4321, (11) 3456-7890,
# 555-123-4567) and bare long digit runs. Deliberately narrower than
# "any digits" so years, prices and statistics survive sanitising.
_PHONE_RE = re.compile(
    r"(\+\d{1,3}[\s().-]?\(?\d{2,4}\)?[\s().-]\d{3,5}[\s.-]\d{3,5}"
    r"|\(\d{2,4}\)\s?\d{3,5}[\s.-]\d{3,5}"
    r"|\b\d{3}[\s.-]\d{3,4}[\s.-]\d{4}\b"
    r"|\b\d{9,15}\b)"
)


def sanitize_for_chinese_ai(text: str) -> str:
    """Strip e-mail addresses and phone numbers before a Chinese provider."""
    text = _EMAIL_RE.sub("[email]", text or "")
    return _PHONE_RE.sub("[phone]", text)


def chinese_provider() -> Optional[Tuple[str, str, str, str]]:
    """(name, base_url, api_key, model) or None. Qwen first, then DeepSeek."""
    choice = (settings.ai_text_provider or "auto").strip().lower()
    if choice == "gemini":
        return None
    candidates = []
    if choice in ("auto", "qwen") and settings.qwen_api_key.strip():
        candidates.append((
            "qwen",
            (settings.qwen_base_url or QWEN_BASE_URL).rstrip("/"),
            settings.qwen_api_key.strip(),
            (settings.qwen_model or "qwen-flash").strip(),
        ))
    if choice in ("auto", "deepseek") and settings.deepseek_api_key.strip():
        candidates.append((
            "deepseek",
            (settings.deepseek_base_url or DEEPSEEK_BASE_URL).rstrip("/"),
            settings.deepseek_api_key.strip(),
            (settings.deepseek_model or "deepseek-chat").strip(),
        ))
    return candidates[0] if candidates else None


def chinese_chat_json(prompt: str, timeout: float = 120.0) -> Tuple[Optional[str], str, Optional[str]]:
    """Return (json_text, engine, error). Sanitizes the prompt first.

    On any failure json_text is None and the caller falls back to Gemini.
    """
    provider = chinese_provider()
    if not provider:
        return None, "none", "no QWEN_API_KEY/DEEPSEEK_API_KEY configured"
    name, base_url, api_key, model = provider
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": "Return ONLY valid JSON, no markdown fences."},
            {"role": "user", "content": sanitize_for_chinese_ai(prompt)},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = data["choices"][0]["message"]["content"].strip()
        return (text or None), name, (None if text else "empty response")
    except Exception as exc:  # caller falls back to Gemini
        return None, name, f"{type(exc).__name__}: {exc}"
