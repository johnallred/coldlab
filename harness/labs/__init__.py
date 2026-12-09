"""Labs other than sqs-retry, each as one module the generic runner drives.

sqs-retry predates this package and keeps its own runner in `run.py`, unchanged,
because it has a measured record and a nightly schedule that a refactor could
break. A new lab is a module here with the interface `harness/labrun.py`
documents, plus an entry in `steps.LAB_CONDITIONS`.
"""

from __future__ import annotations

from types import ModuleType

REGISTRY = {"lambda-dynamodb": "harness.labs.lambda_dynamodb"}


def get(lab: str) -> ModuleType | None:
    import importlib

    name = REGISTRY.get(lab)
    return importlib.import_module(name) if name else None
