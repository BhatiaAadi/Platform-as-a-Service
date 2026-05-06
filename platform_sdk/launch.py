"""How the platform starts components: derived from ``class_path`` only.

Application YAML must not contain shell commands or ``python -m`` lines.
The runtime derives the importable module from ``package.module.ClassName``.
"""

from __future__ import annotations


def module_name_from_class_path(class_path: str) -> str:
    """Return the dotted module path for ``package.sub.Class`` → ``package.sub``."""
    if "." not in class_path:
        raise ValueError(f"Invalid class_path (expected 'module.Class'): {class_path!r}")
    module_name, _, class_name = class_path.rpartition(".")
    if not module_name or not class_name:
        raise ValueError(f"Invalid class_path: {class_path!r}")
    return module_name


def argv_run_module_from_class_path(class_path: str, *, python_executable: str = "python") -> list[str]:
    """Argv list the platform uses to start a component as ``python -m <module>``.

    The module is inferred from ``class_path``; the app never declares this in YAML.
    """
    mod = module_name_from_class_path(class_path)
    return [python_executable, "-m", mod]
