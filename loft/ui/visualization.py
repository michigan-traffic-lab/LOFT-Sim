import numpy as np

from PyQt5 import QtCore, QtWidgets
from vispy import scene
from vispy.app import use_app
from vispy.visuals.filters import MarkerPickingFilter

from loft.config import settings
from loft.core.infrastructure import NodeType
from loft.core.layer_palette import layer_color_rgba
from loft.core.agent import DroneState


class SimVisualizer(QtWidgets.QMainWindow):
    """
    VisPy + Qt simulator frontend.

    Controls:
    - Space: pause/resume
    - R: toggle auto-rotate
    - 1: oblique overview
    - 2: top-down view
    - 3: side view

    Mouse:
    - Move over simulation area: show ground-plane coordinates
    - Right click: pick one or more nearby vehicles
    - Use <- / -> buttons above the info box to cycle through picked vehicles
    """

    def __init__(self, network, buildings, map_bounds, sim, total_duration, time_step, auto_start_timer=True):
        super().__init__()

        use_app("pyqt5")

        self.network = network
        self.buildings = buildings
        self.map_bounds = map_bounds
        self.sim = sim
        self.total_duration = total_duration
        self.time_step = time_step

        self.is_paused = False
        self.auto_rotate = False
        self.playback_base_rate = 5.0
        self.playback_speed_factor = 1.0
        self.playback_rate = self.playback_base_rate * self.playback_speed_factor
        self.accumulated_sim_time = 0.0
        self.max_steps_per_frame = 50
        self.timer_interval_ms = 30
        self.elapsed_sim_time = 0.0

        self.base_arrival_rate_per_sec = self.sim.arrival_rate_per_sec

        # Multi-pick state: drones only
        self.picked_objects = []   # list of tuples: ("drone", drone)
        self.current_pick_index = -1
        self.highlight_color = np.array([1.0, 0.0, 0.0, 1.0], dtype=np.float32)  # red

        # visual lookup
        self.corridor_visual_lookup = {}

        # drone picking filter
        self.drone_picking_filter = None

        self.setWindowTitle("UAM Simulator (VisPy)")
        self.resize(1600, 950)

        self._build_ui()
        self._build_scene()
        self._draw_static_scene()
        self._init_dynamic_visuals()
        self._connect_events()

        self.timer = QtCore.QTimer()
        self.timer.timeout.connect(self._on_timer)
        if auto_start_timer:
            self.timer.start(self.timer_interval_ms)

    def _build_ui(self):
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)

        root = QtWidgets.QHBoxLayout(central)

        panel = QtWidgets.QFrame()
        panel.setFixedWidth(340)
        panel.setStyleSheet("""
            QFrame {
                background-color: #1f1f1f;
                color: white;
            }

            QLabel, QCheckBox {
                color: white;
                font-size: 15px;
            }

            QPushButton {
                background-color: #d9d9d9;
                color: #111111;
                font-size: 15px;
                font-weight: 600;
                border: 1px solid #888888;
                border-radius: 4px;
                padding: 7px 12px;
            }

            QPushButton:hover {
                background-color: #efefef;
            }

            QPushButton:pressed {
                background-color: #c8c8c8;
            }

            QComboBox {
                background-color: white;
                color: black;
                font-size: 15px;
                border: 1px solid #888888;
                padding: 4px;
            }

            QDoubleSpinBox {
                background-color: white;
                color: black;
                font-size: 15px;
                border: 1px solid #888888;
                padding: 4px;
            }

            QSlider::groove:horizontal {
                height: 8px;
                background: #444;
            }

            QSlider::handle:horizontal {
                background: #ddd;
                width: 18px;
                margin: -6px 0;
            }

            QPlainTextEdit {
                background-color: #111;
                color: #d8f3dc;
                font-family: Consolas, monospace;
                font-size: 14px;
                border: 1px solid #444;
            }
        """)
        panel_layout = QtWidgets.QVBoxLayout(panel)

        title = QtWidgets.QLabel("UAM Simulator Controls")
        title.setStyleSheet("font-size: 22px; font-weight: bold;")
        panel_layout.addWidget(title)

        self.pause_btn = QtWidgets.QPushButton("Pause")
        self.pause_btn.clicked.connect(self._toggle_pause)
        panel_layout.addWidget(self.pause_btn)

        speed_label = QtWidgets.QLabel("Playback Speed")
        panel_layout.addWidget(speed_label)

        speed_row = QtWidgets.QHBoxLayout()
        self.speed_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.speed_slider.setMinimum(1)
        self.speed_slider.setMaximum(200)
        self.speed_slider.setValue(10)
        self.speed_slider.valueChanged.connect(self._on_speed_slider_changed)
        speed_row.addWidget(self.speed_slider, stretch=1)

        self.speed_spin = QtWidgets.QDoubleSpinBox()
        self.speed_spin.setDecimals(1)
        self.speed_spin.setRange(0.1, 20.0)
        self.speed_spin.setSingleStep(0.1)
        self.speed_spin.setValue(1.0)
        self.speed_spin.valueChanged.connect(self._on_speed_spin_changed)
        speed_row.addWidget(self.speed_spin)
        panel_layout.addLayout(speed_row)

        self.speed_value_label = QtWidgets.QLabel("1.0x (legacy 5.0x)")
        panel_layout.addWidget(self.speed_value_label)

        demand_label = QtWidgets.QLabel("Traffic Demand Scaling")
        panel_layout.addWidget(demand_label)

        self.demand_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.demand_slider.setMinimum(1)
        self.demand_slider.setMaximum(20)
        self.demand_slider.setValue(10)
        self.demand_slider.valueChanged.connect(self._on_demand_changed)
        panel_layout.addWidget(self.demand_slider)

        self.demand_value_label = QtWidgets.QLabel("1.0x")
        panel_layout.addWidget(self.demand_value_label)

        self.rotate_check = QtWidgets.QCheckBox("Auto Rotate Camera")
        self.rotate_check.stateChanged.connect(self._on_rotate_toggled)
        panel_layout.addWidget(self.rotate_check)

        camera_row = QtWidgets.QHBoxLayout()
        self.view1_btn = QtWidgets.QPushButton("Oblique")
        self.view2_btn = QtWidgets.QPushButton("Top")
        self.view3_btn = QtWidgets.QPushButton("Side")
        self.view1_btn.clicked.connect(self._set_view_oblique)
        self.view2_btn.clicked.connect(self._set_view_top)
        self.view3_btn.clicked.connect(self._set_view_side)
        camera_row.addWidget(self.view1_btn)
        camera_row.addWidget(self.view2_btn)
        camera_row.addWidget(self.view3_btn)
        panel_layout.addLayout(camera_row)

        panel_layout.addSpacing(20)

        metrics_title = QtWidgets.QLabel("Run Metrics")
        metrics_title.setStyleSheet("font-size: 18px; font-weight: bold;")
        panel_layout.addWidget(metrics_title)

        self.metrics_box = QtWidgets.QPlainTextEdit()
        self.metrics_box.setReadOnly(True)
        panel_layout.addWidget(self.metrics_box, stretch=1)

        info_title = QtWidgets.QLabel("Selected Vehicle")
        info_title.setStyleSheet("font-size: 18px; font-weight: bold;")
        panel_layout.addWidget(info_title)

        pick_nav_row = QtWidgets.QHBoxLayout()
        self.pick_prev_btn = QtWidgets.QPushButton("←")
        self.pick_next_btn = QtWidgets.QPushButton("→")
        self.pick_index_label = QtWidgets.QLabel("0 / 0")
        self.pick_prev_btn.clicked.connect(self._show_previous_pick)
        self.pick_next_btn.clicked.connect(self._show_next_pick)
        pick_nav_row.addWidget(self.pick_prev_btn)
        pick_nav_row.addWidget(self.pick_index_label)
        pick_nav_row.addWidget(self.pick_next_btn)
        panel_layout.addLayout(pick_nav_row)

        self.info_box = QtWidgets.QPlainTextEdit()
        self.info_box.setReadOnly(True)
        self.info_box.setMaximumHeight(200)
        self.info_box.setStyleSheet("""
            QPlainTextEdit {
                background-color: #111;
                color: #ffe9a8;
                font-family: Consolas, monospace;
                font-size: 14px;
                border: 1px solid #444;
            }
        """)
        panel_layout.addWidget(self.info_box)

        hint = QtWidgets.QLabel("Keyboard: Space=pause, R=rotate, 1/2/3=view")
        hint.setWordWrap(True)
        panel_layout.addWidget(hint)

        root.addWidget(panel)

        self.canvas = scene.SceneCanvas(
            keys='interactive',
            show=False,
            bgcolor='#eef2f5',
            size=(1200, 900)
        )
        self.canvas.create_native()
        self.canvas.native.setParent(central)
        self.canvas.native.setMouseTracking(True)
        self.canvas.native.installEventFilter(self)
        root.addWidget(self.canvas.native, stretch=1)

        self.coord_label = QtWidgets.QLabel("Ground X: -, Y: -")
        self.coord_label.setStyleSheet("""
            QLabel {
                background-color: rgba(255, 255, 255, 215);
                color: black;
                font-size: 14px;
                padding: 5px 10px;
                border: 1px solid #999;
                border-radius: 4px;
            }
        """)
        self.coord_label.setParent(self.canvas.native)
        self.coord_label.resize(260, 30)
        self.coord_label.show()

        self._set_playback_speed_factor(1.0)
        self._update_pick_nav_label()

    # ------------------------------------------------------------------
    # Scene
    # ------------------------------------------------------------------
    def _build_scene(self):
        self.view = self.canvas.central_widget.add_view()
        self.view.camera = scene.cameras.TurntableCamera(
            fov=45,
            azimuth=35,
            elevation=28,
            distance=self._default_camera_distance(),
            center=self._scene_center()
        )
        self._set_view_oblique()

        axis = scene.visuals.XYZAxis(parent=self.view.scene)
        axis.transform = scene.transforms.STTransform(translate=self._scene_center())

    def _draw_static_scene(self):
        self._draw_ground_plane()
        self._draw_buildings()
        self._draw_corridors()
        self._draw_network_nodes()

    def _init_dynamic_visuals(self):
        self.drone_markers = scene.visuals.Markers(parent=self.view.scene)
        self.drone_markers.set_gl_state('translucent', depth_test=True, blend=True)

        self.drone_picking_filter = MarkerPickingFilter()
        self.drone_markers.attach(self.drone_picking_filter)
        self.drone_picking_filter.enabled = False

    def _draw_ground_plane(self):
        x_min, x_max, y_min, y_max = self.map_bounds
        width = x_max - x_min
        height = y_max - y_min

        center_x = (x_min + x_max) / 2.0
        center_y = (y_min + y_max) / 2.0

        ground = scene.visuals.Plane(
            width=width,
            height=height,
            width_segments=1,
            height_segments=1,
            direction='+z',
            color=(0.88, 0.90, 0.87, 1.0),
            edge_color=None,
            parent=self.view.scene
        )
        ground.transform = scene.transforms.STTransform(
            translate=(center_x, center_y, -0.5)
        )
        ground.set_gl_state('opaque', depth_test=True, cull_face=False)

    def _building_prism_arrays(self, minx, maxx, miny, maxy, h, vertex_offset):
        vertices = np.array([
            [minx, miny, 0.0],
            [maxx, miny, 0.0],
            [maxx, maxy, 0.0],
            [minx, maxy, 0.0],
            [minx, miny, h],
            [maxx, miny, h],
            [maxx, maxy, h],
            [minx, maxy, h],
        ], dtype=np.float32)

        faces = np.array([
            [0, 1, 2], [0, 2, 3],
            [4, 5, 6], [4, 6, 7],
            [0, 1, 5], [0, 5, 4],
            [1, 2, 6], [1, 6, 5],
            [2, 3, 7], [2, 7, 6],
            [3, 0, 4], [3, 4, 7],
        ], dtype=np.uint32) + vertex_offset

        return vertices, faces

    def _draw_buildings(self):
        vertices = []
        faces = []

        for b in self.buildings:
            if getattr(b.polygon, "geom_type", "Polygon") != 'Polygon':
                continue

            minx, miny, maxx, maxy = b.polygon.bounds
            h = max(b.height, 5.0)
            prism_vertices, prism_faces = self._building_prism_arrays(
                minx, maxx, miny, maxy, h, vertex_offset=len(vertices) * 8
            )
            vertices.append(prism_vertices)
            faces.append(prism_faces)

        if not vertices:
            return

        mesh = scene.visuals.Mesh(
            vertices=np.vstack(vertices).astype(np.float32),
            faces=np.vstack(faces).astype(np.uint32),
            color=(0.45, 0.33, 0.26, 1.0),
            shading=None,
            parent=self.view.scene
        )
        mesh.set_gl_state('opaque', depth_test=True, cull_face=False)

    def _draw_corridors(self):
        self.corridor_visual_lookup = {}

        for c in self.network.corridors.values():
            if not getattr(c, "path_points", None):
                continue

            pts = np.array(c.path_points, dtype=np.float32)
            color = self._corridor_base_color(c)

            line = scene.visuals.Line(
                pos=pts,
                color=color,
                width=2,
                method='gl',
                parent=self.view.scene
            )
            line.set_gl_state('translucent', depth_test=True, cull_face=False)

            self.corridor_visual_lookup[c.corridor_id] = line

    def _draw_network_nodes(self):
        groups = {
            NodeType.DIVERGING_POINT: {
                "pos": [],
                "color": [1.0, 0.78, 0.24, 1.0],
                "size": 8,
                "symbol": "triangle_up",
            },
            NodeType.INTERSECTION: {
                "pos": [],
                "color": [1.0, 0.36, 0.2, 1.0],
                "size": 9,
                "symbol": "diamond",
            },
            NodeType.VERTIPORT: {
                "pos": [],
                "color": [0.1, 0.85, 0.58, 1.0],
                "size": 10,
                "symbol": "square",
            },
        }

        for node in self.network.nodes.values():
            group = groups.get(node.node_type)
            if group is None:
                continue
            group["pos"].append([node.x, node.y, node.z])

        for group in groups.values():
            if not group["pos"]:
                continue
            pos = np.array(group["pos"], dtype=np.float32)
            color = np.array([group["color"]] * len(group["pos"]), dtype=np.float32)
            markers = scene.visuals.Markers(parent=self.view.scene)
            markers.set_data(
                pos=pos,
                face_color=color,
                edge_color=np.array([[0.05, 0.08, 0.1, 1.0]] * len(group["pos"]), dtype=np.float32),
                size=group["size"],
                symbol=group["symbol"],
            )

    # ------------------------------------------------------------------
    # Colors
    # ------------------------------------------------------------------
    def _corridor_base_color(self, corridor):
        corridor_type = getattr(corridor, "corridor_type", "")
        if corridor_type == "priority":
            return np.array([1.0, 0.2, 0.28, 0.96], dtype=np.float32)
        if corridor_type == "arterial_corridor":
            return np.array([0.05, 0.75, 1.0, 0.92], dtype=np.float32)
        if corridor_type == "access_corridor":
            return np.array([1.0, 0.82, 0.18, 0.92], dtype=np.float32)
        if corridor_type == "vertiport_interface":
            return np.array([0.22, 0.9, 0.55, 0.92], dtype=np.float32)
        return np.array(layer_color_rgba(corridor.altitude, alpha=0.85), dtype=np.float32)

    def _drone_color_rgba(self, drone):
        # waiting drones changed away from red; red reserved for highlighting
        if settings.active.visualization.color_mode == 'layer':
            return list(layer_color_rgba(drone.path_corridors[0].altitude, alpha=1.0))

        mapping = {
            'orange': [1.0, 0.6, 0.1, 1.0],
            'magenta': [0.95, 0.2, 0.8, 1.0],
            'red': [1.0, 0.85, 0.2, 1.0],      # waiting -> yellow-ish
            'cyan': [0.15, 0.95, 0.95, 1.0],
            'lightgray': [0.8, 0.8, 0.8, 1.0],
            'black': [0.1, 0.1, 0.1, 1.0],
            'blue': [0.25, 0.55, 1.0, 1.0],
            'green': [0.2, 0.9, 0.45, 1.0],
        }
        return mapping.get(drone.color, [0.25, 0.55, 1.0, 1.0])

    # ------------------------------------------------------------------
    # Camera geometry for hover only
    # ------------------------------------------------------------------
    def _scene_center(self):
        return np.array([
            (self.map_bounds[0] + self.map_bounds[1]) / 2.0,
            (self.map_bounds[2] + self.map_bounds[3]) / 2.0,
            60.0
        ], dtype=float)

    def _default_camera_distance(self):
        x_range = self.map_bounds[1] - self.map_bounds[0]
        y_range = self.map_bounds[3] - self.map_bounds[2]
        return max(x_range, y_range) * 1.4

    def _camera_basis(self):
        cam = self.view.camera
        az = np.deg2rad(float(cam.azimuth))
        el = np.deg2rad(float(cam.elevation))

        forward = np.array([
            np.sin(az) * np.cos(el),
            np.cos(az) * np.cos(el),
            np.sin(el)
        ], dtype=float)
        forward /= np.linalg.norm(forward)

        world_up = np.array([0.0, 0.0, 1.0], dtype=float)
        right = np.cross(forward, world_up)
        if np.linalg.norm(right) < 1e-12:
            right = np.array([1.0, 0.0, 0.0], dtype=float)
        right /= np.linalg.norm(right)

        up = np.cross(right, forward)
        up /= np.linalg.norm(up)

        center = np.array(cam.center, dtype=float)
        distance = float(cam.distance) if cam.distance is not None else float(self._default_camera_distance())
        origin = center - distance * forward

        return origin, forward, right, up

    def _ray_from_mouse(self, x_px, y_px):
        w = max(1.0, float(self.canvas.size[0]))
        h = max(1.0, float(self.canvas.size[1]))

        origin, forward, right, up = self._camera_basis()
        cam = self.view.camera
        fov = float(cam.fov)
        aspect = w / h

        x_ndc = (2.0 * (x_px / w) - 1.0)
        y_ndc = (1.0 - 2.0 * (y_px / h))

        if abs(fov) < 1e-8:
            scale = 0.5 * max(self.map_bounds[1] - self.map_bounds[0],
                              self.map_bounds[3] - self.map_bounds[2])
            ray_origin = origin + x_ndc * aspect * scale * right + y_ndc * scale * up
            ray_dir = forward
        else:
            tan_half = np.tan(np.deg2rad(fov) / 2.0)
            ray_dir = forward + x_ndc * aspect * tan_half * right + y_ndc * tan_half * up
            ray_dir /= np.linalg.norm(ray_dir)
            ray_origin = origin

        return ray_origin, ray_dir

    def _intersect_ground(self, ray_origin, ray_dir):
        if abs(ray_dir[2]) < 1e-10:
            return None
        t = -ray_origin[2] / ray_dir[2]
        if t < 0:
            return None
        return ray_origin + t * ray_dir

    # ------------------------------------------------------------------
    # Pixel-based drone multi-picking only
    # ------------------------------------------------------------------
    def _active_drones(self):
        return [d for d in self.sim.drones if d.state not in (DroneState.COMPLETED, DroneState.IDLE)]

    def _pick_drones_from_patch(self, qt_event, patch_radius_px=10):
        """
        Pixel-based drone picking using MarkerPickingFilter + offscreen render patch.
        Returns a list of ("drone", drone) sorted by closeness to patch center.
        """
        if self.drone_picking_filter is None:
            return []

        render_size = tuple(int(d * self.canvas.pixel_scale) for d in self.canvas.size)
        x_pos = float(qt_event.x()) * self.canvas.pixel_scale
        y_pos = render_size[1] - (float(qt_event.y()) * self.canvas.pixel_scale)

        patch_size = int(2 * patch_radius_px + 1)

        x0 = int(round(x_pos - patch_radius_px))
        y0 = int(round(y_pos - patch_radius_px))
        x0 = max(0, min(x0, max(0, render_size[0] - patch_size)))
        y0 = max(0, min(y0, max(0, render_size[1] - patch_size)))

        restore_state = not self.drone_picking_filter.enabled
        self.drone_picking_filter.enabled = True
        self.drone_markers.update_gl_state(blend=False)

        try:
            img = self.canvas.render(
                crop=(x0, y0, patch_size, patch_size),
                bgcolor=(0, 0, 0, 0),
                alpha=True,
            )
        finally:
            if restore_state:
                self.drone_picking_filter.enabled = False
            self.drone_markers.update_gl_state(blend=not self.drone_picking_filter.enabled)

        img = np.ascontiguousarray(img)
        encoded = img.view(np.uint32)[..., 0].astype(np.int64) - 1

        center = np.array([patch_radius_px, patch_radius_px], dtype=float)
        found = {}
        active = self._active_drones()

        for r in range(encoded.shape[0]):
            for c in range(encoded.shape[1]):
                idx = int(encoded[r, c])
                if 0 <= idx < len(active):
                    d = np.linalg.norm(np.array([c, r], dtype=float) - center)
                    if idx not in found or d < found[idx]:
                        found[idx] = d

        result = []
        for idx, dist in sorted(found.items(), key=lambda kv: kv[1]):
            result.append(("drone", active[idx], dist))
        return result

    def _pick_objects_from_qt_event(self, qt_event, drone_patch_radius_px=10):
        picked = []
        seen = set()

        for kind, obj, metric in self._pick_drones_from_patch(qt_event, patch_radius_px=drone_patch_radius_px):
            key = (kind, obj.drone_id)
            if key not in seen:
                picked.append((kind, obj, metric))
                seen.add(key)

        picked.sort(key=lambda item: item[2])
        return [(kind, obj) for kind, obj, _ in picked]

    def _set_picked_objects(self, picked_objects):
        self.picked_objects = picked_objects
        if self.picked_objects:
            self.current_pick_index = 0
        else:
            self.current_pick_index = -1
        self._update_current_pick_display()

    def _update_pick_nav_label(self):
        if not self.picked_objects or self.current_pick_index < 0:
            self.pick_index_label.setText("0 / 0")
        else:
            self.pick_index_label.setText(f"{self.current_pick_index + 1} / {len(self.picked_objects)}")

    def _show_previous_pick(self):
        if not self.picked_objects:
            return
        self.current_pick_index = (self.current_pick_index - 1) % len(self.picked_objects)
        self._update_current_pick_display()

    def _show_next_pick(self):
        if not self.picked_objects:
            return
        self.current_pick_index = (self.current_pick_index + 1) % len(self.picked_objects)
        self._update_current_pick_display()

    def _get_current_pick(self):
        if not self.picked_objects or self.current_pick_index < 0:
            return None
        return self.picked_objects[self.current_pick_index]

    def _update_current_pick_display(self):
        self._update_pick_nav_label()
        current = self._get_current_pick()
        if current is None:
            self.info_box.setPlainText("")
            return

        kind, obj = current
        if kind == "drone":
            self._show_drone_info(obj)

    # ------------------------------------------------------------------
    # Info rendering
    # ------------------------------------------------------------------
    def _show_drone_info(self, drone):
        corridor_id = "N/A"
        if 0 <= drone.current_corridor_idx < len(drone.path_corridors):
            corridor_id = drone.path_corridors[drone.current_corridor_idx].corridor_id

        ts = drone.dynamics.true_state
        text = (
            f"[VEHICLE]\n"
            f"ID          : {drone.drone_id}\n"
            f"Vehicle type: {getattr(drone, 'vehicle_type', 'N/A')}\n"
            f"State       : {drone.state}\n"
            f"Speed       : {ts.speed:.2f} m/s\n"
            f"Position    : ({ts.x:.1f}, {ts.y:.1f}, {ts.z:.1f})\n"
            f"Corridor    : {corridor_id}\n"
            f"Destination : {drone.end_node.node_id}\n"
            f"Energy      : {drone.energy_consumed:.1f} J\n"
        )
        self.info_box.setPlainText(text)

    # ------------------------------------------------------------------
    # Qt event filter
    # ------------------------------------------------------------------
    def eventFilter(self, obj, event):
        if obj is self.canvas.native:
            if event.type() == QtCore.QEvent.MouseMove:
                self._handle_qt_mouse_move(event)
                return False

            if event.type() == QtCore.QEvent.Wheel:
                self._handle_qt_wheel(event)
                return True

            if event.type() == QtCore.QEvent.MouseButtonPress:
                if event.button() == QtCore.Qt.RightButton:
                    self._handle_qt_right_click(event)
                    return True
        return super().eventFilter(obj, event)

    def _handle_qt_mouse_move(self, event):
        ray_origin, ray_dir = self._ray_from_mouse(float(event.x()), float(event.y()))
        hit = self._intersect_ground(ray_origin, ray_dir)

        if hit is not None:
            self.coord_label.setText(f"Ground X: {hit[0]:.1f}, Y: {hit[1]:.1f}")
        else:
            self.coord_label.setText("Ground X: -, Y: -")

    def _handle_qt_right_click(self, event):
        picked = self._pick_objects_from_qt_event(
            event,
            drone_patch_radius_px=10
        )
        self._set_picked_objects(picked)

    def _handle_qt_wheel(self, event):
        delta = event.angleDelta().y()
        if delta == 0:
            return

        before_hit = self._intersect_ground(*self._ray_from_mouse(float(event.x()), float(event.y())))
        zoom_factor = 0.85 if delta > 0 else 1.0 / 0.85

        current_distance = float(self.view.camera.distance)
        min_distance = max(80.0, 0.04 * self._default_camera_distance())
        max_distance = 3.0 * self._default_camera_distance()
        self.view.camera.distance = float(np.clip(current_distance * zoom_factor, min_distance, max_distance))

        after_hit = self._intersect_ground(*self._ray_from_mouse(float(event.x()), float(event.y())))
        if before_hit is not None and after_hit is not None:
            shift = before_hit - after_hit
            current_center = np.array(self.view.camera.center, dtype=float)
            current_center[:2] += shift[:2]
            self.view.camera.center = current_center

        self.canvas.update()

    # ------------------------------------------------------------------
    # Dynamic visuals / highlighting
    # ------------------------------------------------------------------
    def _apply_corridor_highlighting(self):
        # corridor right-click selection removed; always use base color
        for corridor_id, visual in self.corridor_visual_lookup.items():
            corridor = self.network.corridors[corridor_id]
            visual.set_data(color=self._corridor_base_color(corridor), width=2)

    def _update_drone_visual(self):
        pos = []
        colors = []

        current = self._get_current_pick()
        highlighted_drone_id = None
        if current is not None and current[0] == "drone":
            highlighted_drone_id = current[1].drone_id

        for drone in self.sim.drones:
            if drone.state not in (DroneState.COMPLETED, DroneState.IDLE):
                ts = drone.dynamics.true_state
                pos.append([ts.x, ts.y, ts.z])

                if drone.drone_id == highlighted_drone_id:
                    colors.append(self.highlight_color.tolist())
                else:
                    colors.append(self._drone_color_rgba(drone))

        if pos:
            pos = np.array(pos, dtype=np.float32)
            colors = np.array(colors, dtype=np.float32)
            self.drone_markers.set_data(
                pos=pos,
                face_color=colors,
                edge_color=colors,
                size=10,
                symbol='disc'
            )
        else:
            self.drone_markers.set_data(
                pos=np.array([[0.0, 0.0, 0.0]], dtype=np.float32),
                face_color=np.array([[0.0, 0.0, 0.0, 0.0]], dtype=np.float32),
                edge_color=np.array([[0.0, 0.0, 0.0, 0.0]], dtype=np.float32),
                size=1,
                symbol='disc'
            )

    # ------------------------------------------------------------------
    # Animation / metrics
    # ------------------------------------------------------------------
    def closeEvent(self, event):
        self._aci_closed = True
        return super().closeEvent(event)

    def _advance_simulation_budget(self, sim_time_budget):
        """
        Advance the simulation using the same accumulated-time logic used by the
        original GUI timer. This preserves pause/resume and playback scaling
        behavior when ACI externally drives the loop.
        """
        if sim_time_budget <= 0.0:
            return

        self.accumulated_sim_time += sim_time_budget

        steps_taken = 0
        while (
            self.accumulated_sim_time >= self.time_step
            and self.elapsed_sim_time < self.total_duration
            and steps_taken < self.max_steps_per_frame
        ):
            self.sim.step(self.time_step)
            self.elapsed_sim_time += self.time_step
            self.accumulated_sim_time -= self.time_step
            steps_taken += 1

    def _refresh_frame(self):
        if self.auto_rotate:
            self.view.camera.azimuth += 0.3

        self._update_drone_visual()
        self._apply_corridor_highlighting()
        self._update_metrics_panel()

        current = self._get_current_pick()
        if current is not None and current[0] == "drone":
            self._show_drone_info(current[1])

        self.canvas.update()

    def process_external_step(self, requested_dt=None):
        """
        Called by ACI when GUI is enabled.
        This respects the existing GUI controls:
        - pause / resume
        - playback speed
        - demand scaling
        - right-click tracking / refresh
        """
        if requested_dt is None:
            requested_dt = self.time_step

        if not self.is_paused:
            # playback_rate influences how much sim-time budget is accumulated
            self._advance_simulation_budget(self.playback_rate * float(requested_dt))

        self._refresh_frame()

    def advance_exact_step(self, requested_dt=None):
        """Advance by one simulation step and redraw.

        This path is used by ACI so alternate visualization backends observe the
        same deterministic sequence of simulation states. Playback speed is a
        display concern here; it must not change the simulation step schedule.
        """
        if requested_dt is None:
            requested_dt = self.time_step

        advanced = False
        if not self.is_paused and self.sim.time < self.total_duration:
            self.sim.step(float(requested_dt))
            self.elapsed_sim_time = self.sim.time
            advanced = True

        self._refresh_frame()
        return advanced

    def refresh_once(self):
        """
        Pure redraw without advancing the simulator.
        Useful if you want to force a refresh only.
        """
        self._refresh_frame()

    def _on_timer(self):
        if not self.is_paused:
            wall_dt = self.timer_interval_ms / 1000.0
            self._advance_simulation_budget(self.playback_rate * wall_dt)

        self._refresh_frame()

    def _update_metrics_panel(self):
        active_count = 0
        waiting_count = 0
        total_fleet_energy_joules = 0.0
        current_fleet_power_watts = 0.0
        speeds = []

        for drone in self.sim.drones:
            total_fleet_energy_joules += drone.energy_consumed
            if drone.state not in (DroneState.COMPLETED, DroneState.IDLE):
                active_count += 1
                current_fleet_power_watts += drone.current_power
                speeds.append(drone.dynamics.true_state.speed)
                if drone.state == DroneState.WAITING:
                    waiting_count += 1

        avg_speed = float(np.mean(speeds)) if speeds else 0.0
        energy_mj = total_fleet_energy_joules / 1_000_000
        power_kw = current_fleet_power_watts / 1_000

        text = (
            f"TIME: {self.sim.time:.1f} s\n"
            f"--------------------------\n"
            f"Active vehicles  : {active_count}\n"
            f"Waiting vehicles : {waiting_count}\n"
            f"Spawned vehicles : {self.sim.drone_counter}\n"
            f"--------------------------\n"
            f"Fleet power      : {power_kw:.2f} kW\n"
            f"Fleet energy     : {energy_mj:.3f} MJ\n"
            f"Current avg speed: {avg_speed:.2f} m/s\n"
        )
        self.metrics_box.setPlainText(text)

    # ------------------------------------------------------------------
    # Window / controls
    # ------------------------------------------------------------------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "coord_label"):
            self.coord_label.move(self.canvas.native.width() - 270, self.canvas.native.height() - 40)

    def _toggle_pause(self):
        self.is_paused = not self.is_paused
        self.pause_btn.setText("Resume" if self.is_paused else "Pause")

    def _set_playback_speed_factor(self, value):
        value = float(np.clip(value, 0.1, 20.0))

        slider_value = int(round(value * 10.0))
        if getattr(self, "speed_slider", None) is not None and self.speed_slider.value() != slider_value:
            self.speed_slider.blockSignals(True)
            self.speed_slider.setValue(slider_value)
            self.speed_slider.blockSignals(False)

        if getattr(self, "speed_spin", None) is not None and abs(self.speed_spin.value() - value) > 1e-9:
            self.speed_spin.blockSignals(True)
            self.speed_spin.setValue(value)
            self.speed_spin.blockSignals(False)

        self.playback_speed_factor = value
        self.playback_rate = self.playback_base_rate * self.playback_speed_factor
        self.speed_value_label.setText(
            f"{self.playback_speed_factor:.1f}x (legacy {self.playback_rate:.1f}x)"
        )

    def _on_speed_slider_changed(self, value):
        self._set_playback_speed_factor(value / 10.0)

    def _on_speed_spin_changed(self, value):
        self._set_playback_speed_factor(value)

    def _on_demand_changed(self, value):
        scale = value / 10.0
        self.sim.arrival_rate_per_sec = self.base_arrival_rate_per_sec * scale
        self.demand_value_label.setText(f"{scale:.1f}x")

    def _on_rotate_toggled(self, state):
        self.auto_rotate = bool(state)

    def _set_view_oblique(self):
        self.view.camera.azimuth = 35
        self.view.camera.elevation = 28
        self.view.camera.distance = self._default_camera_distance()
        self.view.camera.center = self._scene_center()

    def _set_view_top(self):
        self.view.camera.azimuth = 0
        self.view.camera.elevation = 90
        self.view.camera.distance = self._default_camera_distance() * 0.95
        self.view.camera.center = self._scene_center()

    def _set_view_side(self):
        self.view.camera.azimuth = 90
        self.view.camera.elevation = 8
        self.view.camera.distance = self._default_camera_distance() * 1.1
        self.view.camera.center = self._scene_center()

    def _connect_events(self):
        self.canvas.events.key_press.connect(self._on_key_press)

    def _on_key_press(self, event):
        key = str(event.key).lower()
        if key == 'space':
            self._toggle_pause()
        elif key == 'r':
            self.auto_rotate = not self.auto_rotate
            self.rotate_check.setChecked(self.auto_rotate)
        elif key == '1':
            self._set_view_oblique()
        elif key == '2':
            self._set_view_top()
        elif key == '3':
            self._set_view_side()

    def run(self):
        self.show()
