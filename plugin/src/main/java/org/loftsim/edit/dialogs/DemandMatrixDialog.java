package org.loftsim.edit.dialogs;

import java.awt.BorderLayout;
import java.awt.Dimension;
import java.awt.FlowLayout;
import java.awt.Font;
import java.awt.Frame;
import java.awt.GridBagConstraints;
import java.awt.GridBagLayout;
import java.awt.Insets;
import java.awt.event.ActionListener;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import javax.swing.JButton;
import javax.swing.JComboBox;
import javax.swing.JDialog;
import javax.swing.JLabel;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JTextField;

import org.loftsim.edit.demand.DemandWriter;

/** Modal table for composing origin/destination demand rows from the
 *  vertiports present in the active layer. */
public class DemandMatrixDialog extends JDialog {
    private final List<String> choices;
    private final List<JComboBox<String>> origins = new ArrayList<>();
    private final List<JComboBox<String>> destinations = new ArrayList<>();
    private final List<JTextField> streamIds = new ArrayList<>();
    private final List<JComboBox<String>> arrivalModels = new ArrayList<>();
    private final List<JComboBox<String>> arrivalSources = new ArrayList<>();
    private final List<JTextField> arrivalValues = new ArrayList<>();
    private final List<JTextField> beginTimes = new ArrayList<>();
    private final List<JTextField> endTimes = new ArrayList<>();
    private final List<JComboBox<String>> vehicleTypes = new ArrayList<>();
    private final List<JComboBox<String>> priorityClasses = new ArrayList<>();
    private final List<JTextField> priorityRanks = new ArrayList<>();
    private final List<JComboBox<String>> routingModes = new ArrayList<>();
    private final List<JTextField> routeOptions = new ArrayList<>();
    private final JPanel rowsPanel = new JPanel(new GridBagLayout());
    private List<String> result;

    public DemandMatrixDialog(Frame owner, List<String> choices, List<String> initialEntries) {
        super(owner, "Demand Matrix", true);
        this.choices = choices;
        setLayout(new BorderLayout(6, 6));

        add(new JScrollPane(rowsPanel), BorderLayout.CENTER);

        JPanel controls = new JPanel(new FlowLayout(FlowLayout.LEFT));
        JButton addRow = new JButton("Add Row");
        addRow.addActionListener(e -> {
            addRow();
            rebuild();
        });
        JButton removeRow = new JButton("Remove Row");
        removeRow.addActionListener(e -> {
            removeRow();
            rebuild();
        });
        controls.add(addRow);
        controls.add(removeRow);

        JPanel actions = new JPanel(new FlowLayout(FlowLayout.RIGHT));
        JButton ok = new JButton("Save Demand");
        ok.addActionListener(e -> onOk());
        JButton cancel = new JButton("Cancel");
        cancel.addActionListener(e -> {
            result = null;
            dispose();
        });
        actions.add(cancel);
        actions.add(ok);

        JPanel south = new JPanel(new BorderLayout());
        south.add(controls, BorderLayout.WEST);
        south.add(actions, BorderLayout.EAST);
        add(south, BorderLayout.SOUTH);

        if (initialEntries == null || initialEntries.isEmpty()) {
            addRow();
        } else {
            for (String entry : initialEntries) {
                addRow(entry);
            }
        }
        rebuild();
        if (!origins.isEmpty()) {
            DemandFormSupport.highlightOdDemandEndpoints(origins.get(0), destinations.get(0));
        }
        setMinimumSize(new java.awt.Dimension(1320, 300));
        setLocationRelativeTo(owner);
    }

    private void addRow() {
        JComboBox<String> origin = new JComboBox<>(choices.toArray(new String[0]));
        JComboBox<String> destination = new JComboBox<>(choices.toArray(new String[0]));
        origin.setEditable(true);
        destination.setEditable(true);
        if (!choices.isEmpty()) {
            origin.setSelectedIndex(0);
            destination.setSelectedIndex(choices.size() > 1 ? 1 : 0);
        }
        ActionListener endpointHighlighter = e -> DemandFormSupport.highlightOdDemandEndpoints(origin, destination);
        origin.addActionListener(endpointHighlighter);
        destination.addActionListener(endpointHighlighter);
        JComboBox<String> arrivalModel = new JComboBox<>(DemandWriter.demandArrivalModelOptions());
        arrivalModel.setEditable(true);
        arrivalModel.setSelectedItem("poisson");
        JComboBox<String> arrivalSource = new JComboBox<>(DemandWriter.demandArrivalSourceOptions());
        arrivalSource.setEditable(true);
        arrivalSource.setSelectedItem("arrival_rate_per_hour");
        JTextField arrivalValue = new JTextField("20", 7);
        JTextField beginTime = new JTextField("0", 6);
        JTextField endTime = new JTextField("", 6);
        JTextField streamId = new JTextField("", 10);
        JComboBox<String> vehicleType = new JComboBox<>(DemandWriter.DEMAND_VEHICLE_TYPE_OPTIONS);
        vehicleType.setEditable(true);
        vehicleType.setSelectedItem("hybrid");
        JComboBox<String> priorityClass = new JComboBox<>(DemandWriter.DEMAND_PRIORITY_CLASS_OPTIONS);
        priorityClass.setEditable(true);
        priorityClass.setSelectedItem("regular");
        JTextField priorityRank = new JTextField("0", 4);
        JComboBox<String> routingMode = new JComboBox<>(DemandWriter.demandRoutingModeOptions());
        routingMode.setEditable(true);
        routingMode.setSelectedItem("shortest_path");
        JTextField routeOption = new JTextField("", 16);
        origins.add(origin);
        destinations.add(destination);
        streamIds.add(streamId);
        arrivalModels.add(arrivalModel);
        arrivalSources.add(arrivalSource);
        arrivalValues.add(arrivalValue);
        beginTimes.add(beginTime);
        endTimes.add(endTime);
        vehicleTypes.add(vehicleType);
        priorityClasses.add(priorityClass);
        priorityRanks.add(priorityRank);
        routingModes.add(routingMode);
        routeOptions.add(routeOption);
    }

    private void addRow(String entry) {
        addRow();
        int row = origins.size() - 1;
        String[] parts = entry.split("\\|");
        String main = parts.length == 0 ? "" : parts[0];
        int arrow = main.indexOf("->");
        int colon = main.lastIndexOf(':');
        if (arrow > 0 && colon > arrow) {
            origins.get(row).setSelectedItem(main.substring(0, arrow).trim());
            destinations.get(row).setSelectedItem(main.substring(arrow + 2, colon).trim());
            arrivalValues.get(row).setText(main.substring(colon + 1).trim());
        }
        Map<String, String> options = DemandFormSupport.demandEntryOptions(parts);
        DemandFormSupport.applyCommonDemandEntryOptions(
                options,
                streamIds.get(row),
                arrivalModels.get(row),
                arrivalSources.get(row),
                arrivalValues.get(row),
                beginTimes.get(row),
                endTimes.get(row),
                vehicleTypes.get(row),
                priorityClasses.get(row),
                priorityRanks.get(row));
        if (options.containsKey("routing_mode")) {
            routingModes.get(row).setSelectedItem(options.get("routing_mode"));
        }
        if (options.containsKey("route_distribution")) {
            routeOptions.get(row).setText(options.get("route_distribution"));
        } else if (options.containsKey("routes")) {
            routeOptions.get(row).setText(options.get("routes"));
        } else if (options.containsKey("route")) {
            routeOptions.get(row).setText(options.get("route"));
        }
    }

    private void removeRow() {
        int last = origins.size() - 1;
        if (last <= 0) {
            return;
        }
        origins.remove(last);
        destinations.remove(last);
        streamIds.remove(last);
        arrivalModels.remove(last);
        arrivalSources.remove(last);
        arrivalValues.remove(last);
        beginTimes.remove(last);
        endTimes.remove(last);
        vehicleTypes.remove(last);
        priorityClasses.remove(last);
        priorityRanks.remove(last);
        routingModes.remove(last);
        routeOptions.remove(last);
    }

    private void rebuild() {
        rowsPanel.removeAll();
        GridBagConstraints c = new GridBagConstraints();
        c.insets = new Insets(2, 4, 2, 4);
        c.fill = GridBagConstraints.HORIZONTAL;

        String[] headers = {
                "Origin",
                "Destination",
                "Flow id",
                "Arrival model",
                "Arrival source",
                "Value",
                "Begin s",
                "End s",
                "Vehicle type",
                "Priority",
                "Rank",
                "Routing",
                "Route ID(s) / distribution"
        };
        // The flow record's one-of groups, rendered as a "choose one"
        // banner. This dialog authors the OD path choice; the arrival
        // choice is the Arrival source column.
        String banner = DemandWriter.flowOneOfBanner();
        if (!banner.isEmpty()) {
            c.gridx = 0;
            c.gridy = 0;
            c.gridwidth = headers.length;
            JLabel bannerLabel = new JLabel(banner);
            bannerLabel.setFont(bannerLabel.getFont().deriveFont(Font.ITALIC));
            rowsPanel.add(bannerLabel, c);
            c.gridwidth = 1;
        }
        for (int col = 0; col < headers.length; col++) {
            c.gridx = col;
            c.gridy = 1;
            c.weightx = (col == 0 || col == 1 || col == 12) ? 1 : 0;
            rowsPanel.add(new JLabel(headers[col]), c);
        }
        for (int row = 0; row < origins.size(); row++) {
            c.gridy = row + 2;
            c.gridx = 0;
            c.weightx = 1;
            rowsPanel.add(origins.get(row), c);
            c.gridx = 1;
            c.weightx = 1;
            rowsPanel.add(destinations.get(row), c);
            c.gridx = 2;
            c.weightx = 0;
            rowsPanel.add(streamIds.get(row), c);
            c.gridx = 3;
            c.weightx = 0;
            rowsPanel.add(arrivalModels.get(row), c);
            c.gridx = 4;
            c.weightx = 0;
            rowsPanel.add(arrivalSources.get(row), c);
            c.gridx = 5;
            c.weightx = 0;
            rowsPanel.add(arrivalValues.get(row), c);
            c.gridx = 6;
            c.weightx = 0;
            rowsPanel.add(beginTimes.get(row), c);
            c.gridx = 7;
            c.weightx = 0;
            rowsPanel.add(endTimes.get(row), c);
            c.gridx = 8;
            c.weightx = 0;
            rowsPanel.add(vehicleTypes.get(row), c);
            c.gridx = 9;
            c.weightx = 0;
            rowsPanel.add(priorityClasses.get(row), c);
            c.gridx = 10;
            c.weightx = 0;
            rowsPanel.add(priorityRanks.get(row), c);
            c.gridx = 11;
            c.weightx = 0;
            rowsPanel.add(routingModes.get(row), c);
            c.gridx = 12;
            c.weightx = 1;
            rowsPanel.add(routeOptions.get(row), c);
        }
        rowsPanel.revalidate();
        rowsPanel.repaint();
        pack();
    }

    private void onOk() {
        List<String> entries = new ArrayList<>();
        for (int row = 0; row < origins.size(); row++) {
            String origin = String.valueOf(origins.get(row).getEditor().getItem()).trim();
            String destination = String.valueOf(destinations.get(row).getEditor().getItem()).trim();
            String rate = arrivalValues.get(row).getText().trim();
            if (origin.isEmpty() || destination.isEmpty() || rate.isEmpty()) {
                continue;
            }
            List<String> pieces = new ArrayList<>();
            DemandFormSupport.addDemandOption(pieces, "flow_id", streamIds.get(row).getText());
            DemandFormSupport.addCommonDemandOptions(
                    pieces,
                    arrivalModels.get(row),
                    arrivalSources.get(row),
                    arrivalValues.get(row),
                    beginTimes.get(row),
                    endTimes.get(row),
                    vehicleTypes.get(row),
                    priorityClasses.get(row),
                    priorityRanks.get(row));
            String routingMode = DemandFormSupport.comboText(routingModes.get(row));
            if (!routingMode.isEmpty()) {
                pieces.add("routing_mode=" + routingMode);
                String routeText = routeOptions.get(row).getText().trim();
                if (!routeText.isEmpty()) {
                    if ("route_distribution".equals(routingMode)) {
                        pieces.add("route_distribution=" + routeText);
                    } else if (routeText.contains(",")) {
                        pieces.add("routes=" + routeText);
                    } else {
                        pieces.add("route=" + routeText);
                    }
                }
            }
            String suffix = pieces.isEmpty() ? "" : "|" + String.join("|", pieces);
            entries.add(origin + "->" + destination + ":" + rate + suffix);
        }
        if (entries.isEmpty()) {
            JOptionPane.showMessageDialog(this,
                    "Fill at least one complete row (origin, destination, flights/hour).",
                    "Demand Matrix", JOptionPane.WARNING_MESSAGE);
            return;
        }
        result = entries;
        dispose();
    }

    public List<String> getResult() {
        return result;
    }
}
