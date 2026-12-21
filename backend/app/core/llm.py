from __future__ import annotations

import logging
import time
from typing import Any
from langchain_core.embeddings import Embeddings
from langchain_core.language_models.chat_models import BaseChatModel

from app.core.config import get_settings

logger = logging.getLogger(__name__)

_GEMINI_FALLBACK_MODELS = [
    "gemini-3.6-flash",
    "gemini-3.5-flash",
    "gemini-2.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite",
]
_MODEL_COOLDOWN_UNTIL: dict[str, float] = {}


def is_llm_configured() -> bool:
    """Check whether an LLM API key is configured for the active or fallback provider."""
    settings = get_settings()
    has_gemini = bool(settings.gemini_api_key and not settings.gemini_api_key.startswith("your_"))
    has_nim = bool(settings.nvidia_api_key and not settings.nvidia_api_key.startswith("your_"))
    return has_gemini or has_nim


def _build_gemini_chat(temperature: float, model_name: str | None = None, json_mode: bool = False) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI

    settings = get_settings()
    if not settings.gemini_api_key:
        raise ValueError("GEMINI_API_KEY is not configured in .env")
    extra_kwargs: dict[str, Any] = {}
    if json_mode:
        extra_kwargs["model_kwargs"] = {"response_mime_type": "application/json"}
    return ChatGoogleGenerativeAI(
        model=model_name or settings.gemini_model,
        google_api_key=settings.gemini_api_key,
        temperature=temperature,
        max_retries=0,
        **extra_kwargs,
    )


def _build_nim_chat(temperature: float) -> BaseChatModel:
    from langchain_nvidia_ai_endpoints import ChatNVIDIA

    settings = get_settings()
    if not settings.nvidia_api_key:
        raise ValueError("NVIDIA_API_KEY is not configured in .env")
    return ChatNVIDIA(
        model=settings.nim_model,
        api_key=settings.nvidia_api_key,
        temperature=temperature,
    )


def get_chat_model(temperature: float = 0.1, json_mode: bool = False) -> BaseChatModel:
    """Return configured primary LangChain chat model (respecting active cooldowns)."""
    settings = get_settings()
    if settings.llm_provider.lower() == "nim":
        return _build_nim_chat(temperature)

    now = time.time()
    candidates = [settings.gemini_model] + [m for m in _GEMINI_FALLBACK_MODELS if m != settings.gemini_model]
    for m in candidates:
        if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now:
            return _build_gemini_chat(temperature, model_name=m, json_mode=json_mode)
    if settings.nvidia_api_key and not settings.nvidia_api_key.startswith("your_"):
        return _build_nim_chat(temperature)
    return _build_gemini_chat(temperature, json_mode=json_mode)


def _candidate_chat_models(temperature: float, json_mode: bool = False) -> list[tuple[str, BaseChatModel]]:
    settings = get_settings()
    now = time.time()
    out: list[tuple[str, BaseChatModel]] = []
    if settings.llm_provider.lower() == "nim":
        if settings.nvidia_api_key:
            out.append((settings.nim_model, _build_nim_chat(temperature)))
        if settings.gemini_api_key:
            for m in _GEMINI_FALLBACK_MODELS:
                if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now:
                    out.append((m, _build_gemini_chat(temperature, model_name=m, json_mode=json_mode)))
        return out

    if settings.gemini_api_key and not settings.gemini_api_key.startswith("your_"):
        models = [settings.gemini_model] + [m for m in _GEMINI_FALLBACK_MODELS if m != settings.gemini_model]
        for m in models:
            if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now:
                out.append((m, _build_gemini_chat(temperature, model_name=m, json_mode=json_mode)))
    if settings.nvidia_api_key and not settings.nvidia_api_key.startswith("your_"):
        out.append((settings.nim_model, _build_nim_chat(temperature)))
    return out


def get_embeddings_model() -> Embeddings:
    """Return configured embeddings model (Gemini or NVIDIA NIM)."""
    settings = get_settings()
    provider = settings.llm_provider.lower()

    if provider == "nim":
        from langchain_nvidia_ai_endpoints import NVIDIAEmbeddings

        if not settings.nvidia_api_key:
            raise ValueError("NVIDIA_API_KEY is not configured in .env")
        return NVIDIAEmbeddings(
            model=settings.nim_embedding_model,
            api_key=settings.nvidia_api_key,
        )

    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    if not settings.gemini_api_key:
        raise ValueError("GEMINI_API_KEY is not configured in .env")
    return GoogleGenerativeAIEmbeddings(
        model=settings.gemini_embedding_model,
        google_api_key=settings.gemini_api_key,
    )


def invoke_with_retry(
    llm: Any,
    messages: Any,
    tools: list[Any] | None = None,
    temperature: float = 0.1,
    json_mode: bool = False,
) -> Any:
    """Invoke LLM with fast circuit-breaker rotation across Gemini Flash models and NVIDIA NIM."""
    model_name = getattr(llm, "model", None) or getattr(getattr(llm, "bound", None), "model", None) or ""
    model_key = str(model_name).replace("models/", "")
    now = time.time()
    last_exc: Exception | None = None

    if not model_key or _MODEL_COOLDOWN_UNTIL.get(model_key, 0.0) <= now:
        try:
            return llm.invoke(messages)
        except Exception as exc:
            last_exc = exc
            if model_key:
                _MODEL_COOLDOWN_UNTIL[model_key] = time.time() + 60
            logger.warning("Model '%s' failed (%s); rotating to fallback.", model_key or "primary", str(exc)[:180])
            if "429" in str(exc) or "resource_exhausted" in str(exc).lower() or "quota" in str(exc).lower():
                time.sleep(1.5)

    for cname, candidate in _candidate_chat_models(temperature=temperature, json_mode=json_mode):
        if cname == model_key:
            continue
        try:
            target = candidate.bind_tools(tools) if tools else candidate
            return target.invoke(messages)
        except Exception as exc:
            last_exc = exc
            _MODEL_COOLDOWN_UNTIL[cname] = time.time() + 60
            logger.warning("Fallback model '%s' failed (%s); trying next.", cname, str(exc)[:180])

    if last_exc:
        raise last_exc
    return llm.invoke(messages)


def extract_response_text(resp: Any) -> str:
    """Normalize LangChain AIMessage.content (str or Gemini multimodal block list) to plain text."""
    content = getattr(resp, "content", resp)
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
        return "\n".join(p for p in parts if p).strip()
    return str(content).strip()
