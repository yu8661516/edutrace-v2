"""可选的大模型服务封装。

- 配置了 OpenAI 兼容 API（EDUTRACE_LLM_API_KEY / OPENAI_API_KEY 等）时启用真实 LLM。
- 未配置或调用失败时，所有模块自动回退到确定性的规则/模板实现，保证离线可运行、可评测。

环境变量：
  EDUTRACE_LLM_API_KEY / OPENAI_API_KEY / DEEPSEEK_API_KEY / DASHSCOPE_API_KEY
  EDUTRACE_LLM_BASE_URL   默认 https://api.openai.com/v1
  EDUTRACE_LLM_MODEL      默认 gpt-4o-mini
  EDUTRACE_LLM_PROVIDER   auto | heuristic
  EDUTRACE_LLM_TIMEOUT    默认 60 秒
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Optional

import httpx


def _clean_json_text(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_json(text: Optional[str]) -> Any:
    if not text:
        return None
    raw = _clean_json_text(text)
    try:
        return json.loads(raw)
    except Exception:
        pass
    # 尝试截取最外层 JSON 对象/数组
    for start, end in (("{", "}"), ("[", "]")):
        i, j = raw.find(start), raw.rfind(end)
        if i != -1 and j > i:
            try:
                return json.loads(raw[i : j + 1])
            except Exception:
                continue
    return None


class LLMClient:
    def __init__(self) -> None:
        provider = (os.getenv("EDUTRACE_LLM_PROVIDER") or "auto").lower()
        api_key = (
            os.getenv("EDUTRACE_LLM_API_KEY")
            or os.getenv("OPENAI_API_KEY")
            or os.getenv("DEEPSEEK_API_KEY")
            or os.getenv("DASHSCOPE_API_KEY")
            or ""
        ).strip()
        self.api_key = api_key
        self.base_url = (os.getenv("EDUTRACE_LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model = os.getenv("EDUTRACE_LLM_MODEL") or "gpt-4o-mini"
        self.timeout = float(os.getenv("EDUTRACE_LLM_TIMEOUT") or "60")
        self.enabled = provider != "heuristic" and bool(api_key)
        self.last_error: Optional[str] = None
        self.calls = 0
        self.successes = 0
        self.failures = 0

    @property
    def mode(self) -> str:
        return "llm" if self.enabled else "heuristic"

    def status(self) -> dict:
        return {
            "mode": self.mode,
            "enabled": self.enabled,
            "model": self.model if self.enabled else None,
            "base_url": self.base_url if self.enabled else None,
            "note": "未配置大模型 API Key，当前使用离线规则/模板引擎" if not self.enabled else "使用 OpenAI 兼容大模型服务",
            "calls": self.calls,
            "successes": self.successes,
            "failures": self.failures,
            "last_error": self.last_error if self.failures else None,
        }

    def chat(self, system: str, user: str, json_mode: bool = False, temperature: float = 0.2) -> Optional[str]:
        if not self.enabled:
            return None
        body = {
            "model": self.model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        self.calls += 1
        try:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(f"{self.base_url}/chat/completions", headers=headers, json=body)
                resp.raise_for_status()
                data = resp.json()
            text = data["choices"][0]["message"]["content"]
            self.successes += 1
            return text
        except Exception as exc:  # 网络/格式/鉴权失败均安全降级
            self.failures += 1
            self.last_error = f"{type(exc).__name__}: {exc}"
            return None

    def chat_json(self, system: str, user: str, temperature: float = 0.2) -> Any:
        text = self.chat(system, user, json_mode=True, temperature=temperature)
        parsed = _parse_json(text)
        if parsed is None and self.enabled:
            # 某些兼容服务不支持 response_format，重试一次普通模式
            text = self.chat(system, user, json_mode=False, temperature=temperature)
            parsed = _parse_json(text)
        return parsed


_global_client: Optional[LLMClient] = None


def get_llm(refresh: bool = False) -> LLMClient:
    global _global_client
    if _global_client is None or refresh:
        _global_client = LLMClient()
    return _global_client
