"""Клиент локального OpenAI-совместимого сервера для синтетических Evals."""

from ipaddress import ip_address
from time import perf_counter

import httpx
from pydantic import BaseModel, ValidationError


class LocalModelError(RuntimeError):
    """Локальный сервер не вернул результат по схеме."""


class LocalLLM:
    def __init__(self, client: httpx.Client, base_url: str, model: str):
        url = httpx.URL(base_url)
        try:
            loopback = ip_address(url.host).is_loopback
        except ValueError:
            loopback = False
        if (
            url.scheme != "http" or not loopback or url.path.rstrip("/") != "/v1"
            or url.userinfo or url.query or url.fragment
        ):
            raise ValueError("Укажите локальный URL в формате http://127.0.0.1:порт/v1.")
        self._client, self._model = client, model
        self._url = url.copy_with(path="/v1/chat/completions")
        self.latencies_ms: list[float] = []
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls_with_usage = 0

    def generate(self, prompt: str, payload: str, *, schema: type[BaseModel]) -> str:
        started = perf_counter()
        try:
            response = self._client.post(
                self._url, follow_redirects=False,
                json={
                    "model": self._model,
                    "messages": [{"role": "system", "content": prompt}, {"role": "user", "content": payload}],
                    "response_format": {
                        "type": "json_schema",
                        "json_schema": {"name": schema.__name__, "strict": True, "schema": schema.model_json_schema()},
                    },
                    "temperature": 0,
                    "max_tokens": 384,
                },
            )
            response.raise_for_status()
            document = response.json()
            usage = document.get("usage")
            if isinstance(usage, dict):
                values = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
                if all(type(value) is int and value >= 0 for value in values):
                    self.input_tokens += values[0]
                    self.output_tokens += values[1]
                    self.calls_with_usage += 1
            choice = document["choices"][0]
            message = choice["message"]
            if choice.get("finish_reason") != "stop" or message.get("refusal"):
                raise LocalModelError("Локальная модель не завершила ответ по схеме.")
            return schema.model_validate_json(message["content"]).model_dump_json()
        except (httpx.HTTPError, AttributeError, IndexError, KeyError, TypeError, ValidationError, ValueError):
            raise LocalModelError("Локальная модель не вернула проверяемый структурированный ответ.") from None
        finally:
            self.latencies_ms.append((perf_counter() - started) * 1000)
