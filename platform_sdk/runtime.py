from __future__ import annotations

import importlib
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .base import BaseComponent, ComponentContext, new_component_context
from .broker import LocalMockManager, PlatformClient, PlatformTransportSettings, get_local_mock_manager
from .config import AppConfig, ComponentDefinition, load_app_config


@dataclass(slots=True)
class RuntimeComponent:
    definition: ComponentDefinition
    instance: BaseComponent


class RuntimeLoader:
    def __init__(
        self,
        *,
        node_id: str,
        tenant_id: str,
        state_root: str | None = None,
        mock_manager: LocalMockManager | None = None,
    ) -> None:
        self._node_id = node_id
        self._tenant_id = tenant_id
        self._state_root = state_root
        self._mock_manager = mock_manager or get_local_mock_manager()

    def extract_artifact(self, artifact_path: str | Path, target_dir: str | Path) -> Path:
        source = Path(artifact_path)
        destination = Path(target_dir)
        destination.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(source, "r") as archive:
            archive.extractall(destination)
        config_candidates = list(destination.rglob("config.yaml"))
        if not config_candidates:
            raise FileNotFoundError("config.yaml not found in artifact")
        if len(config_candidates) == 1:
            return config_candidates[0].parent
        direct = destination / "config.yaml"
        if direct.exists():
            return direct.parent
        raise RuntimeError("Multiple config.yaml files found; unable to determine app root")

    def load_app(self, config_path: str | Path) -> AppConfig:
        return load_app_config(config_path)

    def instantiate_component(
        self,
        *,
        app_config: AppConfig,
        definition: ComponentDefinition,
    ) -> BaseComponent:
        module_name, _, class_name = definition.class_path.rpartition(".")
        if not module_name or not class_name:
            raise ValueError(f"Invalid class path: {definition.class_path}")
        module = importlib.import_module(module_name)
        class_obj = getattr(module, class_name)
        if not issubclass(class_obj, BaseComponent):
            raise TypeError(f"{definition.class_path} must extend BaseComponent")
        context = new_component_context(
            tenant_id=self._tenant_id,
            node_id=self._node_id,
            component_id=definition.component_id,
            component_kind=definition.kind,
            app_config=app_config.raw,
            component_config=definition.settings,
            state_root=self._state_root,
        )
        broker = PlatformClient(
            PlatformTransportSettings(
                mode=app_config.broker_mode,
                tenant_id=self._tenant_id,
                app_id=app_config.app_id,
                bootstrap_servers=str(app_config.kafka.get("bootstrap_servers", "localhost:9092")),
                request_topic=str(app_config.raw.get("messaging", {}).get("request_topic", "platform.requests")),
                response_topic=str(app_config.raw.get("messaging", {}).get("response_topic", "platform.responses")),
                trace_topic=str(app_config.raw.get("messaging", {}).get("trace_topic", "platform.trace")),
            ),
            node_id=self._node_id,
            mock_manager=self._mock_manager,
        )
        return class_obj(context=context, broker=broker, mock_manager=self._mock_manager)

    def add_app_root(self, app_root: str | Path) -> None:
        path = str(Path(app_root))
        if path not in sys.path:
            sys.path.insert(0, path)
