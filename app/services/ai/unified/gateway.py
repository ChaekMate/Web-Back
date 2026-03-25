from __future__ import annotations

import json
import os
import re
import time
import ast
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from dotenv import load_dotenv
except Exception:  # pragma: no cover - optional dependency fallback
    load_dotenv = None

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:  # pragma: no cover - optional dependency fallback
    genai = None
    genai_types = None

try:
    import anthropic
except Exception:  # pragma: no cover - optional dependency fallback
    anthropic = None

try:
    from openai import OpenAI
except Exception:  # pragma: no cover - optional dependency fallback
    OpenAI = None


DEFAULT_TASK_PROVIDER = {
    "recommend": "gemini",
    "compare": "claude",
    "discuss": "claude",
    "curator": "gemini",
    "chat": "claude",
}


def _load_env_fallback() -> None:
    if load_dotenv is None:
        return
    candidates = [
        Path.cwd() / ".env",
        Path(__file__).resolve().parents[4] / ".env",
    ]
    for env_path in candidates:
        try:
            if env_path.exists():
                load_dotenv(dotenv_path=env_path, override=False)
        except Exception:
            continue


def get_task_provider_map() -> Dict[str, str]:
    routing = dict(DEFAULT_TASK_PROVIDER)
    for task in list(routing.keys()):
        provider = os.getenv(f"CHAEKMATE_AI_{task.upper()}_PROVIDER", "").strip().lower()
        if provider in {"gemini", "claude", "openai"}:
            routing[task] = provider
    return routing


def get_task_model_name(task: str, provider: str) -> str:
    env_key = f"CHAEKMATE_AI_{task.upper()}_MODEL"
    override = os.getenv(env_key, "").strip()
    if override:
        return override

    provider_env_key = f"CHAEKMATE_AI_{provider.upper()}_MODEL"
    provider_override = os.getenv(provider_env_key, "").strip()
    if provider_override:
        return provider_override

    # 하위 호환: gemini 전역 모델 키
    if provider == "gemini":
        legacy_gemini_model = os.getenv("CHAEKMATE_AI_MODEL", "").strip()
        if legacy_gemini_model:
            return legacy_gemini_model

    defaults = {
        "gemini": {
            "recommend": "gemini-2.5-flash",
            "compare": "gemini-2.5-flash",
            "discuss": "gemini-2.5-flash",
            "curator": "gemini-2.5-flash-lite",
            "chat": "gemini-2.5-flash",
        },
        "claude": {
            "recommend": "claude-3-5-haiku-latest",
            "compare": "claude-3-5-haiku-latest",
            "discuss": "claude-3-5-haiku-latest",
            "curator": "claude-3-5-haiku-latest",
            "chat": "claude-3-5-haiku-latest",
        },
        "openai": {
            "recommend": "gpt-4.1-mini",
            "compare": "gpt-4.1-mini",
            "discuss": "gpt-4.1-mini",
            "curator": "gpt-4.1-mini",
            "chat": "gpt-4.1-mini",
        },
    }
    provider_defaults = defaults.get(provider, {})
    return provider_defaults.get(task, provider_defaults.get("recommend", ""))


class BaseJsonGateway:
    provider = "base"

    def __init__(
        self,
        model_name: str,
        max_retries: int = 2,
        timeout_seconds: int = 20,
    ) -> None:
        self.model_name = model_name
        self.max_retries = max_retries
        self.timeout_seconds = timeout_seconds
        self.enabled = False
        self.last_error_code = "not_initialized"
        self.last_error_message = ""
        self.last_web_search_used = False
        self.last_web_search_references: List[str] = []

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_rule: str,
        temperature: float = 0.3,
        max_output_tokens: int = 700,
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
    ) -> Optional[Dict[str, Any]]:
        raise NotImplementedError

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_output_tokens: int = 700,
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
    ) -> Optional[str]:
        return None

    def _reset_last_error(self) -> None:
        self.last_error_code = ""
        self.last_error_message = ""
        self.last_web_search_used = False
        self.last_web_search_references = []

    def _set_last_error(self, code: str, message: str = "") -> None:
        self.last_error_code = code
        self.last_error_message = message[:500] if message else ""

    @staticmethod
    def classify_exception(exc: Exception) -> str:
        message = str(exc).lower()
        if any(token in message for token in ["api key", "authentication", "unauthorized", "forbidden", "invalid x-api-key"]):
            return "auth_error"
        if any(token in message for token in ["rate limit", "429", "quota", "resource exhausted"]):
            return "rate_limited"
        if any(token in message for token in ["timeout", "timed out", "deadline exceeded"]):
            return "timeout"
        if any(token in message for token in ["connection", "dns", "network", "unreachable", "temporarily unavailable"]):
            return "network_error"
        if any(token in message for token in ["model", "not found", "unsupported"]):
            return "model_error"
        return "provider_error"

    @staticmethod
    def parse_json(raw_text: str) -> Optional[Dict[str, Any]]:
        if not raw_text:
            return None

        cleaned = raw_text.strip()
        cleaned = re.sub(r"^```json\s*", "", cleaned)
        cleaned = re.sub(r"^```\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)

        try:
            value = json.loads(cleaned)
            if isinstance(value, dict):
                return value
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value[0]
            return None
        except json.JSONDecodeError:
            pass

        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            return None

        try:
            value = json.loads(cleaned[start : end + 1])
            if isinstance(value, dict):
                return value
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value[0]
            return None
        except json.JSONDecodeError:
            pass

        # best-effort: single quote/object literal 형태 복구
        candidate = cleaned[start : end + 1] if start >= 0 and end > start else cleaned
        candidate = candidate.strip()
        if candidate:
            pythonish = re.sub(r"\btrue\b", "True", candidate, flags=re.IGNORECASE)
            pythonish = re.sub(r"\bfalse\b", "False", pythonish, flags=re.IGNORECASE)
            pythonish = re.sub(r"\bnull\b", "None", pythonish, flags=re.IGNORECASE)
            try:
                value = ast.literal_eval(pythonish)
                if isinstance(value, dict):
                    return value
                if isinstance(value, list) and value and isinstance(value[0], dict):
                    return value[0]
            except Exception:
                return None
        return None

    @staticmethod
    def normalize_reference_entry(title: str, url: str) -> str:
        title_text = (title or "").strip()
        url_text = (url or "").strip()
        if title_text and url_text:
            return f"{title_text} ({url_text})"
        if url_text:
            return url_text
        return title_text

    @classmethod
    def merge_references_into_payload(cls, payload: Dict[str, Any], extra_references: List[str]) -> Dict[str, Any]:
        if not isinstance(payload, dict):
            return payload

        existing_raw = payload.get("references")
        existing: List[str] = []
        if isinstance(existing_raw, list):
            existing = [str(item).strip() for item in existing_raw if str(item).strip()]
        elif isinstance(existing_raw, str) and existing_raw.strip():
            existing = [existing_raw.strip()]

        merged: List[str] = []
        seen = set()
        for item in existing + (extra_references or []):
            text = str(item or "").strip()
            if not text:
                continue
            key = text.lower()
            if key in seen:
                continue
            seen.add(key)
            merged.append(text)

        payload["references"] = merged[:8]
        return payload


class GeminiGateway(BaseJsonGateway):
    provider = "gemini"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        max_retries: int = 2,
        timeout_seconds: int = 20,
    ) -> None:
        _load_env_fallback()
        super().__init__(
            model_name=model_name or os.getenv("CHAEKMATE_AI_MODEL", "models/gemini-2.5-flash"),
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")
        self.enabled = bool(self.api_key and genai is not None and genai_types is not None)
        self.client = genai.Client(api_key=self.api_key) if self.enabled else None

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_rule: str,
        temperature: float = 0.3,
        max_output_tokens: int = 700,
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
    ) -> Optional[Dict[str, Any]]:
        self._reset_last_error()
        if not self.enabled or not self.client or genai_types is None:
            self._set_last_error("gateway_disabled", "Gemini gateway is disabled")
            return None

        prompt = (
            f"[SYSTEM]\n{system_prompt}\n\n"
            f"[OUTPUT_RULE]\n{json_rule}\n\n"
            f"[USER]\n{user_prompt}\n"
        )

        model_candidates = [
            self.model_name,
            self.model_name.replace("models/", "") if self.model_name.startswith("models/") else f"models/{self.model_name}",
            "gemini-2.5-flash",
            "models/gemini-2.5-flash",
        ]
        deduped_models = []
        for candidate in model_candidates:
            if not candidate:
                continue
            if candidate in deduped_models:
                continue
            deduped_models.append(candidate)

        for model_name in deduped_models:
            for attempt in range(self.max_retries + 1):
                try:
                    response = self.client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=genai_types.GenerateContentConfig(
                            temperature=temperature,
                            max_output_tokens=max_output_tokens,
                            response_mime_type="application/json",
                        ),
                    )
                    parsed = self.parse_json((response.text or "").strip())
                    if parsed is not None:
                        self.model_name = model_name
                        self._set_last_error("")
                        return parsed
                    self._set_last_error("invalid_json_response", "Gemini response was not valid JSON")
                except Exception as exc:
                    self._set_last_error(self.classify_exception(exc), str(exc))
                    if self.last_error_code == "model_error":
                        break

                if attempt < self.max_retries:
                    time.sleep(0.6 * (attempt + 1))

        return None


class ClaudeGateway(BaseJsonGateway):
    provider = "claude"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        max_retries: int = 2,
        timeout_seconds: int = 20,
    ) -> None:
        _load_env_fallback()
        super().__init__(
            model_name=model_name or os.getenv("CHAEKMATE_AI_CLAUDE_MODEL", "claude-3-5-haiku-20241022"),
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        self.enabled = bool(self.api_key and anthropic is not None)
        self.client = None
        if self.enabled:
            try:
                self.client = anthropic.Anthropic(api_key=self.api_key)
            except Exception:
                # anthropic/httpx 버전 충돌 등 초기화 실패 시 안전하게 비활성화
                self.enabled = False
                self.client = None

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_rule: str,
        temperature: float = 0.3,
        max_output_tokens: int = 700,
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
    ) -> Optional[Dict[str, Any]]:
        self._reset_last_error()
        if not self.enabled or not self.client:
            self._set_last_error("gateway_disabled", "Claude gateway is disabled")
            return None

        prompt = (
            f"{user_prompt}\n\n"
            f"[OUTPUT_RULE]\n{json_rule}\n"
            "반드시 JSON 객체만 출력하세요."
        )
        if use_web_search:
            prompt += (
                "\n\n[WEB_SEARCH]\n"
                "가능하면 웹검색 도구를 사용하고, references에는 실제 웹 출처(제목+URL)를 포함하세요."
            )

        should_use_web_search = bool(use_web_search)
        search_limit = max(1, min(int(web_search_max_uses or 1), 5))
        web_search_tool_types = ["web_search_20260209", "web_search_20250305"]
        tool_type_index = 0
        model_candidates = [
            self.model_name,
            "claude-3-5-haiku-latest",
            "claude-3-5-haiku-20241022",
            "claude-3-haiku-20240307",
        ]
        deduped_models = []
        for candidate in model_candidates:
            if not candidate:
                continue
            if candidate in deduped_models:
                continue
            deduped_models.append(candidate)

        for model_name in deduped_models:
            for attempt in range(self.max_retries + 1):
                try:
                    request_kwargs = {
                        "model": model_name,
                        "max_tokens": max_output_tokens,
                        "temperature": temperature,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": prompt}],
                    }
                    if should_use_web_search:
                        request_kwargs["tools"] = [
                            {
                                "type": web_search_tool_types[tool_type_index],
                                "name": "web_search",
                                "max_uses": search_limit,
                            }
                        ]
                        request_kwargs["tool_choice"] = {"type": "auto"}

                    response = self.client.messages.create(**request_kwargs)
                    text_parts = []
                    web_refs: List[str] = []
                    for block in (response.content or []):
                        block_type = str(getattr(block, "type", "") or "")
                        if block_type == "web_search_result":
                            title = str(getattr(block, "title", "") or "")
                            url = str(getattr(block, "url", "") or "")
                            entry = self.normalize_reference_entry(title, url)
                            if entry:
                                web_refs.append(entry)
                        elif block_type == "web_search_tool_result":
                            block_content = getattr(block, "content", None)
                            if isinstance(block_content, (list, tuple)):
                                for item in block_content:
                                    item_type = str(getattr(item, "type", "") or "")
                                    if item_type != "web_search_result":
                                        continue
                                    title = str(getattr(item, "title", "") or "")
                                    url = str(getattr(item, "url", "") or "")
                                    entry = self.normalize_reference_entry(title, url)
                                    if entry:
                                        web_refs.append(entry)
                        maybe_text = getattr(block, "text", None)
                        if maybe_text:
                            text_parts.append(maybe_text)

                    deduped_refs: List[str] = []
                    seen_refs = set()
                    for ref in web_refs:
                        key = ref.lower()
                        if key in seen_refs:
                            continue
                        seen_refs.add(key)
                        deduped_refs.append(ref)
                    self.last_web_search_references = deduped_refs[:8]
                    self.last_web_search_used = bool(self.last_web_search_references)

                    parsed = self.parse_json("\n".join(text_parts).strip())
                    if parsed is not None:
                        parsed = self.merge_references_into_payload(parsed, self.last_web_search_references)
                        self.model_name = model_name
                        self._set_last_error("")
                        return parsed
                    self._set_last_error("invalid_json_response", "Claude response was not valid JSON")
                except Exception as exc:
                    self._set_last_error(self.classify_exception(exc), str(exc))
                    tool_issue = should_use_web_search and any(
                        marker in str(exc).lower()
                        for marker in ["tool", "tools", "web_search", "unexpected keyword"]
                    )
                    if tool_issue:
                        if tool_type_index < (len(web_search_tool_types) - 1):
                            tool_type_index += 1
                        else:
                            should_use_web_search = False
                        if attempt < self.max_retries:
                            time.sleep(0.7 * (attempt + 1))
                        continue
                    if self.last_error_code == "model_error":
                        break

                if attempt < self.max_retries:
                    time.sleep(0.7 * (attempt + 1))

        return None

    def generate_text(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.4,
        max_output_tokens: int = 700,
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
    ) -> Optional[str]:
        self._reset_last_error()
        if not self.enabled or not self.client:
            self._set_last_error("gateway_disabled", "Claude gateway is disabled")
            return None

        should_use_web_search = bool(use_web_search)
        search_limit = max(1, min(int(web_search_max_uses or 1), 5))
        web_search_tool_types = ["web_search_20260209", "web_search_20250305"]
        tool_type_index = 0
        model_candidates = [
            self.model_name,
            "claude-3-5-haiku-latest",
            "claude-3-5-haiku-20241022",
            "claude-3-haiku-20240307",
        ]
        deduped_models = []
        for candidate in model_candidates:
            if not candidate:
                continue
            if candidate in deduped_models:
                continue
            deduped_models.append(candidate)

        for model_name in deduped_models:
            for attempt in range(self.max_retries + 1):
                try:
                    request_kwargs = {
                        "model": model_name,
                        "max_tokens": max_output_tokens,
                        "temperature": temperature,
                        "system": system_prompt,
                        "messages": [{"role": "user", "content": user_prompt}],
                    }
                    if should_use_web_search:
                        request_kwargs["tools"] = [
                            {
                                "type": web_search_tool_types[tool_type_index],
                                "name": "web_search",
                                "max_uses": search_limit,
                            }
                        ]
                        request_kwargs["tool_choice"] = {"type": "auto"}

                    response = self.client.messages.create(**request_kwargs)
                    text_parts = []
                    web_refs: List[str] = []
                    for block in (response.content or []):
                        block_type = str(getattr(block, "type", "") or "")
                        if block_type == "web_search_result":
                            title = str(getattr(block, "title", "") or "")
                            url = str(getattr(block, "url", "") or "")
                            entry = self.normalize_reference_entry(title, url)
                            if entry:
                                web_refs.append(entry)
                        elif block_type == "web_search_tool_result":
                            block_content = getattr(block, "content", None)
                            if isinstance(block_content, (list, tuple)):
                                for item in block_content:
                                    item_type = str(getattr(item, "type", "") or "")
                                    if item_type != "web_search_result":
                                        continue
                                    title = str(getattr(item, "title", "") or "")
                                    url = str(getattr(item, "url", "") or "")
                                    entry = self.normalize_reference_entry(title, url)
                                    if entry:
                                        web_refs.append(entry)
                        maybe_text = getattr(block, "text", None)
                        if maybe_text:
                            text_parts.append(maybe_text)

                    deduped_refs: List[str] = []
                    seen_refs = set()
                    for ref in web_refs:
                        key = ref.lower()
                        if key in seen_refs:
                            continue
                        seen_refs.add(key)
                        deduped_refs.append(ref)
                    self.last_web_search_references = deduped_refs[:8]
                    self.last_web_search_used = bool(self.last_web_search_references)

                    combined = "\n".join(text_parts).strip()
                    if combined:
                        self.model_name = model_name
                        self._set_last_error("")
                        return combined
                    self._set_last_error("empty_response", "Claude returned empty text response")
                except Exception as exc:
                    self._set_last_error(self.classify_exception(exc), str(exc))
                    tool_issue = should_use_web_search and any(
                        marker in str(exc).lower()
                        for marker in ["tool", "tools", "web_search", "unexpected keyword"]
                    )
                    if tool_issue:
                        if tool_type_index < (len(web_search_tool_types) - 1):
                            tool_type_index += 1
                        else:
                            should_use_web_search = False
                        if attempt < self.max_retries:
                            time.sleep(0.7 * (attempt + 1))
                        continue
                    if self.last_error_code == "model_error":
                        break

                if attempt < self.max_retries:
                    time.sleep(0.7 * (attempt + 1))

        return None


class OpenAIGateway(BaseJsonGateway):
    provider = "openai"

    def __init__(
        self,
        api_key: Optional[str] = None,
        model_name: Optional[str] = None,
        max_retries: int = 2,
        timeout_seconds: int = 20,
    ) -> None:
        _load_env_fallback()
        super().__init__(
            model_name=model_name or os.getenv("CHAEKMATE_AI_OPENAI_MODEL", "gpt-4.1-mini"),
            max_retries=max_retries,
            timeout_seconds=timeout_seconds,
        )
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.enabled = bool(self.api_key and OpenAI is not None)
        self.client = OpenAI(api_key=self.api_key) if self.enabled else None

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        json_rule: str,
        temperature: float = 0.3,
        max_output_tokens: int = 700,
        use_web_search: bool = False,
        web_search_max_uses: int = 1,
    ) -> Optional[Dict[str, Any]]:
        self._reset_last_error()
        if not self.enabled or not self.client:
            self._set_last_error("gateway_disabled", "OpenAI gateway is disabled")
            return None

        messages = [
            {"role": "system", "content": f"{system_prompt}\n{json_rule}"},
            {"role": "user", "content": user_prompt},
        ]

        for attempt in range(self.max_retries + 1):
            try:
                response = self.client.chat.completions.create(
                    model=self.model_name,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_output_tokens,
                    response_format={"type": "json_object"},
                )
                text = (response.choices[0].message.content or "").strip()
                parsed = self.parse_json(text)
                if parsed is not None:
                    self._set_last_error("")
                    return parsed
                self._set_last_error("invalid_json_response", "OpenAI response was not valid JSON")
            except Exception as exc:
                self._set_last_error(self.classify_exception(exc), str(exc))

            if attempt < self.max_retries:
                time.sleep(0.6 * (attempt + 1))

        return None
