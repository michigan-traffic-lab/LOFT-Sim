"""Import-time harness for executing examples and documentation blocks.

Importing this module is the first line of every generated script that
``tools/run_doc_examples.py`` executes. It does two things and nothing else:

1. Puts the repository root on ``sys.path`` so ``import aci`` resolves whether
   or not the package is installed.
2. Forces every ``aci.start()`` in the executed snippet to run headless. The
   guard is installed on the shared session factory
   (``loft.integration.aci_api.aci``), which is what ``loft.aci.start`` and
   the root ``aci`` shim both delegate to, so ``import aci``,
   ``from loft import aci`` and a direct ``aci_api`` import are all covered.

(2) needs justifying, because it means a block is not executed byte-for-byte
as written. Documentation legitimately shows

    aci.start(config_file="example/scenarios/default/config/simulation_config.xml")

without ``gui=False``, because a reader following the page interactively wants
the viewer. That config declares no ``<runtime>`` element, so ``runtime.gui``
takes its ``True`` default, and the run would download the pinned web-UI
bundle, bind 127.0.0.1:8888 and call ``webbrowser.open`` -- none of which
belongs in CI. Forcing headless changes how the snippet is *displayed*, never
which API it calls: an attribute that no longer exists still raises, a renamed
key still raises, a removed method still raises. That is the drift this
harness exists to catch.
"""

from __future__ import annotations

import os
import sys


REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def _install_headless_guard() -> None:
    # ``loft.aci.start`` and the root ``aci`` shim are thin wrappers around
    # this one session object, so patching its bound ``start`` guards every
    # import spelling the documentation uses.
    from loft.integration.aci_api import aci as session_factory

    real_start = session_factory.start

    def start(*args, **kwargs):
        # Argv form: aci.start(["loft", "-c", "...", "--nogui"])
        if args and isinstance(args[0], (list, tuple)):
            argv = list(args[0])
            if "--nogui" not in argv:
                argv.append("--nogui")
            return real_start(argv, *args[1:], **kwargs)
        # Keyword form: aci.start(config_file="...", gui=...)
        kwargs["gui"] = False
        return real_start(*args, **kwargs)

    session_factory.start = start


_install_headless_guard()
