"""Map stable metric IDs to their layer entry points."""
from importlib import import_module

REGISTRY = {"l1_constraints": "l1.metric", "l2_fidelity": "l2.metric"}


def load_metric(name: str):
    return import_module(REGISTRY[name]).metric
