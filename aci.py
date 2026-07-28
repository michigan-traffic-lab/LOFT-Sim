"""Public module-level facade for the Airspace Control Interface (ACI)."""

from loft.integration.aci_api import ACIException, aci as _aci

simulation = _aci.simulation
request = _aci.request
vehicle = _aci.vehicle
corridor = _aci.corridor
junction = _aci.junction
vertiport = _aci.vertiport
environment = _aci.environment


def start(*args, **kwargs):
    return _aci.start(*args, **kwargs)


def simulationStep(*args, **kwargs):
    return _aci.simulationStep(*args, **kwargs)


def close(*args, **kwargs):
    return _aci.close(*args, **kwargs)


__all__ = [
    "ACIException",
    "start",
    "simulationStep",
    "close",
    "simulation",
    "request",
    "vehicle",
    "corridor",
    "junction",
    "vertiport",
    "environment",
]
