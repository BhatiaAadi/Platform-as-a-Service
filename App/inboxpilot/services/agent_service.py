from __future__ import annotations

def main() -> None:
    raise RuntimeError(
        "agent_service.py is deprecated. Agents are loaded dynamically from config.yaml "
        "via platform_sdk base classes."
    )


if __name__ == "__main__":
    main()
