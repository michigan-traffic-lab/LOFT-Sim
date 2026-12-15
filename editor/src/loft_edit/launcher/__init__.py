"""Opening the editor: the desktop control panel and the isolated JOSM profile.

- :mod:`loft_edit.launcher.entry`        ``loft-edit-launch`` / ``python -m
  loft_edit.launcher.entry``, the one entry point every shell wrapper execs
- :mod:`loft_edit.launcher.desktop`      the Tk project launcher
- :mod:`loft_edit.launcher.josm`         builds the JOSM profile under
  ``runtime/`` and starts JOSM with the LOFT-Edit plugin
- :mod:`loft_edit.launcher.python_envs`  interpreter discovery and selection
- :mod:`loft_edit.launcher.plugin_build` thin wrapper over
  ``plugin/build_plugin.py``
"""
