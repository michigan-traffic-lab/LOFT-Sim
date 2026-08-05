"""Root-level shim for :mod:`loft.aci`, for use from a source checkout.

The public module is ``loft.aci`` and that is what the documentation shows:

    from loft import aci

This file exists so that ``import aci`` keeps working when you are sitting in
a clone of the repository, which is how every ``example/`` script and the
documentation harness run. It is deliberately NOT packaged -- a wheel exposes
``loft.aci`` only, because a top-level ``aci`` module would squat a very
generic name in every environment that installs LOFT-Sim.
"""

from loft.aci import *  # noqa: F401,F403
from loft.aci import ACIException, __all__  # noqa: F401
