from __future__ import annotations

import asyncio
import json
import time

from openai import AsyncOpenAI
from pydantic import ValidationError

from app.config import Settings
from app.modules.intelligence.providers.base import (
    IntelligenceProvider,
    ProviderError,
    ProviderResult,
    ProviderSchemaError,
    VerificationProviderResult,
)
from app.modules.intelligence.schemas import ComplaintPrediction, VerificationResult


class SahabatAIProvider(IntelligenceProvider):
    provider_name = "sahabat_ai"

    def __init__(self, settings: Settings):
        self.settings = settings
        self.model_id = settings.llm_model_id
        self.model_version = settings.llm_model_version
        self.quantization = settings.llm_quantization
        self._client = AsyncOpenAI(api_key="local-runtime", base_url=settings.llm_base_url)
        self._prompt = settings.prompt_path.read_text(encoding="utf-8")
        self._verifier_prompt = settings.verifier_prompt_path.read_text(encoding="utf-8")
        self._semaphore = asyncio.Semaphore(1)

    async def analyze(self, text: str) -> ProviderResult:
        prediction, raw_response, latency = await self._structured_completion(
            system_prompt=self._prompt,
            user_content=f"Komentar:\n{text}",
            schema=ComplaintPrediction,
            schema_name="complaint_prediction",
            max_tokens=self.settings.llm_max_tokens,
        )
        return ProviderResult(prediction, raw_response, latency)

    async def verify(self, text: str, prediction: ComplaintPrediction) -> VerificationProviderResult:
        draft = json.dumps(prediction.model_dump(), ensure_ascii=False)
        verification, raw_response, latency = await self._structured_completion(
            system_prompt=self._verifier_prompt,
            user_content=f"Komentar sumber:\n{text}\n\nDraft yang diperiksa:\n{draft}",
            schema=VerificationResult,
            schema_name="complaint_verification",
            max_tokens=min(260, self.settings.llm_max_tokens),
        )
        return VerificationProviderResult(verification, raw_response, latency)

    async def _structured_completion(
        self,
        *,
        system_prompt: str,
        user_content: str,
        schema,
        schema_name: str,
        max_tokens: int,
    ):
        started = time.perf_counter()
        raw_response: str | None = None
        last_error: Exception | None = None
        for attempt in range(self.settings.llm_max_retries + 1):
            try:
                async with self._semaphore:
                    response = await asyncio.wait_for(
                        self._client.chat.completions.create(
                            model=self.model_id,
                            messages=[
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_content},
                            ],
                            response_format={
                                "type": "json_schema",
                                "json_schema": {
                                    "name": schema_name,
                                    "strict": True,
                                    "schema": schema.model_json_schema(),
                                },
                            },
                            temperature=self.settings.llm_temperature,
                            max_tokens=max_tokens,
                        ),
                        timeout=self.settings.llm_timeout_seconds,
                    )
                raw_response = response.choices[0].message.content or ""
                try:
                    parsed = json.loads(raw_response)
                    value = schema.model_validate(parsed)
                except (json.JSONDecodeError, ValidationError) as exc:
                    latency = int((time.perf_counter() - started) * 1000)
                    raise ProviderSchemaError("Sahabat-AI output failed strict schema validation", raw_response=raw_response, latency_ms=latency) from exc
                return value, raw_response, int((time.perf_counter() - started) * 1000)
            except ProviderSchemaError:
                raise
            except Exception as exc:
                last_error = exc
                if attempt < self.settings.llm_max_retries:
                    await asyncio.sleep(min(2 ** attempt, 4))
        latency = int((time.perf_counter() - started) * 1000)
        raise ProviderError(f"Sahabat-AI request failed: {type(last_error).__name__}", raw_response=raw_response, latency_ms=latency) from last_error

    async def health_check(self) -> bool:
        try:
            models = await asyncio.wait_for(self._client.models.list(), timeout=min(10, self.settings.llm_timeout_seconds))
            return any(item.id == self.model_id for item in models.data)
        except Exception:
            return False
