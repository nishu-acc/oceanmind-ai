"""Replaceable LLM provider layer. The Copilot never *needs* an LLM: tool results are always computed
from the database; the LLM (if configured) only rephrases them under a strict grounding prompt."""
import httpx
from . import config

SYSTEM = ("You are the OceanMind AI Copilot. Answer ONLY from the TOOL_RESULTS JSON provided. Never invent measurements, "
          "anomaly IDs, profile IDs, dates or sources. Say 'potential anomaly' (never 'marine heatwave' or 'emergency'). "
          "Distinguish observed values, calculated values and forecasts. Mention uncertainty/limitations. If the results are "
          "empty or insufficient, say so. Be concise; cite anomaly/profile IDs exactly as given.")


class LLMError(Exception):
    pass


def complete(user_prompt: str) -> str:
    p = config.LLM_PROVIDER
    if p in ("", "none") or not config.LLM_API_KEY:
        raise LLMError("no provider configured")
    try:
        with httpx.Client(timeout=40) as c:
            if p == "anthropic":
                r = c.post("https://api.anthropic.com/v1/messages",
                           headers={"x-api-key": config.LLM_API_KEY, "anthropic-version": "2023-06-01"},
                           json={"model": config.LLM_MODEL, "max_tokens": 700, "system": SYSTEM,
                                 "messages": [{"role": "user", "content": user_prompt}]})
                r.raise_for_status()
                return "".join(b.get("text", "") for b in r.json()["content"])
            if p == "openai":
                r = c.post(f"{config.LLM_BASE_URL.rstrip('/')}/chat/completions",
                           headers={"Authorization": f"Bearer {config.LLM_API_KEY}"},
                           json={"model": config.LLM_MODEL, "max_tokens": 700,
                                 "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_prompt}]})
                r.raise_for_status()
                return r.json()["choices"][0]["message"]["content"]
    except httpx.HTTPError as e:
        raise LLMError(str(e))
    raise LLMError(f"unknown provider {p}")
