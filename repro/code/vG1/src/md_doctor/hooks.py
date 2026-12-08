"""The hooks the harness loads by arm name: md_doctor.hooks:get_hook("B2" | "D1" | "D2")."""
from __future__ import annotations


def get_hook(name: str):
    if name == "B2":
        from .b2 import GenericRecheck

        return GenericRecheck()
    if name == "D1":
        from .d1 import MDDoctorFixed

        return MDDoctorFixed()
    if name == "D2":
        raise NotImplementedError("arm D2 (adaptive check selection) is not built yet; it follows D1's dev measurement")
    raise ValueError(f"no hook for arm {name!r}")


def b2():
    """For `--arm B1 --hook md_doctor.hooks:b2` while developing."""
    return get_hook("B2")


def d1():
    """For `--arm B1 --hook md_doctor.hooks:d1` while developing."""
    return get_hook("D1")
