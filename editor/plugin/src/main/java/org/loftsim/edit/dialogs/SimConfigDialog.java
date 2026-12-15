package org.loftsim.edit.dialogs;

import java.awt.Component;
import java.awt.GridBagConstraints;
import java.awt.GridBagLayout;
import java.awt.GridLayout;
import java.awt.Insets;
import java.awt.Window;
import java.util.ArrayList;
import java.util.List;

import javax.swing.BorderFactory;
import javax.swing.BoxLayout;
import javax.swing.JCheckBox;
import javax.swing.JComboBox;
import javax.swing.JLabel;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JSpinner;
import javax.swing.JTextArea;
import javax.swing.JTextField;
import javax.swing.SpinnerNumberModel;
import javax.swing.SwingUtilities;

import org.openstreetmap.josm.gui.MainApplication;

import org.loftsim.edit.config.SimConfigOptions;

/**
 * The Write Simulation Config form; its result is a {@link SimConfigOptions}. Also home to
 * the small section/row layout helpers the smoothing form shares.
 */
public final class SimConfigDialog {
    private SimConfigDialog() {
    }

    public static SimConfigOptions showDialog() {
        // This row picks the STRATEGIC LAYER, not the arrival process. A
        // Poisson arrival rate is a property of demand_config.xml and is
        // authored in the Demand Panel; choosing it here never was a
        // planning decision, which is why its value maps to no strategic
        // model at all. "None" says that plainly.
        String[] modeLabels = {
            "None",
            "4D volume",
            "4D volume optimized",
            "Capacity-limited departure",
            "Element-centric DCB",
            "Element-centric DCB optimized",
        };
        String[] modeValues = {
            "none",
            "4d_volume",
            "4d_volume_opt",
            "capacity_limited_departure",
            "element_centric_dcb",
            "element_centric_dcb_opt",
        };
        JComboBox<String> mode = new JComboBox<>(modeLabels);
        JSpinner planningHorizon = new JSpinner(new SpinnerNumberModel(3600.0, 0.0, 86400.0, 60.0));
        JSpinner totalDuration = new JSpinner(new SpinnerNumberModel(3600.0, 0.2, 86400.0, 60.0));
        JTextField step = new JTextField("", 10);
        JSpinner randomSeed = new JSpinner(new SpinnerNumberModel(2002, 0, Integer.MAX_VALUE, 1));
        JSpinner separationTime = new JSpinner(new SpinnerNumberModel(45.0, 0.0, 86400.0, 5.0));
        JSpinner nodeSeparationTime = new JSpinner(new SpinnerNumberModel(10.0, 0.0, 86400.0, 5.0));
        JSpinner departureSearchStep = new JSpinner(new SpinnerNumberModel(1.0, 0.1, 3600.0, 1.0));
        JSpinner maxDepartureDelay = new JSpinner(new SpinnerNumberModel(900.0, 0.0, 86400.0, 60.0));
        JTextField maxFlights = new JTextField("", 10);
        JSpinner dcbMaxDepartureDelay = new JSpinner(new SpinnerNumberModel(900.0, 0.0, 86400.0, 60.0));
        JTextField dcbMaxFlights = new JTextField("", 10);
        JCheckBox fourdRolling = new JCheckBox("Rolling horizon", true);
        JSpinner fourdReplanInterval = new JSpinner(new SpinnerNumberModel(60.0, 0.1, 86400.0, 10.0));
        JSpinner fourdAnnounceLead = new JSpinner(new SpinnerNumberModel(300.0, 0.0, 86400.0, 30.0));
        JSpinner fourdCommitHorizon = new JSpinner(new SpinnerNumberModel(0.0, 0.0, 86400.0, 30.0));
        JSpinner fourdOptimizeIterations = new JSpinner(new SpinnerNumberModel(240, 0, Integer.MAX_VALUE, 10));
        JSpinner fourdOptimizePatience = new JSpinner(new SpinnerNumberModel(60, 1, Integer.MAX_VALUE, 10));
        JSpinner dcbOptimizeIterations = new JSpinner(new SpinnerNumberModel(240, 0, Integer.MAX_VALUE, 10));
        JSpinner dcbOptimizePatience = new JSpinner(new SpinnerNumberModel(60, 1, Integer.MAX_VALUE, 10));
        JComboBox<String> capacityScope = new JComboBox<>(new String[]{"route_bottleneck", "route", "origin", "resource_path"});
        JSpinner defaultCapacity = new JSpinner(new SpinnerNumberModel(60.0, 0.0, 100000.0, 10.0));
        JSpinner burstWindow = new JSpinner(new SpinnerNumberModel(60.0, 0.2, 86400.0, 10.0));
        JSpinner maxGroundDelay = new JSpinner(new SpinnerNumberModel(600.0, 0.0, 86400.0, 60.0));
        JCheckBox rejectAfterMaxDelay = new JCheckBox("Reject after max delay", true);
        JTextField dcbCapacityPerHour = new JTextField("auto", 10);
        JSpinner dcbCapacityWindow = new JSpinner(new SpinnerNumberModel(300.0, 1.0, 86400.0, 60.0));
        JSpinner dcbHorizon = new JSpinner(new SpinnerNumberModel(900.0, 1.0, 86400.0, 60.0));
        JSpinner dcbReleaseStep = new JSpinner(new SpinnerNumberModel(1.0, 1.0, 3600.0, 1.0));
        JSpinner dcbMeteringInterval = new JSpinner(new SpinnerNumberModel(5.0, 0.5, 86400.0, 1.0));
        JSpinner dcbDefaultSpeed = new JSpinner(new SpinnerNumberModel(10.0, 0.5, 1000.0, 1.0));
        JSpinner dcbOptSmoothingWeight = new JSpinner(new SpinnerNumberModel(0.0, 0.0, 100000.0, 0.1));
        JSpinner dcbOptSpreadTarget = new JSpinner(new SpinnerNumberModel(0.0, 0.0, 100000.0, 0.1));
        JSpinner dcbOptSpreadTolerance = new JSpinner(new SpinnerNumberModel(240.0, 0.0, 86400.0, 30.0));
        JSpinner summaryInterval = new JSpinner(new SpinnerNumberModel(60.0, 0.2, 86400.0, 10.0));
        JSpinner fcdInterval = new JSpinner(new SpinnerNumberModel(1.0, 0.2, 86400.0, 1.0));
        JSpinner corridorInterval = new JSpinner(new SpinnerNumberModel(60.0, 0.2, 86400.0, 10.0));
        JSpinner safetyThreshold = new JSpinner(new SpinnerNumberModel(10.0, 0.0, 10000.0, 1.0));
        // OFF by default, deliberately. Writing every output is not the
        // cheap choice it looks like: fcd_output alone samples every
        // vehicle every second, and the committed sample_demo run produces
        // a 16 MB fcd.xml from 3600 s. Ticking what a run is actually for
        // is a smaller decision than noticing afterwards that six files
        // were written because nobody unticked them. An empty selection is
        // a supported state end to end: the CLI receives `--outputs=`,
        // enabled_outputs resolves to the empty set, and the config carries
        // an empty <output/> that the simulator loads without complaint.
        JCheckBox outSummary = new JCheckBox("summary", false);
        JCheckBox outFcd = new JCheckBox("fcd", false);
        JCheckBox outTripinfo = new JCheckBox("tripinfo", false);
        JCheckBox outSchedule = new JCheckBox("preflight_schedule", false);
        JCheckBox outCorridor = new JCheckBox("corridor_output", false);
        JCheckBox outElement = new JCheckBox("element_output", false);
        JCheckBox outSafety = new JCheckBox("safety_metrics", false);

        JPanel form = new JPanel();
        form.setLayout(new BoxLayout(form, BoxLayout.Y_AXIS));
        form.setBorder(BorderFactory.createEmptyBorder(4, 4, 4, 4));

        JPanel runtimeSection = sectionPanel("Runtime");
        addRow(runtimeSection, "Strategic layer", mode);
        addRow(runtimeSection, "Simulation duration (s)", totalDuration);
        addRow(runtimeSection, "Stepping interval (s, optional)", step);
        addRow(runtimeSection, "Random seed", randomSeed);

        JPanel strategicSection = sectionPanel("Precomputed 4D Schedule");
        addRow(strategicSection, "Planning horizon (s)", planningHorizon);
        addRow(strategicSection, "Corridor separation (s)", separationTime);
        addRow(strategicSection, "Node separation (s)", nodeSeparationTime);
        addRow(strategicSection, "Departure search step (s)", departureSearchStep);
        addRow(strategicSection, "Max departure delay (s)", maxDepartureDelay);
        addRow(strategicSection, "Max scheduled flights (optional)", maxFlights);

        JPanel fourdOptSection = sectionPanel("4D Optimization");
        addRow(fourdOptSection, "Planning mode", fourdRolling);
        addRow(fourdOptSection, "Replan interval (s)", fourdReplanInterval);
        addRow(fourdOptSection, "Announce lead (s)", fourdAnnounceLead);
        addRow(fourdOptSection, "Commit horizon (s)", fourdCommitHorizon);
        addRow(fourdOptSection, "Optimize iterations", fourdOptimizeIterations);
        addRow(fourdOptSection, "Optimize patience", fourdOptimizePatience);

        JPanel capacitySection = sectionPanel("Capacity-Limited Departure");
        addRow(capacitySection, "Capacity scope", capacityScope);
        addRow(capacitySection, "Default capacity (flights/hour)", defaultCapacity);
        addRow(capacitySection, "Burst window (s)", burstWindow);
        addRow(capacitySection, "Max ground delay (s)", maxGroundDelay);
        addRow(capacitySection, "Expiration policy", rejectAfterMaxDelay);

        JPanel dcbSection = sectionPanel("Element-Centric DCB");
        addRow(dcbSection, "Capacity per hour", dcbCapacityPerHour);
        addRow(dcbSection, "Capacity window (s)", dcbCapacityWindow);
        addRow(dcbSection, "Search horizon (s)", dcbHorizon);
        addRow(dcbSection, "Release step (s)", dcbReleaseStep);
        addRow(dcbSection, "Metering interval (s)", dcbMeteringInterval);
        addRow(dcbSection, "Default speed (m/s)", dcbDefaultSpeed);
        addRow(dcbSection, "Max departure delay (s)", dcbMaxDepartureDelay);
        addRow(dcbSection, "Max scheduled flights (optional)", dcbMaxFlights);

        JPanel dcbOptSection = sectionPanel("DCB Optimization");
        addRow(dcbOptSection, "Smoothing weight", dcbOptSmoothingWeight);
        addRow(dcbOptSection, "Spread target", dcbOptSpreadTarget);
        addRow(dcbOptSection, "Spread tolerance (s)", dcbOptSpreadTolerance);
        addRow(dcbOptSection, "Optimize iterations", dcbOptimizeIterations);
        addRow(dcbOptSection, "Optimize patience", dcbOptimizePatience);

        JPanel outputSection = sectionPanel("Output Files");
        // Filled by updateVisibility, not here: preflight_schedule belongs
        // in this grid only for preflight strategic modes, and GridLayout positions
        // children BY INDEX without skipping invisible ones -- hiding the
        // box would leave its cell standing empty in the middle of the
        // grid. The cell has to go, not just its contents.
        JPanel outputChecks = new JPanel(new GridLayout(0, 2, 4, 2));
        addRow(outputSection, "Enabled output sections", outputChecks);
        JPanel summaryRow = addRow(outputSection, "Summary interval (s)", summaryInterval);
        JPanel fcdRow = addRow(outputSection, "FCD interval (s)", fcdInterval);
        JPanel corridorRow = addRow(outputSection, "Corridor output interval (s)", corridorInterval);
        JPanel safetyRow = addRow(outputSection, "Safety separation threshold (m)", safetyThreshold);

        form.add(runtimeSection);
        form.add(strategicSection);
        form.add(fourdOptSection);
        form.add(capacitySection);
        form.add(dcbSection);
        form.add(dcbOptSection);
        form.add(outputSection);

        Runnable updateVisibility = () -> {
            String selectedMode = modeValues[mode.getSelectedIndex()];
            boolean scheduleMode = "4d_volume".equals(selectedMode) || "4d_volume_opt".equals(selectedMode);
            boolean fourdOptMode = "4d_volume_opt".equals(selectedMode);
            boolean dcbMode = "element_centric_dcb".equals(selectedMode) || "element_centric_dcb_opt".equals(selectedMode);
            boolean dcbOptMode = "element_centric_dcb_opt".equals(selectedMode);
            boolean preflightOutputMode = scheduleMode || "element_centric_dcb_opt".equals(selectedMode);
            boolean capacityMode = "capacity_limited_departure".equals(selectedMode);
            strategicSection.setVisible(scheduleMode);
            fourdOptSection.setVisible(fourdOptMode);
            capacitySection.setVisible(capacityMode);
            dcbSection.setVisible(dcbMode);
            dcbOptSection.setVisible(dcbOptMode);
            // setVisible is still set because the output list below reads
            // outSchedule.isVisible() to decide whether preflight_schedule
            // was offered at all; a component that is merely absent from a
            // container still reports isVisible() == true.
            outSchedule.setVisible(preflightOutputMode);
            outputChecks.removeAll();
            outputChecks.add(outSummary);
            outputChecks.add(outFcd);
            outputChecks.add(outTripinfo);
            if (preflightOutputMode) {
                outputChecks.add(outSchedule);
            }
            outputChecks.add(outCorridor);
            outputChecks.add(outElement);
            outputChecks.add(outSafety);
            summaryRow.setVisible(outSummary.isSelected());
            fcdRow.setVisible(outFcd.isSelected());
            corridorRow.setVisible(outCorridor.isSelected());
            safetyRow.setVisible(outSafety.isSelected());
            form.revalidate();
            form.repaint();
            Window window = SwingUtilities.getWindowAncestor(form);
            if (window != null) {
                window.pack();
            }
        };
        mode.addActionListener(event -> updateVisibility.run());
        outSummary.addActionListener(event -> updateVisibility.run());
        outFcd.addActionListener(event -> updateVisibility.run());
        outCorridor.addActionListener(event -> updateVisibility.run());
        outSafety.addActionListener(event -> updateVisibility.run());
        updateVisibility.run();

        int result = JOptionPane.showConfirmDialog(
                MainApplication.getMainFrame(),
                new JScrollPane(form),
                "Write Simulation Config",
                JOptionPane.OK_CANCEL_OPTION,
                JOptionPane.PLAIN_MESSAGE);
        if (result != JOptionPane.OK_OPTION) {
            return null;
        }

        List<String> outputs = new ArrayList<>();
        if (outSummary.isSelected()) outputs.add("summary_output");
        if (outFcd.isSelected()) outputs.add("fcd_output");
        if (outTripinfo.isSelected()) outputs.add("tripinfo_output");
        if (outSchedule.isVisible() && outSchedule.isSelected()) outputs.add("preflight_schedule");
        if (outCorridor.isSelected()) outputs.add("corridor_output");
        if (outElement.isSelected()) outputs.add("element_output");
        if (outSafety.isSelected()) outputs.add("safety_metrics_output");

        String selectedMode = modeValues[mode.getSelectedIndex()];
        boolean selectedDcb = "element_centric_dcb".equals(selectedMode)
                || "element_centric_dcb_opt".equals(selectedMode);
        boolean selectedDcbOpt = "element_centric_dcb_opt".equals(selectedMode);
        return new SimConfigOptions(
                selectedMode,
                ((Number) planningHorizon.getValue()).doubleValue(),
                ((Number) separationTime.getValue()).doubleValue(),
                ((Number) nodeSeparationTime.getValue()).doubleValue(),
                ((Number) departureSearchStep.getValue()).doubleValue(),
                ((Number) (selectedDcb ? dcbMaxDepartureDelay : maxDepartureDelay).getValue()).doubleValue(),
                selectedDcb ? dcbMaxFlights.getText() : maxFlights.getText(),
                fourdRolling.isSelected(),
                ((Number) fourdReplanInterval.getValue()).doubleValue(),
                ((Number) fourdAnnounceLead.getValue()).doubleValue(),
                ((Number) fourdCommitHorizon.getValue()).doubleValue(),
                ((Number) (selectedDcbOpt ? dcbOptimizeIterations : fourdOptimizeIterations).getValue()).intValue(),
                ((Number) (selectedDcbOpt ? dcbOptimizePatience : fourdOptimizePatience).getValue()).intValue(),
                (String) capacityScope.getSelectedItem(),
                ((Number) defaultCapacity.getValue()).doubleValue(),
                ((Number) burstWindow.getValue()).doubleValue(),
                ((Number) maxGroundDelay.getValue()).doubleValue(),
                rejectAfterMaxDelay.isSelected(),
                dcbCapacityPerHour.getText(),
                ((Number) dcbCapacityWindow.getValue()).doubleValue(),
                ((Number) dcbHorizon.getValue()).doubleValue(),
                ((Number) dcbReleaseStep.getValue()).doubleValue(),
                ((Number) dcbMeteringInterval.getValue()).doubleValue(),
                ((Number) dcbDefaultSpeed.getValue()).doubleValue(),
                ((Number) dcbOptSmoothingWeight.getValue()).doubleValue(),
                ((Number) dcbOptSpreadTarget.getValue()).doubleValue(),
                ((Number) dcbOptSpreadTolerance.getValue()).doubleValue(),
                ((Number) totalDuration.getValue()).doubleValue(),
                step.getText(),
                ((Number) randomSeed.getValue()).intValue(),
                String.join(",", outputs),
                ((Number) summaryInterval.getValue()).doubleValue(),
                ((Number) fcdInterval.getValue()).doubleValue(),
                ((Number) corridorInterval.getValue()).doubleValue(),
                ((Number) safetyThreshold.getValue()).doubleValue());
    }

    public static JPanel sectionPanel(String title) {
        JPanel panel = new JPanel(new GridBagLayout());
        panel.setAlignmentX(Component.LEFT_ALIGNMENT);
        panel.setBorder(BorderFactory.createTitledBorder(title));
        return panel;
    }

    public static JPanel addRow(JPanel panel, String label, Component editor) {
        JPanel row = new JPanel(new GridBagLayout());
        row.setAlignmentX(Component.LEFT_ALIGNMENT);
        GridBagConstraints c = new GridBagConstraints();
        c.insets = new Insets(4, 4, 4, 4);
        c.fill = GridBagConstraints.HORIZONTAL;
        c.gridx = 0;
        c.weightx = 0;
        row.add(new JLabel(label), c);
        c.gridx = 1;
        c.weightx = 1;
        row.add(editor, c);

        GridBagConstraints outer = new GridBagConstraints();
        outer.gridx = 0;
        outer.gridy = panel.getComponentCount();
        outer.weightx = 1;
        outer.fill = GridBagConstraints.HORIZONTAL;
        panel.add(row, outer);
        return row;
    }

    public static JTextArea guidanceArea(String text) {
        JTextArea area = new JTextArea(text, 8, 52);
        area.setEditable(false);
        area.setLineWrap(true);
        area.setWrapStyleWord(true);
        area.setOpaque(false);
        area.setBorder(BorderFactory.createEmptyBorder(2, 2, 2, 2));
        return area;
    }
}
