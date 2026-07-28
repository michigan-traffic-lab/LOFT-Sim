"""Vehicle execution layer.

The vehicle side of the two-layer simulation core: per-vehicle estimation
(ego state and surrounding-traffic awareness), control (motion intent,
guidance, performance envelope filtering), and true-state dynamics
propagation.

Module map:

- :mod:`loft.vehicle.awareness` — surrounding-traffic awareness channels
  (onboard sensing, communication, infrastructure surveillance) and fusion.
- :mod:`loft.estimation` — noisy ego-state estimator.
- :mod:`loft.guidance` — motion intent and guidance.
- :mod:`loft.performance` — performance envelope filter and energy model.
- :mod:`loft.dynamics` — true-state propagation.
- :mod:`loft.core.agent` — the vehicle agent composing these modules
  (kept at its historical import path for compatibility).
"""

from .awareness import TrafficAwareness

__all__ = ["TrafficAwareness"]
