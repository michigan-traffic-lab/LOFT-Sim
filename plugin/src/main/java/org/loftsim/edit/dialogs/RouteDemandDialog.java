package org.loftsim.edit.dialogs;

import java.awt.BorderLayout;
import java.awt.Dimension;
import java.awt.FlowLayout;
import java.awt.Frame;
import java.awt.GridBagConstraints;
import java.awt.GridBagLayout;
import java.awt.Insets;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import javax.swing.JButton;
import javax.swing.JComboBox;
import javax.swing.JDialog;
import javax.swing.JLabel;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JTextField;

import org.loftsim.edit.demand.DemandWriter;

/** Modal table for composing route demand rows from the route relations
 *  present in the active layer. Mirrors DemandMatrixDialog, but each row
 *  references a whole route instead of an origin/destination pair. */
public class RouteDemandDialog extends JDialog {
    private final List<String> choices;
    private final List<JComboBox<String>> routes = new ArrayList<>();
    private final List<JTextField> streamIds = new ArrayList<>();
    private final List<JComboBox<String>> arrivalModels = new ArrayList<>();
    private final List<JComboBox<String>> arrivalSources = new ArrayList<>();
    private final List<JTextField> arrivalValues = new ArrayList<>();
    private final List<JTextField> beginTimes = new ArrayList<>();
    private final List<JTextField> endTimes = new ArrayList<>();
    private final List<JComboBox<String>> vehicleTypes = new ArrayList<>();
    private final List<JComboBox<String>> priorityClasses = new ArrayList<>();
    private final List<JTextField> priorityRanks = new ArrayList<>();
    private final JPanel rowsPanel = new JPanel(new GridBagLayout());
    private List<String> result;

    public RouteDemandDialog(Frame owner, List<String> choices, List<String> initialEntries) {
        super(owner, "Route Demand", true);
        this.choices = choices;
        setLayout(new BorderLayout(6, 6));

        add(new JScrollPane(rowsPanel), BorderLayout.CENTER);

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
        south.add(actions, BorderLayout.EAST);
        add(south, BorderLayout.SOUTH);

        addRow();
        rebuild();
        setMinimumSize(new java.awt.Dimension(1120, 300));
        setLocationRelativeTo(owner);
    }

    private void addInitialRows(List<String> initialEntries) {
        Map<String, List<String>> entriesByRoute = new LinkedHashMap<>();
        if (initialEntries != null) {
            for (String entry : initialEntries) {
                String route = routeIdFromDemandEntry(entry);
                if (route.isBlank()) {
                    continue;
                }
                entriesByRoute.computeIfAbsent(route, ignored -> new ArrayList<>()).add(entry);
            }
        }
        Set<String> shownRoutes = new HashSet<>();
        for (String route : choices) {
            List<String> existing = entriesByRoute.get(route);
            if (existing == null || existing.isEmpty()) {
                addRowForRoute(route);
            } else {
                for (String entry : existing) {
                    addRow(entry);
                }
            }
            shownRoutes.add(route);
        }
        for (Map.Entry<String, List<String>> entry : entriesByRoute.entrySet()) {
            if (shownRoutes.contains(entry.getKey())) {
                continue;
            }
            for (String demandEntry : entry.getValue()) {
                addRow(demandEntry);
            }
        }
        if (routes.isEmpty()) {
            addRow();
        }
    }

    private static String routeIdFromDemandEntry(String entry) {
        String[] parts = String.valueOf(entry == null ? "" : entry).split("\\|", 2);
        String main = parts.length == 0 ? "" : parts[0];
        int colon = main.lastIndexOf(':');
        return colon > 0 ? main.substring(0, colon).trim() : "";
    }

    private void addRow() {
        JComboBox<String> route = new JComboBox<>(choices.toArray(new String[0]));
        route.setEditable(true);
        if (!choices.isEmpty()) {
            route.setSelectedIndex(Math.min(routes.size(), choices.size() - 1));
        }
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
        routes.add(route);
        streamIds.add(streamId);
        arrivalModels.add(arrivalModel);
        arrivalSources.add(arrivalSource);
        arrivalValues.add(arrivalValue);
        beginTimes.add(beginTime);
        endTimes.add(endTime);
        vehicleTypes.add(vehicleType);
        priorityClasses.add(priorityClass);
        priorityRanks.add(priorityRank);
    }

    private void addRowForRoute(String routeId) {
        addRow();
        if (!routeId.isBlank()) {
            routes.get(routes.size() - 1).setSelectedItem(routeId);
        }
    }

    private void addRow(String entry) {
        addRow();
        int row = routes.size() - 1;
        String[] parts = entry.split("\\|");
        String main = parts.length == 0 ? "" : parts[0];
        int colon = main.lastIndexOf(':');
        if (colon > 0) {
            routes.get(row).setSelectedItem(main.substring(0, colon).trim());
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
    }

    private void removeRow() {
        int last = routes.size() - 1;
        if (last <= 0) {
            return;
        }
        routes.remove(last);
        streamIds.remove(last);
        arrivalModels.remove(last);
        arrivalSources.remove(last);
        arrivalValues.remove(last);
        beginTimes.remove(last);
        endTimes.remove(last);
        vehicleTypes.remove(last);
        priorityClasses.remove(last);
        priorityRanks.remove(last);
    }

    private void rebuild() {
        rowsPanel.removeAll();
        GridBagConstraints c = new GridBagConstraints();
        c.insets = new Insets(2, 4, 2, 4);
        c.fill = GridBagConstraints.HORIZONTAL;

        String[] headers = {
                "Route",
                "Flow id",
                "Arrival model",
                "Arrival source",
                "Value",
                "Begin s",
                "End s",
                "Vehicle type",
                "Priority",
                "Rank"
        };
        for (int col = 0; col < headers.length; col++) {
            c.gridx = col;
            c.gridy = 0;
            c.weightx = (col == 0) ? 1 : 0;
            rowsPanel.add(new JLabel(headers[col]), c);
        }
        for (int row = 0; row < routes.size(); row++) {
            c.gridy = row + 1;
            c.gridx = 0;
            c.weightx = 1;
            rowsPanel.add(routes.get(row), c);
            c.gridx = 1;
            c.weightx = 0;
            rowsPanel.add(streamIds.get(row), c);
            c.gridx = 2;
            c.weightx = 0;
            rowsPanel.add(arrivalModels.get(row), c);
            c.gridx = 3;
            c.weightx = 0;
            rowsPanel.add(arrivalSources.get(row), c);
            c.gridx = 4;
            c.weightx = 0;
            rowsPanel.add(arrivalValues.get(row), c);
            c.gridx = 5;
            c.weightx = 0;
            rowsPanel.add(beginTimes.get(row), c);
            c.gridx = 6;
            c.weightx = 0;
            rowsPanel.add(endTimes.get(row), c);
            c.gridx = 7;
            c.weightx = 0;
            rowsPanel.add(vehicleTypes.get(row), c);
            c.gridx = 8;
            c.weightx = 0;
            rowsPanel.add(priorityClasses.get(row), c);
            c.gridx = 9;
            c.weightx = 0;
            rowsPanel.add(priorityRanks.get(row), c);
        }
        rowsPanel.revalidate();
        rowsPanel.repaint();
        pack();
    }

    private void onOk() {
        List<String> entries = new ArrayList<>();
        for (int row = 0; row < routes.size(); row++) {
            String route = String.valueOf(routes.get(row).getEditor().getItem()).trim();
            String rate = arrivalValues.get(row).getText().trim();
            if (route.isEmpty() || rate.isEmpty()) {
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
            String suffix = pieces.isEmpty() ? "" : "|" + String.join("|", pieces);
            entries.add(route + ":" + rate + suffix);
        }
        if (entries.isEmpty()) {
            JOptionPane.showMessageDialog(this,
                    "Fill at least one complete row (route, flights/hour).",
                    "Route Demand", JOptionPane.WARNING_MESSAGE);
            return;
        }
        result = entries;
        dispose();
    }

    public List<String> getResult() {
        return result;
    }
}
