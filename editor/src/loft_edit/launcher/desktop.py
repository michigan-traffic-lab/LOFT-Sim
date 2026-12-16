#!/usr/bin/env python3
"""The LOFT-Edit project launcher: a small Tk control panel.

Create or choose a project, pick the interpreter the editor runs with, and
open the project in JOSM. Every backend action it runs is
``python -m loft_edit <subcommand>``; opening JOSM is
``python -m loft_edit.launcher.josm``.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
import tkinter.simpledialog as simpledialog
import xml.etree.ElementTree as ET
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from loft_edit.launcher.python_envs import (
    child_env,
    discover_python_environments,
    get_preferred_python,
    inspect_python,
    install_command,
    load_selected_python,
    missing_optional_packages,
    missing_required_packages,
    runnable_path,
    save_selected_python,
    simulator_install_warning,
)
from loft_edit.paths import (
    CONTROL_PANEL_ICON_ICO as APP_ICON_ICO,
    REPO_ROOT,
    SAMPLE_SCENARIO,
    WORKSPACE_DIR,
    repo_display_command,
    repo_display_path,
)
WINDOWS_APP_ID = "edu.loft.loft-edit.control-panel.sharp"

#: UI font stacks in preference order, per platform. The first family the Tk
#: instance actually reports is the one used, so a font that is not installed
#: degrades to the next candidate instead of silently landing on Tk's built-in
#: Helvetica mapping.
#:
#: Windows leads with Segoe UI because that is the font JOSM's default Swing
#: look-and-feel uses there. The launcher and the editor it opens are one
#: application to the user and should not read as two.
_UI_FONT_STACK = {
    "win32": ("Segoe UI", "Tahoma"),
    "darwin": (".AppleSystemUIFont", "SF Pro Text", "Helvetica Neue"),
}
_UI_FONT_STACK_DEFAULT = ("Cantarell", "Ubuntu", "Noto Sans", "DejaVu Sans")

#: Resolved by :func:`configure_fonts` before any widget is built. Always a
#: concrete family name afterwards -- never the empty string, which is the
#: value that caused the bug this function exists to prevent.
UI_FONT_FAMILY = ""

#: Every named font Tk hands out. Configuring the whole set is what makes the
#: second-level windows -- Toplevel dialogs, messagebox, simpledialog,
#: filedialog, the menu bar -- follow along without each one naming a font of
#: its own.
_NAMED_UI_FONTS = (
    "TkDefaultFont",
    "TkTextFont",
    "TkMenuFont",
    "TkHeadingFont",
    "TkCaptionFont",
    "TkSmallCaptionFont",
    "TkIconFont",
    "TkTooltipFont",
)


def _first_available(stack: tuple[str, ...], available: set[str], override: str) -> str:
    if override:
        return override
    for family in stack:
        if family in available:
            return family
    return ""


def configure_fonts(root: tk.Misc) -> None:
    """Point every Tk named font at one UI family.

    This exists because ``font=("", 10)`` does NOT mean "the system font".
    Tk resolves an empty family through its own built-in fallback, while a
    widget that names no font at all inherits ``TkDefaultFont``, which IS the
    system font. A window that mixes the two can therefore render in two
    different typefaces. Setting the named fonts fixes both halves from one
    place and reaches every dialog this window opens.

    ``LOFT_EDIT_UI_FONT`` overrides the per-platform stack, so a font
    preference needs no code edit.

    Deliberately NOT here: the log pane's font. See :meth:`_build_ui`.
    """
    global UI_FONT_FAMILY
    try:
        available = set(tkfont.families(root))
    except tk.TclError:
        available = set()
    UI_FONT_FAMILY = _first_available(
        _UI_FONT_STACK.get(sys.platform, _UI_FONT_STACK_DEFAULT),
        available,
        os.environ.get("LOFT_EDIT_UI_FONT", "").strip(),
    )
    if UI_FONT_FAMILY:
        for name in _NAMED_UI_FONTS:
            try:
                tkfont.nametofont(name, root=root).configure(family=UI_FONT_FAMILY)
            except tk.TclError:
                continue
    # Whatever happened above, leave the name holding a REAL family, so the
    # call sites below can spell a family out and never re-introduce ("", size).
    if not UI_FONT_FAMILY:
        UI_FONT_FAMILY = tkfont.nametofont("TkDefaultFont", root=root).actual("family")


class ProjectLauncher(tk.Tk):
    def __init__(self, *, with_imagery: bool = True) -> None:
        self._set_windows_app_id()
        self._enable_windows_dpi_awareness()
        super().__init__()
        self._ui_scale = self._measure_ui_scale()
        configure_fonts(self)
        self.title("LOFT-Edit Project Launcher")
        self._set_window_icon()
        width = min(self._px(980), self.winfo_screenwidth() - 80)
        height = min(self._px(680), self.winfo_screenheight() - 120)
        self.geometry(f"{width}x{height}")
        self.minsize(min(self._px(840), width), min(self._px(560), height))
        self.queue: queue.Queue[str] = queue.Queue()
        self.scenario = tk.StringVar(value=str(SAMPLE_SCENARIO.resolve()))
        self.python_path = tk.StringVar(value=load_selected_python() or get_preferred_python())
        self.python_status = tk.StringVar(value="Python environment not checked yet")
        self.with_imagery = tk.BooleanVar(value=with_imagery)
        self.python_envs: list[dict[str, str]] = []
        self.status = tk.StringVar(value="Ready")
        self.close_after_josm_launch = False
        self.pending_project_creation: Path | None = None
        self._build_ui()
        self.refresh_python_envs()
        self.after(100, self._drain_queue)

    @staticmethod
    def _set_windows_app_id() -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
        except Exception:
            pass

    @staticmethod
    def _enable_windows_dpi_awareness() -> None:
        """Tell Windows that this process draws at the display's own DPI.

        Without the declaration, on a display scaled above 100% Windows draws
        the window at 96 DPI and enlarges the picture: the text is blurred,
        and the title-bar and taskbar icons are enlarged from the 100% sizes.
        It must run before the first window exists. System awareness is the
        level Tk 8.6 supports: it reads the DPI once, at startup.
        """
        if sys.platform != "win32":
            return
        try:
            import ctypes

            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except (AttributeError, OSError):
                ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

    def _measure_ui_scale(self) -> float:
        """Display scale relative to 96 DPI; 1.0 where Tk scales the UI itself."""
        if sys.platform != "win32":
            return 1.0
        try:
            return max(1.0, round(self.winfo_fpixels("1i")) / 96.0)
        except tk.TclError:
            return 1.0

    def _px(self, pixels: int) -> int:
        """A pixel length of the 100% layout, at the display's scale."""
        return round(pixels * getattr(self, "_ui_scale", 1.0))

    def _set_window_icon(self) -> None:
        try:
            if sys.platform == "win32" and APP_ICON_ICO.exists():
                self.iconbitmap(default=str(APP_ICON_ICO))
                # The top-level window that owns the title bar and the taskbar
                # button exists only once the window is shown.
                self._icon_binding = self.bind("<Map>", self._on_first_map, add="+")
        except tk.TclError:
            pass

    def _on_first_map(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        self.unbind("<Map>", self._icon_binding)
        self._set_windows_window_icons()

    def _set_windows_window_icons(self) -> None:
        """Give the window the icon images of the exact sizes Windows asks for.

        Tk picks an image from the .ico file only when one has exactly the
        system's icon size, and falls back to the first, smallest image
        otherwise. Loading through Windows instead takes the image of the
        requested size, for the title bar and for the taskbar.
        """
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.SendMessageW.restype = ctypes.c_void_p
            user32.SendMessageW.argtypes = [
                wintypes.HWND, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p,
            ]
            image_icon = 1
            lr_loadfromfile = 0x0010
            wm_seticon = 0x0080
            icon_small = 0
            icon_big = 1
            sm_cxicon = 11
            sm_cyicon = 12
            sm_cxsmicon = 49
            sm_cysmicon = 50
            # wm_frame() names the top-level window; winfo_id() is the client
            # area inside it, which has no title bar and no taskbar button.
            hwnd = int(self.wm_frame(), 16)
            ico = str(APP_ICON_ICO)
            big = user32.LoadImageW(
                None,
                ico,
                image_icon,
                user32.GetSystemMetrics(sm_cxicon),
                user32.GetSystemMetrics(sm_cyicon),
                lr_loadfromfile,
            )
            small = user32.LoadImageW(
                None,
                ico,
                image_icon,
                user32.GetSystemMetrics(sm_cxsmicon),
                user32.GetSystemMetrics(sm_cysmicon),
                lr_loadfromfile,
            )
            if small:
                user32.SendMessageW(hwnd, wm_seticon, icon_small, small)
                self._small_hicon = small
            if big:
                user32.SendMessageW(hwnd, wm_seticon, icon_big, big)
                self._big_hicon = big
        except Exception:
            pass

    def _build_ui(self) -> None:
        root = ttk.Frame(self, padding=12)
        root.pack(fill=tk.BOTH, expand=True)
        style = ttk.Style(self)
        style.configure("Primary.TButton", font=(UI_FONT_FAMILY, 10, "bold"), padding=(14, 8))

        ttk.Label(
            root,
            text="LOFT-Edit Project Launcher",
            font=(UI_FONT_FAMILY, 16, "bold"),
        ).pack(fill=tk.X)
        ttk.Label(
            root,
            text=(
                "Create or choose a project, then open it in JOSM for map editing, "
                "visualization, smoothing, and validation."
            ),
            wraplength=self._px(860),
        ).pack(fill=tk.X, pady=(2, 12))

        top = ttk.Frame(root)
        top.pack(fill=tk.X)
        ttk.Label(top, text="Project / Scenario").pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.scenario).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        ttk.Label(
            root,
            text="New projects are created under workspace/. Use Open Existing Project to choose another project folder.",
            wraplength=self._px(860),
        ).pack(fill=tk.X, pady=(4, 0))

        python_frame = ttk.LabelFrame(root, text="Python Environment", padding=10)
        python_frame.pack(fill=tk.X, pady=(10, 8))
        selector_row = ttk.Frame(python_frame)
        selector_row.pack(fill=tk.X)
        ttk.Label(selector_row, text="Interpreter").pack(side=tk.LEFT)
        self.python_combo = ttk.Combobox(selector_row, state="readonly", width=46)
        self.python_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=8)
        self.python_combo.bind("<<ComboboxSelected>>", self.on_python_combo_selected)
        ttk.Button(selector_row, text="Browse", command=self.browse_python).pack(side=tk.LEFT)
        ttk.Button(selector_row, text="Check", command=self.check_python).pack(side=tk.LEFT, padx=(6, 0))
        ttk.Button(selector_row, text="Install Dependencies", command=self.install_python_dependencies).pack(side=tk.LEFT, padx=(6, 0))

        ttk.Label(python_frame, textvariable=self.python_path).pack(fill=tk.X, pady=(6, 0), anchor="w")
        ttk.Label(python_frame, textvariable=self.python_status).pack(fill=tk.X, pady=(2, 0), anchor="w")

        network_actions = ttk.LabelFrame(root, text="Projects", padding=10)
        network_actions.pack(fill=tk.X, pady=(10, 8))
        network_buttons = [
            ("New Project", self.new_project),
            ("Open Existing Project", self.browse_scenario),
            ("Open Project Folder", self.open_scenario_folder),
        ]
        self.add_button_grid(network_actions, network_buttons)

        editor_actions = ttk.LabelFrame(root, text="Open Selected Project", padding=10)
        editor_actions.pack(fill=tk.X, pady=(10, 8))
        ttk.Label(
            editor_actions,
            text=(
                "Ready to edit the selected project? Open it in JOSM to launch "
                "the map editor with LOFT-Sim presets, styles, validation, and workflow tools."
            ),
            wraplength=self._px(760),
        ).grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.open_project_button = ttk.Button(
            editor_actions,
            text="Open Project",
            command=self.open_josm,
            style="Primary.TButton",
        )
        self.open_project_button.grid(row=0, column=1, sticky="ew")
        ttk.Checkbutton(
            editor_actions,
            text="Load Esri satellite imagery",
            variable=self.with_imagery,
        ).grid(row=1, column=0, columnspan=2, sticky="w", pady=(8, 0))
        editor_actions.columnconfigure(0, weight=1)
        editor_actions.columnconfigure(1, weight=0)

        self.log = tk.Text(root, wrap=tk.WORD, height=24)
        self.log.pack(fill=tk.BOTH, expand=True)
        # KEPT AS-IS ON PURPOSE, and it is not the oversight it looks like.
        # Menlo exists only on macOS; elsewhere Tk substitutes, and what it
        # substitutes is a PROPORTIONAL face, so this pane is monospaced on a
        # Mac and not monospaced anywhere else. That was measured, reported,
        # and then chosen: the substituted face is the look this pane is
        # wanted in. Resolving it to a real monospace family per platform was
        # tried and reverted. Do not "fix" it back.
        self.log.configure(font=("Menlo", 12))

        bottom = ttk.Frame(root)
        bottom.pack(fill=tk.X, pady=(8, 0))
        ttk.Label(bottom, textvariable=self.status).pack(side=tk.LEFT)
        ttk.Button(bottom, text="Clear Log", command=lambda: self.log.delete("1.0", tk.END)).pack(side=tk.RIGHT)

    def add_button_grid(self, parent: ttk.Frame, buttons: list[tuple[str, object]]) -> None:
        for index, (label, command) in enumerate(buttons):
            ttk.Button(parent, text=label, command=command).grid(
                row=index // 4, column=index % 4, sticky="ew", padx=4, pady=4)
        for col in range(4):
            parent.columnconfigure(col, weight=1)

    def browse_scenario(self) -> None:
        selected = filedialog.askdirectory(
            title="Open Existing LOFT-Sim Project / Scenario",
            initialdir=str(WORKSPACE_DIR if WORKSPACE_DIR.is_dir() else REPO_ROOT),
        )
        if selected:
            scenario = Path(selected).expanduser().resolve()
            valid, message = self.validate_existing_project(scenario)
            if not valid:
                messagebox.showwarning("Invalid LOFT-Sim Project", message)
                self.status.set("Invalid project folder")
                self.append(f"[project] Rejected invalid project: {repo_display_path(scenario)}")
                self.append(message)
                return
            self.scenario.set(str(scenario))
            self.status.set(f"Selected project: {scenario}")
            self.append(f"[project] Selected existing project: {repo_display_path(scenario)}")

    def scenario_path(self) -> Path:
        return Path(self.scenario.get()).expanduser().resolve()

    def network(self) -> Path:
        return self.scenario_path() / "network" / "airspace_network.osm"

    @staticmethod
    def validate_existing_project(path: Path) -> tuple[bool, str]:
        scenario = Path(path).expanduser().resolve()
        missing: list[str] = []
        if not scenario.exists() or not scenario.is_dir():
            return False, f"Not a folder:\n{scenario}"
        if not (scenario / "scenario.json").is_file():
            missing.append("scenario.json")
        if not (scenario / "network" / "airspace_network.osm").is_file():
            missing.append("network/airspace_network.osm")
        if missing:
            return (
                False,
                "This folder is not a valid LOFT-Edit project.\n\n"
                f"Folder:\n{scenario}\n\n"
                "Missing:\n- " + "\n- ".join(missing),
            )
        return True, ""

    def append(self, text: str) -> None:
        self.log.insert(tk.END, text + ("\n" if not text.endswith("\n") else ""))
        self.log.see(tk.END)

    def run_async(self, args: list[str], title: str | None = None) -> None:
        cmd = [self.python_executable(), "-m", "loft_edit", *args]
        self.run_command_async(cmd, title or args[0])

    def run_command_async(self, cmd: list[str], title: str | None = None) -> None:
        self.append(repo_display_command(cmd))
        self.status.set(title or "Running")
        thread = threading.Thread(target=self._worker, args=(cmd,), daemon=True)
        thread.start()

    @staticmethod
    def _start_logged(cmd: list[str]) -> subprocess.Popen:
        """Start *cmd* from the repository root with its output piped back.

        Every command run here is a Python child (``-m loft_edit``, the JOSM
        launcher, pip). It is told to write UTF-8 and is read as UTF-8, with
        undecodable bytes replaced: a project path outside the ANSI code page
        must neither kill the child after it has done its work nor raise
        inside the read loop and lose the exit code.
        """
        return subprocess.Popen(
            cmd,
            cwd=REPO_ROOT,
            env=child_env(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

    def _worker(self, cmd: list[str]) -> None:
        try:
            process = self._start_logged(cmd)
            assert process.stdout is not None
            for line in process.stdout:
                self.queue.put(line.rstrip())
            code = process.wait()
            self.queue.put(f"[exit {code}]")
        except Exception as exc:  # noqa: BLE001
            self.queue.put(f"[error] {exc}")

    def _drain_queue(self) -> None:
        try:
            while True:
                line = self.queue.get_nowait()
                if line.startswith("[python-status]\t"):
                    self.python_status.set(line.split("\t", 1)[1])
                    continue
                if line == "[launch-josm]":
                    self._launch_josm_now()
                    continue
                self.append(line)
                if self.close_after_josm_launch and line == "Opening LOFT-Edit...":
                    self.close_after_josm_launch = False
                    self.status.set("JOSM started; closing launcher.")
                    self.after(700, self.destroy)
                if line.startswith("[exit "):
                    if self.pending_project_creation is not None:
                        self._finish_project_creation(line)
                    if line != "[exit 0]":
                        self.append("[warning] Command failed. Check the lines above for missing dependencies or launcher errors.")
                    self.status.set("Ready")
        except queue.Empty:
            pass
        self.after(100, self._drain_queue)

    def open_josm(self) -> None:
        if self.pending_project_creation is not None:
            messagebox.showinfo(
                "Project is still being created",
                "Please wait until the new project has finished creating before opening it in JOSM.",
            )
            self.status.set("Creating project; wait for completion")
            return
        # This is the ONLY place the chosen interpreter gets persisted now that
        # the selector row has no `Use` button: opening a project is the moment
        # the choice starts to matter, so that is where it is written to
        # runtime/python_environment.json. Removing this line does not just
        # skip a save -- it makes the Interpreter dropdown decorative.
        self.use_selected_python(silent=True)
        valid, message = self.validate_existing_project(self.scenario_path())
        if not valid:
            messagebox.showwarning("Invalid LOFT-Sim Project", message)
            self.status.set("Invalid project folder")
            self.append(f"[project] Cannot open invalid project: {repo_display_path(self.scenario_path())}")
            self.append(message)
            return
        self.close_after_josm_launch = True
        self._launch_josm_now()

    def _launch_josm_now(self) -> None:
        cmd = [
            self.python_executable(),
            "-m",
            "loft_edit.launcher.josm",
            "--scenario",
            str(self.scenario_path()),
        ]
        if self.with_imagery.get():
            cmd.append("--with-imagery")
        self.run_command_async(cmd, "Opening JOSM")

    def python_executable(self) -> str:
        raw = self.python_path.get().strip()
        if raw and Path(raw).exists():
            return runnable_path(raw)
        return get_preferred_python()

    def refresh_python_envs(self) -> None:
        self.python_envs = discover_python_environments()
        labels = [self.python_label(env) for env in self.python_envs]
        self.python_combo["values"] = labels
        current = self.python_executable()
        selected_index = 0
        for index, env in enumerate(self.python_envs):
            if env["path"] == current:
                selected_index = index
                break
        if labels:
            self.python_combo.current(selected_index)
            self.python_path.set(self.python_envs[selected_index]["path"])
        self.python_status.set(f"Found {len(self.python_envs)} Python environment(s). Click Check to verify dependencies.")

    def python_label(self, env: dict[str, str]) -> str:
        mark = " *" if env.get("selected") == "true" else ""
        return f"{env.get('name', 'python')} [{env.get('source', '')}] - {env.get('path', '')}{mark}"

    def on_python_combo_selected(self, _event=None) -> None:
        index = self.python_combo.current()
        if 0 <= index < len(self.python_envs):
            self.python_path.set(self.python_envs[index]["path"])
            self.python_status.set(
                "Selection changed. It becomes the Editor runtime when you open a project in JOSM."
            )

    def browse_python(self) -> None:
        initial = str(Path(self.python_executable()).parent)
        selected = filedialog.askopenfilename(
            title="Select Python executable",
            initialdir=initial,
            filetypes=[("Python executable", "python*"), ("All files", "*")],
        )
        if selected:
            self.python_path.set(selected)
            self.python_status.set(
                "Custom interpreter selected. It becomes the Editor runtime when you open a project in JOSM."
            )

    def use_selected_python(self, silent: bool = False) -> None:
        try:
            selected = save_selected_python(self.python_executable())
        except Exception as exc:  # noqa: BLE001
            self.python_status.set(f"Could not use selected Python: {exc}")
            if not silent:
                self.append(f"[python] {exc}")
            return
        self.python_path.set(str(selected))
        status = self.describe_python(selected)
        self.python_status.set(status)
        if not silent:
            self.append(f"[python] Editor runtime set to {repo_display_path(selected)}")

    def check_python(self) -> None:
        selected = self.python_executable()
        self.python_status.set("Checking Python environment...")
        thread = threading.Thread(target=self._check_python_worker, args=(selected,), daemon=True)
        thread.start()

    def _check_python_worker(self, selected: str) -> None:
        try:
            info = inspect_python(selected)
            if not info.get("ok"):
                self.queue.put(f"[python] {selected}: {info.get('error', 'check failed')}")
                self.queue.put("[python-status]\tPython check failed. See log.")
                return
            missing = self.missing_dependency_packages(info)
            summary = self.format_python_info(info)
            self.queue.put("[python] " + summary)
            if missing:
                self.queue.put("[python] Missing dependencies: " + ", ".join(missing))
            else:
                self.queue.put("[python] All project dependencies are available.")
            self.queue.put("[python-status]\t" + summary)
        except Exception as exc:  # noqa: BLE001
            self.queue.put(f"[python] {selected}: {exc}")
            self.queue.put("[python-status]\tPython check failed. See log.")

    def install_python_dependencies(self, launch_after: bool = False) -> None:
        selected = self.python_executable()
        # Editable installs of the simulator checkout the import gate binds to
        # (LOFT_SIM_PATH, else the containing repository) and of this editor, so
        # pulling either is immediately visible.
        cmd = install_command(selected)
        warning = simulator_install_warning()
        if warning:
            # Without a checkout, pip resolves loft-sim from the package index
            # unless the interpreter already has it. Say so before running.
            self.append("[warning] " + warning)
            if not messagebox.askokcancel(
                "No LOFT-Sim checkout found",
                warning + "\n\nInstall LOFT-Edit anyway?",
                icon=messagebox.WARNING,
            ):
                self.status.set("Install cancelled")
                return
        self.append(repo_display_command(cmd))
        self.status.set("Installing Python dependencies")
        thread = threading.Thread(target=self._install_worker, args=(cmd, launch_after), daemon=True)
        thread.start()

    def _install_worker(self, cmd: list[str], launch_after: bool) -> None:
        try:
            process = self._start_logged(cmd)
            assert process.stdout is not None
            for line in process.stdout:
                self.queue.put(line.rstrip())
            code = process.wait()
            self.queue.put(f"[exit {code}]")
            if code == 0:
                self.queue.put("[python-status]\tPython dependencies installed.")
                if launch_after:
                    self.queue.put("[launch-josm]")
            else:
                self.queue.put("[python-status]\tDependency installation failed. See log.")
        except Exception as exc:  # noqa: BLE001
            self.queue.put(f"[error] Dependency installation failed: {exc}")
            self.queue.put("[python-status]\tDependency installation failed. See log.")

    def describe_python(self, selected: Path) -> str:
        try:
            info = inspect_python(selected)
        except Exception as exc:  # noqa: BLE001
            return f"Selected {selected}; dependency check failed: {exc}"
        if not info.get("ok"):
            return f"Selected {selected}; dependency check failed"
        return self.format_python_info(info)

    def format_python_info(self, info: dict) -> str:
        missing = self.missing_dependency_packages(info)
        dependency_status = "yes" if not missing else "missing " + ", ".join(missing)
        return (
            f"Python {info.get('version')} at {info.get('executable')} | "
            f"All project dependencies: {dependency_status}"
        )

    @staticmethod
    def missing_dependency_packages(info: dict) -> list[str]:
        missing: list[str] = []
        seen: set[str] = set()
        for name in [*missing_required_packages(info), *missing_optional_packages(info)]:
            if name not in seen:
                missing.append(name)
                seen.add(name)
        return missing

    def new_project(self) -> None:
        scenario = self.choose_new_scenario_path("New Project", "new_project")
        if scenario is None:
            return
        mode = self.choose_project_map_mode()
        if mode is None:
            return
        self._begin_project_creation(scenario)
        if mode == "sample":
            self.append("[scenario] Creating Ann Arbor sample project with background OSM.")
            self.run_async(self.init_scenario_args(scenario, mode), "Creating sample scenario")
        elif mode == "real_osm":
            osm = filedialog.askopenfilename(
                title="Choose background OSM file",
                filetypes=[("OSM files", "*.osm"), ("XML files", "*.xml"), ("All files", "*")],
                parent=self,
            )
            if not osm:
                self._cancel_project_creation()
                return
            bounds_text = self.choose_osm_bounds(osm)
            if bounds_text is None:
                self._cancel_project_creation()
                return
            self.append(f"[scenario] Creating real-world project using background OSM: {repo_display_path(osm)}")
            self.append(f"[scenario] Selected OSM bounds: {bounds_text}")
            self.run_async(
                self.init_scenario_args(scenario, mode, input_osm=osm, bounds_text=bounds_text),
                "Creating real-world scenario",
            )
        else:
            self.append("[scenario] Creating synthetic blank project with a default lat/lon design canvas.")
            self.run_async(self.init_scenario_args(scenario, mode), "Creating synthetic scenario")

    @staticmethod
    def init_scenario_args(scenario: Path, mode: str, *, input_osm: str = "", bounds_text: str = "") -> list[str]:
        """The ``loft-edit init-scenario`` arguments for one of the three map
        modes the New Project dialog offers: ``sample``, ``real_osm`` (needs
        *input_osm* and *bounds_text*) or ``synthetic``."""
        args = ["init-scenario", str(scenario)]
        if mode == "sample":
            args.append("--with-sample")
        elif mode == "real_osm":
            if not input_osm or not bounds_text:
                raise ValueError("a real-world project needs a background OSM file and its bounds")
            args.extend(["--input-osm", str(input_osm), "--input-bounds", bounds_text])
        elif mode != "synthetic":
            raise ValueError(f"unknown project map mode: {mode!r}")
        return args

    def _begin_project_creation(self, scenario: Path) -> None:
        self.pending_project_creation = scenario
        self.scenario.set(str(scenario))
        self.status.set(f"Creating project: {scenario}")
        self.open_project_button.configure(state=tk.DISABLED)

    def _cancel_project_creation(self) -> None:
        self.pending_project_creation = None
        self.open_project_button.configure(state=tk.NORMAL)
        self.status.set("Ready")

    def _finish_project_creation(self, exit_line: str) -> None:
        scenario = self.pending_project_creation
        self.pending_project_creation = None
        self.open_project_button.configure(state=tk.NORMAL)
        if scenario is None:
            return
        if exit_line != "[exit 0]":
            self.status.set("Project creation failed")
            self.append(f"[project] New project was not created successfully: {repo_display_path(scenario)}")
            return
        valid, message = self.validate_existing_project(scenario)
        if valid:
            self.scenario.set(str(scenario))
            self.status.set(f"Created project: {scenario}")
            self.append(f"[project] Project is ready to open: {repo_display_path(scenario)}")
            return
        self.status.set("Created project is incomplete")
        self.append(f"[project] Created project is incomplete: {repo_display_path(scenario)}")
        self.append(message)
        messagebox.showwarning(
            "Project creation incomplete",
            "The create command finished, but the project is still missing required files.\n\n"
            + message,
        )

    def choose_project_map_mode(self) -> str | None:
        dialog = tk.Toplevel(self)
        dialog.title("Project Map Mode")
        dialog.transient(self)
        dialog.grab_set()
        dialog.resizable(False, False)
        selected = tk.StringVar(value="")
        ttk.Label(
            dialog,
            text="Choose how the new project should be georeferenced:",
            font=(UI_FONT_FAMILY, 10, "bold"),
            padding=(12, 12, 12, 4),
        ).pack(fill=tk.X)
        choices = [
            (
                "synthetic",
                "Synthetic blank canvas",
                "Start with an empty design network in a default lat/lon box. No real map background is copied.",
            ),
            (
                "real_osm",
                "Real-world OSM background",
                "Choose an existing .osm file, then confirm or edit the bbox used for the design canvas and clipped background.",
            ),
            (
                "sample",
                "Ann Arbor sample project",
                "Copy the maintained sample network and Ann Arbor North Campus background OSM.",
            ),
        ]
        for value, title, description in choices:
            ttk.Button(
                dialog,
                text=f"{title}\n{description}",
                command=lambda v=value: (selected.set(v), dialog.destroy()),
                width=72,
            ).pack(fill=tk.X, padx=12, pady=4)
        ttk.Button(dialog, text="Cancel", command=dialog.destroy).pack(fill=tk.X, padx=12, pady=(8, 12))
        dialog.wait_window()
        return selected.get() or None

    def choose_osm_bounds(self, osm: str) -> str | None:
        try:
            bounds = self.osm_bounds(Path(osm))
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Could not read OSM bounds", str(exc), parent=self)
            return None
        default = ",".join(f"{value:.7f}" for value in bounds)
        while True:
            raw = simpledialog.askstring(
                "Real-world Project Bounds",
                (
                    "Confirm or edit the project bounds as:\n"
                    "south,west,north,east\n\n"
                    "The new network canvas and copied background OSM will be clipped to this box."
                ),
                initialvalue=default,
                parent=self,
            )
            if raw is None:
                return None
            try:
                parsed = self.parse_bounds_text(raw)
            except ValueError as exc:
                messagebox.showerror("Invalid bounds", str(exc), parent=self)
                continue
            return ",".join(f"{value:.7f}" for value in parsed)

    @staticmethod
    def parse_bounds_text(raw: str) -> tuple[float, float, float, float]:
        parts = [part.strip() for part in raw.split(",")]
        if len(parts) != 4:
            raise ValueError("Enter four comma-separated values: south,west,north,east.")
        south, west, north, east = (float(part) for part in parts)
        if south >= north or west >= east:
            raise ValueError("Bounds must satisfy south < north and west < east.")
        if not (-90 <= south <= 90 and -90 <= north <= 90 and -180 <= west <= 180 and -180 <= east <= 180):
            raise ValueError("Bounds are outside valid latitude/longitude ranges.")
        return south, west, north, east

    @staticmethod
    def osm_bounds(path: Path) -> tuple[float, float, float, float]:
        root = ET.parse(path).getroot()
        if root.tag.rsplit("}", 1)[-1] != "osm":
            raise ValueError(f"Input file is not an OSM XML document: {path}")
        bounds = root.find("bounds")
        if bounds is not None:
            try:
                return (
                    float(bounds.get("minlat", "")),
                    float(bounds.get("minlon", "")),
                    float(bounds.get("maxlat", "")),
                    float(bounds.get("maxlon", "")),
                )
            except ValueError:
                pass
        lats: list[float] = []
        lons: list[float] = []
        for node in root.findall("node"):
            try:
                lats.append(float(node.get("lat", "")))
                lons.append(float(node.get("lon", "")))
            except ValueError:
                continue
        if not lats or not lons:
            raise ValueError("Input OSM has no usable bounds or node coordinates.")
        return min(lats), min(lons), max(lats), max(lons)

    def choose_new_scenario_path(self, title: str, default_name: str) -> Path | None:
        name = simpledialog.askstring(
            title,
            "Project name. The project will be created under workspace/:",
            initialvalue=default_name,
            parent=self,
        )
        if not name:
            return None
        name = name.strip()
        if not name or Path(name).name != name:
            messagebox.showerror(
                "Invalid project name",
                "Use a folder name only, without slashes or parent-directory parts.",
            )
            return None
        requested = (WORKSPACE_DIR / name).resolve()
        self.scenario.set(str(requested))
        scenario = self.prepare_new_scenario_path()
        self.status.set(f"New project target: {scenario}")
        return scenario

    def prepare_new_scenario_path(self) -> Path:
        requested = self.scenario_path()
        target = self.next_available_scenario_path(requested)
        if target != requested:
            self.scenario.set(str(target))
            messagebox.showinfo(
                "Scenario folder already exists",
                "The selected scenario folder already contains files, so the editor will create a new scenario instead:\n\n"
                f"{target}",
            )
            self.append(f"[scenario] {repo_display_path(requested)} already exists; creating {repo_display_path(target)} instead.")
        return target

    @classmethod
    def next_available_scenario_path(cls, requested: Path) -> Path:
        if not cls.scenario_path_has_content(requested):
            return requested
        parent = requested.parent
        name = requested.name
        for index in range(1, 1000):
            candidate = parent / f"{name}_{index}"
            if not cls.scenario_path_has_content(candidate):
                return candidate
        raise RuntimeError(f"Could not find an unused scenario folder name near {requested}")

    @staticmethod
    def scenario_path_has_content(path: Path) -> bool:
        if not path.exists():
            return False
        if not path.is_dir():
            return True
        try:
            return any(path.iterdir())
        except OSError:
            return True

    def validate(self) -> None:
        target = self.network()
        self.run_async(["validate", str(target)], "Validating")

    def open_scenario_folder(self) -> None:
        target = self.scenario_path()
        if sys.platform == "darwin":
            cmd = ["open", str(target)]
        elif sys.platform == "win32":
            cmd = ["explorer", str(target)]
        else:
            cmd = ["xdg-open", str(target)]
        self.append(repo_display_command(cmd))
        subprocess.Popen(cmd)


def main(*, with_imagery: bool = True) -> int:
    app = ProjectLauncher(with_imagery=with_imagery)
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
