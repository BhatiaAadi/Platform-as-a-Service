"""InboxPilot Kafka communication layer.

Public surface:
    from kafka.bus      import KafkaBus
    from kafka.rpc      import KafkaRPC, init_rpc, call_agent, call_tool
    from kafka.registry import ServiceRegistry
    from kafka.protocol import KafkaEnvelope, TOPIC_REQUESTS, TOPIC_REPLIES, ...
    from kafka.log_handler import KafkaLogHandler
"""
__all__ = ["bus", "log_handler", "protocol", "registry", "rpc"]
