import json
import redis.asyncio as redis
from app.core.config import settings

redis_client = redis.from_url(settings.REDIS_URL, decode_responses=True)


async def publish_clinic_alert(clinic_id: str, payload: dict):
    channel = f"pubsub:clinic:{clinic_id}:alerts"
    await redis_client.publish(channel, json.dumps(payload, default=str))
