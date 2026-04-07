"""Canonical Kafka message envelope — InboxPilot protocol v1.

Every message flowing through the system uses KafkaEnvelope as its wire
format.  msg_type discriminates between requests, replies, service
registrations, log events, and trace events.

Topics used:
    inboxpilot.requests.<service>  — RPC requests routed to a specific service
    inboxpilot.replies             — RPC replies (matched via correlation_id)
    inboxpilot.registry            — service registration broadcasts
    inboxpilot.logs                — structured log records
    inboxpilot.trace               — workflow trace events
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

# ── Topic constants ────────────────────────────────────────────────────────────

TOPIC_REQUESTS = "inboxpilot.requests"
TOPIC_REPLIES  = "inboxpilot.replies"
TOPIC_REGISTRY = "inboxpilot.registry"
TOPIC_LOGS     = "inboxpilot.logs"
TOPIC_TRACE    = "inboxpilot.trace"

# ── Message type ───────────────────────────────────────────────────────────────

MessageType = Literal["request", "reply", "register", "log", "trace"]

# ── Envelope ──────────────────────────────────────────────────────────────────


class KafkaEnvelope(BaseModel):
    """Single wire format for all InboxPilot Kafka messages (protocol v1).

    Fields
    ------
    version        Protocol version, currently "1".
    msg_id         Unique message identifier (hex UUID without dashes).
    msg_type       Discriminator: "request" | "reply" | "register" | "log" | "trace".
    source         Name of the service that produced this message.
    destination    Target service name ("" for broadcasts such as registry/log/trace).
    correlation_id For reply messages: the msg_id of the originating request.
    payload        Arbitrary JSON-serialisable data specific to msg_type.
    timestamp      ISO-8601 UTC timestamp set by the producer.
    """

    version: str = "1"
    msg_id: str = Field(default_factory=lambda: uuid.uuid4().hex)
    msg_type: MessageType
    source: str
    destination: str = ""
    correlation_id: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    timestamp: str = Field(
        default_factory=lambda: datetime.now(tz=timezone.utc).isoformat()
    )
