package org.loftsim.edit.dialogs;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import javax.swing.JComboBox;
import javax.swing.JTextField;

import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.demand.DemandWriter;

/**
 * Swing helpers shared by the two demand table dialogs.
 */
public final class DemandFormSupport {
    private DemandFormSupport() {
    }

    public static String comboText(JComboBox<String> combo) {
        Object item = combo.getEditor().getItem();
        return String.valueOf(item == null ? "" : item).trim();
    }

    public static void addDemandOption(List<String> pieces, String key, String value) {
        String text = String.valueOf(value == null ? "" : value).trim();
        if (!text.isEmpty()) {
            pieces.add(key + "=" + text);
        }
    }

    public static void highlightOdDemandEndpoints(JComboBox<String> origin, JComboBox<String> destination) {
        OsmDataLayer layer = NetworkLayers.networkDataLayer();
        DataSet ds = layer == null ? null : layer.getDataSet();
        if (ds == null) {
            return;
        }
        Set<String> endpointIds = new LinkedHashSet<>();
        String originId = comboText(origin);
        String destinationId = comboText(destination);
        if (!originId.isBlank()) {
            endpointIds.add(originId);
        }
        if (!destinationId.isBlank()) {
            endpointIds.add(destinationId);
        }
        if (endpointIds.isEmpty()) {
            return;
        }
        List<OsmPrimitive> selected = new ArrayList<>();
        for (Node node : ds.getNodes()) {
            if (node.isDeleted()) {
                continue;
            }
            String nodeId = node.get("node_id");
            if (nodeId != null && endpointIds.contains(nodeId.trim())) {
                selected.add(node);
            }
        }
        if (selected.isEmpty()) {
            return;
        }
        MainApplication.getLayerManager().setActiveLayer(layer);
        ds.setSelected(selected);
        layer.invalidate();
        if (MainApplication.getMap() != null && MainApplication.getMap().mapView != null) {
            MainApplication.getMap().mapView.repaint();
        }
    }

    public static Map<String, String> demandEntryOptions(String[] parts) {
        Map<String, String> options = new HashMap<>();
        for (int i = 1; i < parts.length; i++) {
            int eq = parts[i].indexOf('=');
            if (eq <= 0) {
                continue;
            }
            String key = parts[i].substring(0, eq).trim();
            String value = parts[i].substring(eq + 1).trim();
            if (!key.isEmpty()) {
                options.put(key, value);
            }
        }
        return options;
    }

    public static void applyCommonDemandEntryOptions(
            Map<String, String> options,
            JTextField streamId,
            JComboBox<String> arrivalModel,
            JComboBox<String> arrivalSource,
            JTextField arrivalValue,
            JTextField beginTime,
            JTextField endTime,
            JComboBox<String> vehicleType,
            JComboBox<String> priorityClass,
            JTextField priorityRank) {
        if (options.containsKey("flow_id")) {
            streamId.setText(options.get("flow_id"));
        }
        if (options.containsKey("arrival_model")) {
            arrivalModel.setSelectedItem(options.get("arrival_model"));
        }
        if (options.containsKey("begin")) {
            beginTime.setText(options.get("begin"));
        }
        if (options.containsKey("end")) {
            endTime.setText(options.get("end"));
        }
        if (options.containsKey("vehicle_type")) {
            vehicleType.setSelectedItem(options.get("vehicle_type"));
        }
        if (options.containsKey("priority_class")) {
            priorityClass.setSelectedItem(options.get("priority_class"));
        }
        if (options.containsKey("priority_rank")) {
            priorityRank.setText(options.get("priority_rank"));
        }
        for (String source : DemandWriter.demandArrivalSourceOptions()) {
            if (options.containsKey(source)) {
                arrivalSource.setSelectedItem(source);
                arrivalValue.setText(options.get(source));
                return;
            }
        }
    }

    public static void addCommonDemandOptions(
            List<String> pieces,
            JComboBox<String> arrivalModel,
            JComboBox<String> arrivalSource,
            JTextField arrivalValue,
            JTextField beginTime,
            JTextField endTime,
            JComboBox<String> vehicleType,
            JComboBox<String> priorityClass,
            JTextField priorityRank) {
        addDemandOption(pieces, "arrival_model", comboText(arrivalModel));
        String source = comboText(arrivalSource);
        String value = arrivalValue.getText().trim();
        if (!source.isEmpty() && !"arrival_rate_per_hour".equals(source)) {
            addDemandOption(pieces, source, value);
        }
        addDemandOption(pieces, "begin", beginTime.getText());
        addDemandOption(pieces, "end", endTime.getText());
        addDemandOption(pieces, "vehicle_type", comboText(vehicleType));
        addDemandOption(pieces, "priority_class", comboText(priorityClass));
        addDemandOption(pieces, "priority_rank", priorityRank.getText());
    }
}
