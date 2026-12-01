"""Общий транспорт структурированных ответов OpenAI."""

from typing import TypeVar

from pydantic import BaseModel, ValidationError

from .model_telemetry import LangfuseTelemetry, Operation, measure_model_call


Output = TypeVar("Output", bound=BaseModel)


def request_structured_output(
    client,
    model: str,
    system_prompt: str,
    payload: str,
    *,
    schema: type[Output],
    operation: Operation,
    telemetry: LangfuseTelemetry | None = None,
) -> Output | None:
    with measure_model_call(telemetry, operation, model, system_prompt) as measurement:
        try:
            completion = client.chat.completions.parse(
                model=model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": payload},
                ],
                response_format=schema,
            )
        except ValidationError:
            measurement.outcome = "invalid_output"
            raise

        usage = getattr(completion, "usage", None)
        for name, field in (
            ("input", "prompt_tokens"),
            ("output", "completion_tokens"),
            ("total", "total_tokens"),
        ):
            value = getattr(usage, field, None)
            if type(value) is int and value >= 0:
                measurement.usage[name] = value

        if not completion.choices:
            measurement.outcome = "invalid_output"
            return None
        message = completion.choices[0].message
        if message.refusal:
            measurement.outcome = "refusal"
            return None
        if message.parsed is None:
            measurement.outcome = "invalid_output"
            return None
        measurement.outcome = "success"
        return message.parsed
