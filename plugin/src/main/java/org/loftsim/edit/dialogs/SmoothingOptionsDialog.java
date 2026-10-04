package org.loftsim.edit.dialogs;

import java.awt.Window;
import java.io.File;
import java.util.List;
import java.util.Locale;

import javax.swing.BoxLayout;
import javax.swing.JCheckBox;
import javax.swing.JComboBox;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JSpinner;
import javax.swing.JTextArea;
import javax.swing.JTextField;
import javax.swing.SpinnerNumberModel;
import javax.swing.SwingUtilities;

import org.openstreetmap.josm.gui.MainApplication;

import org.loftsim.edit.config.SmoothingOptions;
import org.loftsim.edit.schema.AirspaceSchema;

/**
 * The Configure Corridor Smoothing form; the values it reads and writes are a
 * {@link SmoothingOptions}.
 */
public final class SmoothingOptionsDialog {
    private SmoothingOptionsDialog() {
    }

    public static SmoothingOptions showDialog(File additionalFile) {
        AirspaceSchema schema = SmoothingOptions.schema();
        SmoothingOptions current = SmoothingOptions.readExisting(additionalFile);
        List<String> methods = schema.smoothingValues("method");
        if (methods.isEmpty()) {
            methods = List.of("catmull_rom", "nurbs", "bspline", "chaikin");
        }
        List<String> parameterizations = schema.smoothingValues("parameterization");
        if (parameterizations.isEmpty()) {
            parameterizations = List.of("centripetal", "uniform");
        }

        JCheckBox enabled = new JCheckBox("Enable smoothing for preview export and validation", current.enabled);
        JComboBox<String> method = new JComboBox<>(methods.toArray(new String[0]));
        method.setSelectedItem(uiMethod(current.method));
        JSpinner resolution = new JSpinner(
                new SpinnerNumberModel(current.resolution, 0.1, 1000.0, 1.0));
        JSpinner chaikinIterations = new JSpinner(new SpinnerNumberModel(current.chaikinIterations, 1, 8, 1));
        JSpinner tension = new JSpinner(new SpinnerNumberModel(current.tension, 0.0, 1.0, 0.05));
        JComboBox<String> parameterization = new JComboBox<>(parameterizations.toArray(new String[0]));
        parameterization.setSelectedItem(current.parameterization);
        JCheckBox smoothZ = new JCheckBox("Smooth altitude profile", current.smoothZ);
        JCheckBox clampAltitude = new JCheckBox(
                "Clamp each smoothed altitude between its bracketing authored waypoints",
                current.clampSmoothedAltitude);
        JCheckBox includeVertiport = new JCheckBox(
                "Include vertiport terminal ways (way_type=vertiport_terminal)",
                current.includeVertiportInterfaces);
        JCheckBox blendTangents = new JCheckBox("Blend endpoint tangents across connected corridors", current.blendEndpointTangents);
        JTextField wayTypes = new JTextField(current.wayTypes, 18);

        resolution.setToolTipText(schema.smoothingDescription("resolution"));
        tension.setToolTipText(schema.smoothingDescription("tension"));
        wayTypes.setToolTipText(schema.smoothingDescription("way_types"));
        parameterization.setToolTipText(schema.smoothingDescription("parameterization"));

        JTextArea guide = SimConfigDialog.guidanceArea(smoothingGuideText((String) method.getSelectedItem()));
        guide.setRows(12);

        JPanel form = new JPanel();
        form.setLayout(new BoxLayout(form, BoxLayout.Y_AXIS));
        JPanel section = SimConfigDialog.sectionPanel("Corridor Smoothing");
        SimConfigDialog.addRow(section, "Smoothing", enabled);
        SimConfigDialog.addRow(section, "Guide", guide);
        SimConfigDialog.addRow(section, "Method", method);
        SimConfigDialog.addRow(section, "Resolution: output point spacing (m)", resolution);
        JPanel chaikinRow = SimConfigDialog.addRow(section, "Chaikin iterations (K)", chaikinIterations);
        JPanel tensionRow = SimConfigDialog.addRow(
                section, "Tension (higher = TIGHTER corners)", tension);
        JPanel parameterizationRow = SimConfigDialog.addRow(section, "Parameterization", parameterization);
        JPanel altitudeRow = SimConfigDialog.addRow(section, "Altitude smoothing", smoothZ);
        JPanel clampRow = SimConfigDialog.addRow(section, "Altitude clamping", clampAltitude);
        SimConfigDialog.addRow(section, "Vertiport terminals", includeVertiport);
        JPanel blendTangentsRow = SimConfigDialog.addRow(section, "Endpoint tangents", blendTangents);
        SimConfigDialog.addRow(section, "Way types", wayTypes);
        form.add(section);

        Runnable updateMethodUi = () -> {
            String selectedMethod = (String) method.getSelectedItem();
            boolean hermiteFamily = "catmull_rom".equals(selectedMethod);
            boolean chaikinFamily = "chaikin".equals(selectedMethod);
            guide.setText(smoothingGuideText(selectedMethod));
            guide.setCaretPosition(0);
            tensionRow.setVisible(hermiteFamily);
            parameterizationRow.setVisible(hermiteFamily);
            blendTangentsRow.setVisible(hermiteFamily);
            chaikinRow.setVisible(chaikinFamily);
            altitudeRow.setVisible(true);
            clampRow.setVisible(true);
            section.revalidate();
            section.repaint();
            Window window = SwingUtilities.getWindowAncestor(section);
            if (window != null) {
                window.pack();
            }
        };
        method.addActionListener(event -> updateMethodUi.run());
        updateMethodUi.run();

        int result = JOptionPane.showConfirmDialog(
                MainApplication.getMainFrame(),
                new JScrollPane(form),
                "Configure Corridor Smoothing",
                JOptionPane.OK_CANCEL_OPTION,
                JOptionPane.PLAIN_MESSAGE);
        if (result != JOptionPane.OK_OPTION) {
            return null;
        }
        return new SmoothingOptions(
                enabled.isSelected(),
                (String) method.getSelectedItem(),
                ((Number) resolution.getValue()).doubleValue(),
                ((Number) chaikinIterations.getValue()).intValue(),
                ((Number) tension.getValue()).doubleValue(),
                (String) parameterization.getSelectedItem(),
                smoothZ.isSelected(),
                clampAltitude.isSelected(),
                includeVertiport.isSelected(),
                blendTangents.isSelected(),
                wayTypes.getText());
    }

    private static String uiMethod(String method) {
        String normalized = method == null ? "" : method.trim().toLowerCase(Locale.ROOT);
        if ("legacy_bspline".equals(normalized) || "b_spline".equals(normalized) || "b-spline".equals(normalized)) {
            return "bspline";
        }
        if ("weighted_bspline".equals(normalized)
                || "weighted_b_spline".equals(normalized)
                || "weighted-b-spline".equals(normalized)) {
            return "nurbs";
        }
        if ("corner_cutting".equals(normalized)) {
            return "chaikin";
        }
        if ("bspline".equals(normalized) || "nurbs".equals(normalized) || "chaikin".equals(normalized)) {
            return normalized;
        }
        return "catmull_rom";
    }

    private static final String RESOLUTION_NOTE =
            "\n\nResolution: one scale-free knob, the target spacing in metres of the "
                    + "output polyline. The result is resampled by arc length, so the "
                    + "spacing does not depend on how many waypoints a corridor carries "
                    + "and a long corridor is never truncated. It replaces the removed "
                    + "num_points and samples_per_segment counts, which the simulator "
                    + "now rejects outright.";

    private static String smoothingGuideText(String method) {
        String normalized = uiMethod(method);
        if ("bspline".equals(normalized)) {
            return "B-spline / parametric spline approximation\n"
                    + "Purpose: produces a globally smooth corridor centerline from authored waypoints. "
                    + "It is useful when the drawn waypoints already describe a broad smooth route.\n\n"
                    + "Formulation: the editor fits a parametric spline and samples it in parameter u. "
                    + "Plan-view form: x(u) = sum_j N_j,k(u) c_jx, y(u) = sum_j N_j,k(u) c_jy, u in [0, 1]. "
                    + "The degree k is 3 when enough waypoints are available, otherwise 2.\n\n"
                    + "Caution: this method APPROXIMATES. The curve does not pass through interior "
                    + "waypoints and can leave them by up to about a quarter of the leg length. "
                    + "Use catmull_rom or nurbs when the path must hit the drawn points."
                    + RESOLUTION_NOTE;
        }
        if ("nurbs".equals(normalized)) {
            return "Weighted NURBS with anchors and pseudo waypoints\n"
                    + "Purpose: produces a smooth corridor centerline while allowing important authored nodes to pull or constrain the curve. "
                    + "Use this when ordinary B-spline smoothing drifts too far from mission-critical waypoints.\n\n"
                    + "Node tags: smoothing_weight controls attraction strength; smoothing_anchor=true makes the curve pass through that node by splitting the corridor into clamped NURBS spans. "
                    + "Endpoints are always treated as anchors.\n\n"
                    + "Pseudo waypoints: the exporter inserts low-weight midpoint controls between consecutive authored waypoints. "
                    + "This improves path-shape retention while preserving velocity/acceleration smoothness.\n\n"
                    + "For important nodes, try smoothing_weight=4 to 10; use smoothing_anchor=true only for points the path must pass through."
                    + RESOLUTION_NOTE;
        }
        if ("chaikin".equals(normalized)) {
            return "Chaikin corner cutting\n"
                    + "Purpose: locally rounds polyline corners while preserving corridor endpoints. "
                    + "It is simple, stable, and tends to stay inside the local polyline hull, so it is good for removing hard visual corners.\n\n"
                    + "Formulation: for each segment P_i -> P_{i+1}, replace the segment by two points: "
                    + "Q_i = 0.75 P_i + 0.25 P_{i+1}, R_i = 0.25 P_i + 0.75 P_{i+1}. "
                    + "The first and last corridor endpoints are preserved. Repeating this K times progressively rounds the path.\n\n"
                    + "Parameter: K = Chaikin iterations. Increase K for stronger rounding. Chaikin's SHAPE is set by K, "
                    + "not by resolution; resolution only re-spaces the result.\n\n"
                    + "Caution: because this method cuts corners, it does not pass through every interior waypoint after smoothing."
                    + RESOLUTION_NOTE;
        }
        return "Catmull-Rom interpolation\n"
                + "Purpose: interpolates authored waypoints while replacing hard segment joins with cubic arcs. "
                + "It is the default when you want the curve to pass through the drawn centerline waypoints.\n\n"
                + "Formulation: each segment P_i -> P_{i+1} is evaluated with the cubic Hermite basis: "
                + "C(t) = h00(t) P_i + h10(t) m_i + h01(t) P_{i+1} + h11(t) m_{i+1}, t in [0, 1]. "
                + "h00=2t^3-3t^2+1, h10=t^3-2t^2+t, h01=-2t^3+3t^2, h11=t^3-t^2, with "
                + "m_i = 0.5 (1 - tension) (P_{i+1} - P_{i-1}).\n\n"
                + "Tension is COUNTER-INTUITIVE. It scales the tangents by (1 - tension), so a HIGHER "
                + "tension shortens them: the curve hugs the authored polyline more tightly, corners get "
                + "TIGHTER, and peak curvature RISES. 0 is the loosest and smoothest setting and is the "
                + "default; values above about 0.2 make the path harder to fly, not smoother.\n\n"
                + "Parameterization: centripetal knot spacing (distance^0.5) is provably free of cusps on "
                + "unevenly spaced waypoints, which is the normal case after an auto-split. uniform is "
                + "legacy only."
                + RESOLUTION_NOTE;
    }
}
