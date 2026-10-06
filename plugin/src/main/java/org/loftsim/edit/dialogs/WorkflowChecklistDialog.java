package org.loftsim.edit.dialogs;

import java.awt.BorderLayout;
import java.awt.Color;
import java.awt.Component;
import java.awt.FlowLayout;
import java.awt.Font;
import java.awt.Frame;
import java.io.File;

import javax.swing.Action;
import javax.swing.BorderFactory;
import javax.swing.BoxLayout;
import javax.swing.JButton;
import javax.swing.JDialog;
import javax.swing.JLabel;
import javax.swing.JPanel;
import javax.swing.JScrollPane;

import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.HelpLinks;
import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.config.WorkflowState;
import org.loftsim.edit.menu.actions.AutoSplitCorridorsAction;
import org.loftsim.edit.menu.actions.ConfigureSmoothingAction;
import org.loftsim.edit.menu.actions.EditDemandAction;
import org.loftsim.edit.menu.actions.ExportPackageAction;
import org.loftsim.edit.menu.actions.OpenValidationReportAction;
import org.loftsim.edit.menu.actions.WriteSimulationConfigAction;

public class WorkflowChecklistDialog extends JDialog {
    private final JPanel checklist = new JPanel();
    private final JLabel summary = new JLabel("Workflow: open an airspace project layer.");
    private int sectionCount = 0;

    public WorkflowChecklistDialog(Frame owner) {
        super(owner, "Workflow Checklist", false);
        setLayout(new BorderLayout(8, 8));
        checklist.setLayout(new BoxLayout(checklist, BoxLayout.Y_AXIS));
        JScrollPane scroll = new JScrollPane(checklist);
        scroll.setBorder(BorderFactory.createTitledBorder("Network creation checklist"));

        JPanel top = new JPanel(new BorderLayout(4, 4));
        JLabel title = new JLabel("Airspace Network Workflow");
        title.setFont(title.getFont().deriveFont(Font.BOLD));
        top.add(title, BorderLayout.NORTH);
        top.add(summary, BorderLayout.CENTER);
        top.setBorder(BorderFactory.createEmptyBorder(8, 8, 0, 8));
        add(top, BorderLayout.NORTH);
        add(scroll, BorderLayout.CENTER);

        JPanel bottom = new JPanel(new FlowLayout(FlowLayout.RIGHT));
        JButton refresh = new JButton("Refresh");
        refresh.addActionListener(e -> refreshChecklist());
        JButton close = new JButton("Close");
        close.addActionListener(e -> dispose());
        bottom.add(refresh);
        bottom.add(close);
        add(bottom, BorderLayout.SOUTH);

        setSize(620, 720);
        setLocationRelativeTo(owner);
        refreshChecklist();
    }

    private void refreshChecklist() {
        checklist.removeAll();
        sectionCount = 0;
        try {
            populateChecklist();
        } catch (RuntimeException | AssertionError ex) {
            Logging.error(ex);
            summary.setText("Workflow: checklist state could not be read.");
            JLabel error = new JLabel("<html><b>Checklist could not be refreshed.</b><br>"
                    + escapeHtml(ex.getClass().getSimpleName() + ": "
                            + String.valueOf(ex.getMessage()))
                    + "</html>");
            error.setForeground(new Color(177, 18, 31));
            error.setBorder(BorderFactory.createEmptyBorder(12, 12, 12, 12));
            error.setAlignmentX(Component.LEFT_ALIGNMENT);
            checklist.add(error);
        }
        checklist.revalidate();
        checklist.repaint();
    }

    private void populateChecklist() {
        File current = NetworkLayers.currentLayerFile();
        File scenario = NetworkLayers.scenarioRoot(current);
        WorkflowState state = WorkflowState.from(current, scenario);
        summary.setText(state.summary());

        addSection("1. Project Setup");
        addItem(state.ok(current != null), "Network layer is open",
                current == null ? "Open a project in JOSM from the launcher." : current.getName());
        addItem(state.ok(scenario != null), "Layer is inside a project network/ folder",
                scenario == null ? "Save/open the layer under workspace/<project>/network/." : scenario.getAbsolutePath());
        addItem(state.ok(state.fileExists("scenario.json")), "scenario.json exists",
                state.pathText("scenario.json"));
        addItem(state.ok(state.fileExists("config/additional.xml")), "additional.xml exists",
                state.pathText("config/additional.xml"));

        addSection("2. Geometry");
        addItem(state.ok(state.vertiports > 0), "Create vertiports",
                state.vertiports + " vertiport node(s) found.");
        addItem(state.ok(state.corridors > 0), "Create corridors",
                state.corridors + " corridor(s) found.");

        addSection("3. Tags / Attributes");
        addItem(state.ok(state.missingIds == 0 && state.taggedAirspace > 0),
                "ID tags assigned", state.missingIds
                        + " tagged airspace object(s) missing ID tag (node_id / corridor_id / route_id).");
        addItem(state.ok(state.missingTypes == 0 && state.taggedAirspace > 0),
                "Node types assigned", state.missingTypes + " airspace node(s) missing node_type.");
        addItem(state.ok(state.complexCorridors == 0),
                "Corridors auto-split",
                state.complexCorridors == 0
                        ? "No corridor contains an internal topology boundary."
                        : state.complexCorridors + " corridor(s) still require splitting.");
        addButtons(workflowButton(
                "Auto-Split Corridors",
                new AutoSplitCorridorsAction()));
        addSection("4. Smoothing");
        addItem(state.ok(state.hasPreviewOrSmoothedNetwork),
                "Smoothing preview or smoothed network exists",
                state.hasPreviewOrSmoothedNetwork
                        ? "A smoothing output was found for review."
                        : "Configure Corridor Smoothing after corridors exist; it opens the preview.");
        addButtons(
                workflowButton("Configure Smoothing", new ConfigureSmoothingAction()),
                workflowButton("Smoothing Preview", PluginState.smoothingPreviewAction));

        addSection("5. Routes");
        addItem(state.info(state.routes > 0), "Create routes when using route demand",
                state.routes + " route relation(s) found. OD-only simulation can skip this.");
        // No button: a route is created from the map's right-click menu or the
        // Route preset, and how is said ONCE - see ROUTE_AUTHORING_HINT.
        addItem(state.info(true), "Created from the right-click menu or the Route preset",
                HelpLinks.ROUTE_AUTHORING_HINT);

        addSection("6. Demand");
        addItem(state.ok(state.hasOdDemand || state.hasRouteDemand), "Demand streams are defined",
                state.fileExists("config/demand_config.xml")
                        ? "OD=" + state.hasOdDemand + ", route=" + state.hasRouteDemand
                        : state.pathText("config/demand_config.xml"));
        addButtons(workflowButton("Add / Edit Demand", new EditDemandAction()));

        addSection("7. Simulation Config");
        addItem(state.ok(state.simulationConfigReady), "Simulation config references written demand",
                state.simulationConfigReady
                        ? "simulation_config.xml exists and points to demand_config.xml."
                        : state.simulationConfigMessage());
        addButtons(workflowButton("Write Simulation Config", new WriteSimulationConfigAction()));

        addSection("8. Validation");
        addItem(state.info(state.validationReportExists), "Validation report exists",
                state.validationReportExists
                        ? state.validationReport.getAbsolutePath()
                        : "Press JOSM's Validate button (Validation Results) before "
                                + "simulation/export; it writes this report.");
        addButtons(workflowButton("Open Report", new OpenValidationReportAction()));

        addSection("9. Simulation Package");
        addItem(state.ok(state.packageManifestExists), "Export package exists",
                state.packageManifestExists
                        ? state.packageManifest.getAbsolutePath()
                        : state.pathText("export/package/package_manifest.json")
                                + " or the last folder chosen with Export Package");
        addButtons(workflowButton("Export Package", new ExportPackageAction()));
    }

    private JButton workflowButton(String text, Action action) {
        JButton button = new JButton(action);
        button.setText(text);
        return button;
    }

    private void addSection(String title) {
        if (sectionCount > 0) {
            JLabel arrow = new JLabel("\u2193");
            arrow.setFont(arrow.getFont().deriveFont(Font.BOLD, 18f));
            arrow.setForeground(new Color(90, 90, 90));
            arrow.setAlignmentX(Component.LEFT_ALIGNMENT);
            arrow.setBorder(BorderFactory.createEmptyBorder(6, 28, 0, 8));
            checklist.add(arrow);
        }
        JLabel label = new JLabel(title);
        label.setFont(label.getFont().deriveFont(Font.BOLD));
        label.setOpaque(true);
        label.setBackground(new Color(238, 242, 247));
        label.setBorder(BorderFactory.createEmptyBorder(7, 10, 7, 10));
        label.setAlignmentX(Component.LEFT_ALIGNMENT);
        checklist.add(label);
        sectionCount++;
    }

    private void addItem(String status, String label, String detail) {
        JLabel item = new JLabel("<html><b><span style='color:" + statusColor(status) + "'>"
                + escapeHtml(status) + "</span> " + escapeHtml(label)
                + "</b><br><span style='font-size:90%; color:#555555'>"
                + escapeHtml(detail) + "</span></html>");
        item.setBorder(BorderFactory.createEmptyBorder(5, 20, 5, 8));
        item.setAlignmentX(Component.LEFT_ALIGNMENT);
        checklist.add(item);
    }

    private void addButtons(JButton... buttons) {
        JPanel row = new JPanel();
        row.setLayout(new BoxLayout(row, BoxLayout.Y_AXIS));
        for (JButton button : buttons) {
            button.setAlignmentX(Component.LEFT_ALIGNMENT);
            row.add(button);
        }
        row.setBorder(BorderFactory.createEmptyBorder(3, 20, 5, 8));
        row.setAlignmentX(Component.LEFT_ALIGNMENT);
        checklist.add(row);
    }

    private static String escapeHtml(String text) {
        return String.valueOf(text)
                .replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
    }

    private static String statusColor(String status) {
        if ("\u2713".equals(status)) {
            return "#188038";
        }
        if ("\u25CB".equals(status)) {
            return "#B06000";
        }
        return "#5F6368";
    }
}
