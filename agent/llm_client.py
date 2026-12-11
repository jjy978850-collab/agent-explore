"""OpenAI 兼容接口的轻量客户端（基于 requests）。

支持主模型（关键词提取）与卡片模型（中文整理）调用，并提供稳健的 JSON 解析。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List

import requests


class LLMError(RuntimeError):
    pass


def _endpoint(model_cfg: Dict[str, Any]) -> str:
    base = (model_cfg.get("api_base") or "").rstrip("/")
    if not base:
        raise LLMError("缺少 api_base 配置")
    return f"{base}/chat/completions"


def chat(
    messages: List[Dict[str, str]],
    model_cfg: Dict[str, Any],
    json_mode: bool = False,
    max_retries: int = 2,
) -> str:
    """调用 Chat Completions，返回文本内容。"""
    api_key = model_cfg.get("api_key") or ""
    if not api_key or api_key.startswith("YOUR_"):
        raise LLMError("未配置有效的 api_key")

    payload: Dict[str, Any] = {
        "model": model_cfg.get("model", "gpt-4o-mini"),
        "messages": messages,
        "temperature": 0.3,
    }
    if json_mode:
        # 兼容支持 response_format 的服务；不支持的服务会忽略或报错，外层捕获
        payload["response_format"] = {"type": "json_object"}

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    timeout = model_cfg.get("timeout", 60)

    last_err: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            resp = requests.post(
                _endpoint(model_cfg),
                headers=headers,
                json=payload,
                timeout=timeout,
            )
            if resp.status_code == 429 or resp.status_code >= 500:
                raise LLMError(f"HTTP {resp.status_code}: {resp.text[:200]}")
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return content.strip()
        except (requests.RequestException, KeyError, ValueError) as e:
            last_err = e
            if attempt < max_retries:
                time.sleep(2 * (attempt + 1))
                continue
            break
    raise LLMError(f"LLM 调用失败: {last_err}")


def _extract_json(text: str) -> Any:
    """从模型输出中稳健提取 JSON（兼容 ```json 代码块、前后多余文本）。"""
    if not text:
        raise LLMError("模型返回为空")
    # 去掉代码围栏
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    candidate = fenced.group(1) if fenced else text
    candidate = candidate.strip()

    # 尝试直接解析
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass

    # 提取第一个 { ... } 或 [ ... ]
    for open_ch, close_ch in (("[", "]"), ("{", "}")):
        start = candidate.find(open_ch)
        end = candidate.rfind(close_ch)
        if start != -1 and end != -1 and end > start:
            snippet = candidate[start : end + 1]
            try:
                return json.loads(snippet)
            except json.JSONDecodeError:
                continue
    raise LLMError(f"无法解析模型返回的 JSON: {text[:200]}")


def chat_json(
    messages: List[Dict[str, str]],
    model_cfg: Dict[str, Any],
    max_retries: int = 2,
) -> Any:
    """调用并解析为 JSON 对象。"""
    text = chat(messages, model_cfg, json_mode=True, max_retries=max_retries)
    return _extract_json(text)
