"""HTTP-адаптер напоминаний для синтетического стенда backend."""

from ipaddress import ip_address
from uuid import UUID

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from .reminders import PushDeliveryError


class PushAcknowledgement(BaseModel):
    model_config = ConfigDict(strict=True)

    accepted: bool
    idempotency_key: str


class HttpPushSender:
    def __init__(self, *, endpoint: str, token: str, client: httpx.Client):
        url = httpx.URL(endpoint)
        try:
            is_loopback = ip_address(url.host).is_loopback
        except ValueError:
            is_loopback = url.host == "localhost"
        if not url.host or url.userinfo or url.fragment or (
            url.scheme != "https" and not (url.scheme == "http" and is_loopback)
        ):
            raise ValueError("Укажите HTTPS-адрес пуш-адаптера либо локальный HTTP для теста.")
        if not token or not token.isascii() or any(char.isspace() for char in token):
            raise ValueError("Для HTTP-пушей задайте CARDIOFLOW_PUSH_TOKEN.")
        self._url = url
        self._token = token
        self._client = client

    def send(self, *, patient_id: UUID, message: str, idempotency_key: str) -> None:
        try:
            response = self._client.post(
                self._url,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Idempotency-Key": idempotency_key,
                },
                json={"synthetic": True, "patient_id": str(patient_id), "message": message},
                timeout=3.0,
                follow_redirects=False,
            )
            response.raise_for_status()
            ack = PushAcknowledgement.model_validate_json(response.content)
        except (httpx.HTTPError, ValidationError):
            raise PushDeliveryError("Канал напоминаний не подтвердил приём.") from None
        if not ack.accepted or ack.idempotency_key != idempotency_key:
            raise PushDeliveryError("Подтверждение не соответствует отправленному напоминанию.")
