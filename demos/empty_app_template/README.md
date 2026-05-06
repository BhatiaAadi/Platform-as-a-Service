# Demo artefact layout (empty template)

This folder is the **minimal** shape of a deployable zip. The full InboxPilot sample under `App/` adds business logic by subclassing `platform_sdk` base types only—no command lines in YAML, no A2A stubs in the artefact.

## Layout

```
your_app/
  config.yaml          # app + platform + messaging + components (class_path only)
  requirements.txt
  your_pkg/
    __init__.py
    service.py         # class YourService(BaseService): ...
```

## `config.yaml` rules

- Declare each component with `kind` and `class_path` only (plus optional `expose_http`, `route`, `settings`).
- Do **not** put `instances` here—set replica counts in the **Deploy** API (`instances` map), which the master persists as `instances.yaml` then `pod.yaml`.
- Do **not** put `command` or `python -m`—the platform derives the runnable module from `class_path` when it needs a process entrypoint (`platform_sdk.launch`).

## From template → InboxPilot

Compare this tree with `../App/`: the latter adds agents, tools, and an orchestrator graph while keeping the same config rules.

## Install SDK for local tests

```bash
pip install -e ".[dev]"
# or from repo root:
pip install -e .
```

Use `platform.broker: local_mock` in `config.yaml` to run unit flows without Kafka or the control plane.
