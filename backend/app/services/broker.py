from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol

from kafka import KafkaConsumer, KafkaProducer
from kafka.structs import OffsetAndMetadata, TopicPartition

from app.core.config import settings


@dataclass(frozen=True)
class BrokerMessage:
    topic: str
    partition: int
    offset: int
    value: dict[str, Any]
    key: str | None = None


class Broker(Protocol):
    def publish(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None: ...

    def consume(
        self,
        topic: str,
        group_id: str,
        max_messages: int = 20,
        timeout_ms: int = 1000,
    ) -> list[BrokerMessage]: ...

    def ack(self, message: BrokerMessage) -> None: ...

    def close(self) -> None: ...


class InMemoryBroker:
    """Local adapter so the full pipeline works without Docker networking."""

    def __init__(self) -> None:
        self.published: dict[str, list[dict[str, Any]]] = {}
        self._pending: list[BrokerMessage] = []
        self._acked: set[tuple[str, int, int]] = set()
        self._offset = 0

    def publish(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        self.published.setdefault(topic, []).append(payload)
        self._offset += 1
        self._pending.append(BrokerMessage(topic, 0, self._offset, payload, key))

    def consume(
        self,
        topic: str,
        group_id: str,
        max_messages: int = 20,
        timeout_ms: int = 1000,
    ) -> list[BrokerMessage]:
        return [
            message
            for message in self._pending
            if message.topic == topic
            and (message.topic, message.partition, message.offset) not in self._acked
        ][:max_messages]

    def ack(self, message: BrokerMessage) -> None:
        self._acked.add((message.topic, message.partition, message.offset))

    def close(self) -> None:
        return None


class KafkaBroker:
    """Kafka adapter for local Redpanda or Aiven with SASL."""

    def __init__(self) -> None:
        servers = [server.strip() for server in settings.kafka_bootstrap_servers.split(",") if server.strip()]
        protocol = settings.kafka_security_protocol.upper()

        auth: dict[str, Any] = {}
        if protocol in {"SASL_SSL", "SASL_PLAINTEXT"}:
            auth = {
                "sasl_mechanism": settings.kafka_sasl_mechanism,
                "sasl_plain_username": settings.kafka_sasl_username,
                "sasl_plain_password": settings.kafka_sasl_password,
            }

        self._producer = KafkaProducer(
            bootstrap_servers=servers,
            security_protocol=protocol,
            acks="all",
            retries=3,
            request_timeout_ms=10000,
            key_serializer=lambda key: key.encode("utf-8") if key else None,
            value_serializer=lambda value: json.dumps(value, default=str).encode("utf-8"),
            **auth,
        )

        self._consumer = KafkaConsumer(
            bootstrap_servers=servers,
            group_id=settings.kafka_consumer_group,
            security_protocol=protocol,
            auto_offset_reset="earliest",
            enable_auto_commit=False,
            value_deserializer=lambda value: json.loads(value.decode("utf-8")) if value else {},
            **auth,
        )
        self._subscribed_topic: str | None = None

    def publish(self, topic: str, payload: dict[str, Any], key: str | None = None) -> None:
        future = self._producer.send(topic, key=key, value=payload)
        future.get(timeout=10)

    def consume(
        self,
        topic: str,
        group_id: str,
        max_messages: int = 20,
        timeout_ms: int = 1000,
    ) -> list[BrokerMessage]:
        if self._subscribed_topic != topic:
            self._consumer.subscribe([topic])
            self._subscribed_topic = topic

        records = self._consumer.poll(timeout_ms=timeout_ms, max_records=max_messages)
        messages: list[BrokerMessage] = []
        for partitions in records.values():
            for record in partitions:
                messages.append(
                    BrokerMessage(
                        topic=record.topic,
                        partition=record.partition,
                        offset=record.offset,
                        value=record.value,
                        key=record.key.decode("utf-8") if record.key else None,
                    )
                )
        return messages

    def ack(self, message: BrokerMessage) -> None:
        partition = TopicPartition(message.topic, message.partition)
        self._consumer.commit({partition: OffsetAndMetadata(message.offset + 1, "")})

    def close(self) -> None:
        self._producer.close()
        self._consumer.close()


def build_broker() -> Broker:
    kind = settings.event_broker.lower()
    if kind == "memory":
        return InMemoryBroker()
    if kind == "kafka":
        return KafkaBroker()
    raise ValueError(f"Unknown EVENT_BROKER value: {settings.event_broker}")
