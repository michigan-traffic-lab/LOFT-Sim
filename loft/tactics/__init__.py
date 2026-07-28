"""Airspace-unit local tactical rules.

Each module encapsulates the longitudinal control logic for one type of
airspace unit. All tactics implement the :class:`AirspaceUnitTactic`
interface so the guidance layer can compose them into raw motion intent before
performance-aware reference filtering.

Available tactics
-----------------
:class:`CorridorTactic`
    Newell car-following for standard cruise corridors.
:class:`IntersectionTactic`
    FCFS conflict control with stop-line queuing for access-controlled nodes.
:class:`VertiportTactic`
    Local following within derived departure/arrival terminal zones.
"""

from .base import AirspaceUnitTactic
from .corridor import CorridorTactic
from .intersection import IntersectionTactic
from .vertiport import VertiportTactic

__all__ = [
    "AirspaceUnitTactic",
    "CorridorTactic",
    "IntersectionTactic",
    "VertiportTactic",
]
