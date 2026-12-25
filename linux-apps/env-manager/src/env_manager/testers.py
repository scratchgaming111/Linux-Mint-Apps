"""Built-in API key live testers with automatic provider detection and secret redaction."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any
from urllib.parse import quote

import requests

from .env_io import redact_value

PROVIDER_LABELS: dict[str, str] = {
    "auto": "Auto-detect from key name",
    "github": "GitHub",
    "finnhub": "Finnhub",
    "twelvedata": "Twelve Data",
    "alphavantage": "Alpha Vantage",
    "fmp": "Financial Modeling Prep",
    "polygon": "Polygon.io",
    "tiingo": "Tiingo",
    "marketstack": "Marketstack",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
    "gemini": "Google Gemini",
    "custom": "Custom URL Template",
    "format": "Format / Non-empty Check Only",
}

_NAME_MATCHERS: list[tuple[str, tuple[str, ...]]] = [
    ("github", ("GITHUB_TOKEN", "GH_TOKEN", "GITHUB_PAT", "GH_PAT")),
    ("finnhub", ("FINNHUB",)),
    ("twelvedata", ("TWELVE_DATA", "TWELVEDATA")),
    ("alphavantage", ("ALPHA_VANTAGE", "ALPHAVANTAGE")),
    ("fmp", ("FMP_",)),
    ("polygon", ("POLYGON",)),
    ("tiingo", ("TIINGO",)),
    ("marketstack", ("MARKETSTACK",)),
    ("openai", ("OPENAI",)),
    ("anthropic", ("ANTHROPIC",)),
    ("gemini", ("GEMINI", "GOOGLE_API_KEY", "GOOGLE_GENAI")),
]


@dataclass(frozen=True)
class TestResult:
    """Outcome of testing a single API key or environment variable."""

    key_name: str
    provider: str
    ok: bool
    status_code: int
    latency_ms: int
    message: str


def detect_provider(key_name: str) -> str:
    """Infer API provider from an environment variable name."""
    upper = (key_name or "").strip().upper()
    for provider, tokens in _NAME_MATCHERS:
        for tok in tokens:
            if tok in upper:
                return provider
    return "format"


def _clean_msg(text: str, key: str) -> str:
    return redact_value((text or "").strip().replace("\n", " "), key)[:240]


def _check_json_error(provider: str, data: Any) -> str | None:
    if not isinstance(data, dict):
        return None
    if provider == "finnhub":
        err = data.get("error")
        if err:
            return str(err)
    elif provider == "twelvedata":
        if data.get("status") == "error" or data.get("code") in (400, 401, 403, 429):
            return str(data.get("message") or data.get("status") or "API error")
    elif provider == "alphavantage":
        for field in ("Error Message", "Information", "Note"):
            if data.get(field):
                return str(data[field])
    elif provider == "fmp":
        if data.get("Error Message"):
            return str(data["Error Message"])
    elif provider == "polygon":
        if data.get("status") == "ERROR" and data.get("error"):
            return str(data["error"])
    elif provider == "marketstack":
        err = data.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
    return None


def test_api_key(
    key_name: str,
    key_value: str,
    *,
    provider: str = "auto",
    custom_url: str = "",
    timeout: float = 10.0,
    session: requests.Session | None = None,
) -> TestResult:
    """Test an API key live against its provider endpoint (or format check)."""
    resolved_provider = detect_provider(key_name) if (not provider or provider == "auto") else provider
    val = (key_value or "").strip()
    if not val:
        return TestResult(
            key_name=key_name,
            provider=resolved_provider,
            ok=False,
            status_code=0,
            latency_ms=0,
            message="Value is empty.",
        )

    if resolved_provider == "format":
        if len(val) < 4:
            return TestResult(
                key_name=key_name,
                provider="format",
                ok=False,
                status_code=0,
                latency_ms=0,
                message=f"Value is set but very short ({len(val)} chars).",
            )
        return TestResult(
            key_name=key_name,
            provider="format",
            ok=True,
            status_code=0,
            latency_ms=0,
            message=f"Present and non-empty ({len(val)} chars). Select a provider or Custom URL for a live check.",
        )

    encoded = quote(val, safe="")
    headers: dict[str, str] = {"Accept": "application/json", "User-Agent": "env-manager/1.0.0"}
    url = ""

    if resolved_provider == "github":
        url = "https://api.github.com/user"
        headers["Authorization"] = f"Bearer {val}"
    elif resolved_provider == "finnhub":
        url = f"https://finnhub.io/api/v1/quote?symbol=AAPL&token={encoded}"
    elif resolved_provider == "twelvedata":
        url = f"https://api.twelvedata.com/time_series?symbol=AAPL&interval=1day&outputsize=1&apikey={encoded}"
    elif resolved_provider == "alphavantage":
        url = f"https://www.alphavantage.co/query?function=GLOBAL_QUOTE&symbol=IBM&apikey={encoded}"
    elif resolved_provider == "fmp":
        url = f"https://financialmodelingprep.com/api/v3/quote/AAPL?apikey={encoded}"
    elif resolved_provider == "polygon":
        url = f"https://api.polygon.io/v2/aggs/ticker/AAPL/prev?apiKey={encoded}"
    elif resolved_provider == "tiingo":
        url = f"https://api.tiingo.com/api/test?token={encoded}"
    elif resolved_provider == "marketstack":
        url = f"https://api.marketstack.com/v1/tickers/AAPL?access_key={encoded}"
    elif resolved_provider == "openai":
        url = "https://api.openai.com/v1/models"
        headers["Authorization"] = f"Bearer {val}"
    elif resolved_provider == "anthropic":
        url = "https://api.anthropic.com/v1/models"
        headers["x-api-key"] = val
        headers["anthropic-version"] = "2023-06-01"
    elif resolved_provider == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={encoded}"
    elif resolved_provider == "custom":
        if not custom_url.strip():
            return TestResult(
                key_name=key_name,
                provider="custom",
                ok=False,
                status_code=0,
                latency_ms=0,
                message="Custom URL template is required (use {KEY} placeholder).",
            )
        url = custom_url.strip().replace("{KEY}", encoded)
        headers["Authorization"] = f"Bearer {val}" if "{KEY}" not in custom_url else ""
        if not headers["Authorization"]:
            headers.pop("Authorization", None)
    else:
        return TestResult(
            key_name=key_name,
            provider=resolved_provider,
            ok=False,
            status_code=0,
            latency_ms=0,
            message=f"Unknown provider: {resolved_provider}",
        )

    http = session or requests.Session()
    t0 = time.monotonic()
    try:
        resp = http.get(url, headers=headers, timeout=timeout)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
    except requests.RequestException as exc:
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return TestResult(
            key_name=key_name,
            provider=resolved_provider,
            ok=False,
            status_code=0,
            latency_ms=elapsed_ms,
            message=_clean_msg(f"Network error: {exc}", val),
        )

    status = int(resp.status_code)
    if status >= 400:
        detail = resp.reason or f"HTTP {status}"
        try:
            payload = resp.json()
            if isinstance(payload, dict):
                err_val = payload.get("error") or payload.get("message") or payload.get("detail")
                if isinstance(err_val, dict):
                    detail = str(err_val.get("message") or err_val)
                elif err_val:
                    detail = str(err_val)
        except Exception:
            pass
        return TestResult(
            key_name=key_name,
            provider=resolved_provider,
            ok=False,
            status_code=status,
            latency_ms=elapsed_ms,
            message=_clean_msg(f"HTTP {status}: {detail}", val),
        )

    # Check 200-OK soft errors common on stock APIs
    detail_msg = f"Valid ({PROVIDER_LABELS.get(resolved_provider, resolved_provider)}, HTTP {status})"
    try:
        data = resp.json()
        soft_err = _check_json_error(resolved_provider, data)
        if soft_err:
            return TestResult(
                key_name=key_name,
                provider=resolved_provider,
                ok=False,
                status_code=status,
                latency_ms=elapsed_ms,
                message=_clean_msg(f"Provider rejected key: {soft_err}", val),
            )
        if resolved_provider == "github" and isinstance(data, dict) and data.get("login"):
            detail_msg = f"Valid GitHub token (@{data['login']})"
        elif resolved_provider == "finnhub" and isinstance(data, dict) and "c" in data:
            detail_msg = f"Valid Finnhub key (AAPL quote={data['c']})"
        elif resolved_provider == "tiingo" and isinstance(data, dict) and data.get("message"):
            detail_msg = f"Valid Tiingo key ({data['message']})"
    except Exception:
        pass

    return TestResult(
        key_name=key_name,
        provider=resolved_provider,
        ok=True,
        status_code=status,
        latency_ms=elapsed_ms,
        message=_clean_msg(detail_msg, val),
    )
