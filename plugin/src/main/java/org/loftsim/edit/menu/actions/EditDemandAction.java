package org.loftsim.edit.menu.actions;

import java.awt.Frame;
import java.awt.event.ActionEvent;
import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.TreeSet;

import javax.swing.JOptionPane;

import org.openstreetmap.josm.command.Command;
import org.openstreetmap.josm.command.SequenceCommand;
import org.openstreetmap.josm.data.UndoRedoHandler;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.gui.MainApplication;

import org.loftsim.edit.HelpLinks;
import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.LayerSnapshots;
import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.demand.DemandWriter;
import org.loftsim.edit.dialogs.DemandMatrixDialog;
import org.loftsim.edit.dialogs.RouteDemandDialog;
import org.loftsim.edit.menu.AirspaceAction;
import org.loftsim.edit.schema.SemanticIds;
import org.loftsim.edit.schema.TagSynchronizers;

public class EditDemandAction extends AirspaceAction {
    public static final int MODE_OD = 0;
    public static final int MODE_ROUTE = 1;

    public EditDemandAction() {
        super("Add / Edit Demand", "Create or edit demand_config.xml for the current scenario.");
    }

    @Override
    public void actionPerformed(ActionEvent e) {
        String[] modes = {
            "OD flow (origin/destination)",
            "Route flow (existing route)",
        };
        int mode = JOptionPane.showOptionDialog(
                MainApplication.getMainFrame(),
                "Choose the demand flow type.\n\n"
                        + "OD flow: define demand by origin and destination.\n\n"
                        + "Route flow: define demand by an existing route.",
                "Add Demand Flow",
                JOptionPane.DEFAULT_OPTION,
                JOptionPane.QUESTION_MESSAGE,
                null,
                modes,
                modes[0]);
        if (mode != MODE_OD && mode != MODE_ROUTE) {
            return;
        }
        editFlows(mode);
    }

    /** Open the flow table dialog for one kind of flow, preserving the
     *  other kind untouched. */
    public void editFlows(int mode) {
        File input = NetworkLayers.requireCurrentLayerFileWithoutSnapshot();
        if (input == null) {
            return;
        }
        File scenario = NetworkLayers.requireScenarioRoot(input);
        if (scenario == null) {
            return;
        }
        File demand = new File(new File(scenario, "config"), "demand_config.xml");
        String flag;
        List<String> entries;
        List<String> preservedOdEntries = new ArrayList<>();
        List<String> preservedRouteEntries = new ArrayList<>();
        if (mode == MODE_OD) {
            flag = "--od=";
            entries = collectOdEntries(scenario);
            preservedRouteEntries = DemandWriter.routeDemandEntries(demand, -1);
        } else {
            flag = "--route=";
            entries = collectRouteEntries(scenario);
            preservedOdEntries = DemandWriter.odDemandEntries(demand, -1);
            preservedRouteEntries = DemandWriter.routeDemandEntries(demand, -1);
        }
        if (entries == null || entries.isEmpty()) {
            return;
        }
        File network = LayerSnapshots.temporaryCurrentNetworkSnapshot(input);
        if (network == null) {
            return;
        }
        List<String> args = new ArrayList<>();
        args.add("write-demand");
        args.add("--output");
        args.add(demand.getAbsolutePath());
        args.add("--network");
        args.add(network.getAbsolutePath());
        for (String entry : preservedOdEntries) {
            args.add("--od=" + entry);
        }
        for (String entry : preservedRouteEntries) {
            args.add("--route=" + entry);
        }
        for (String entry : entries) {
            args.add(flag + entry);
        }
        PythonBridge.runChained(List.of(args));
    }

    /** Gather route demand entries via the route table dialog. Returns null
     *  when the user cancels or the layer has no route relations yet. */
    private List<String> collectRouteEntries(File scenario) {
        List<String> choices = routeChoices();
        if (choices.isEmpty()) {
            JOptionPane.showMessageDialog(
                    MainApplication.getMainFrame(),
                    "No routes with unique Route IDs are available in the airspace network.\n\n"
                            + "Create one: " + HelpLinks.ROUTE_AUTHORING_HINT + "\n"
                            + "Or fix any missing or duplicate route_id tags, then retry.",
                    "Add / Edit Demand",
                    JOptionPane.INFORMATION_MESSAGE);
            return null;
        }
        Frame owner = (Frame) MainApplication.getMainFrame();
        File demand = new File(new File(scenario, "config"), "demand_config.xml");
        RouteDemandDialog dialog = new RouteDemandDialog(owner, choices, DemandWriter.routeDemandEntries(demand, -1));
        dialog.setVisible(true);
        return dialog.getResult();
    }

    /** Distinct, sorted Route IDs from the project's airspace network. */
    private List<String> routeChoices() {
        DataSet ds = NetworkLayers.networkDataSet();
        if (ds == null) {
            return List.of();
        }
        mintMissingRouteIdsBeforeDemand(ds);
        TreeSet<String> sorted = new TreeSet<>();
        TreeSet<String> duplicates = new TreeSet<>();
        int missingIds = 0;
        for (Relation relation : ds.getRelations()) {
            if (relation.isDeleted()) {
                continue;
            }
            if (!SemanticIds.isRouteRelation(relation)) {
                continue;
            }
            String routeId = relation.get("route_id");
            if (routeId != null && !routeId.isBlank()) {
                String value = routeId.trim();
                if (SemanticIds.semanticIdMatches(ds, null, value).size() > 1) {
                    duplicates.add(value);
                    continue;
                }
                if (!sorted.add(value)) {
                    duplicates.add(value);
                }
                continue;
            }
            missingIds++;
        }
        if (missingIds > 0) {
            Log.notify(missingIds
                    + " route relation(s) are missing Route ID. Assign unique route_id tags before editing demand.");
        }
        if (!duplicates.isEmpty()) {
            Log.notify("Route IDs must be globally unique across Nodes, Corridors, "
                    + "and Routes before editing demand: "
                    + String.join(", ", duplicates));
            return List.of();
        }
        return new ArrayList<>(sorted);
    }

    private void mintMissingRouteIdsBeforeDemand(DataSet ds) {
        List<Command> commands = TagSynchronizers.routeIdNormalizationCommands(ds);
        if (commands.isEmpty()) {
            return;
        }
        PluginState.airspaceIdSyncing = true;
        try {
            UndoRedoHandler.getInstance().add(
                    new SequenceCommand("Initialize Route IDs", commands));
        } finally {
            PluginState.airspaceIdSyncing = false;
        }
        Log.notify("Assigned missing route_id tag(s) before editing demand.");
    }

    /** Gather OD entries via the vertiport matrix dialog when the layer has
     *  vertiports, falling back to a free-text prompt otherwise. Returns
     *  null when the user cancels. */
    private List<String> collectOdEntries(File scenario) {
        List<String> choices = vertiportChoices();
        if (!choices.isEmpty()) {
            Frame owner = (Frame) MainApplication.getMainFrame();
            File demand = new File(new File(scenario, "config"), "demand_config.xml");
            DemandMatrixDialog dialog = new DemandMatrixDialog(owner, choices, DemandWriter.odDemandEntries(demand, -1));
            dialog.setVisible(true);
            return dialog.getResult();
        }
        JOptionPane.showMessageDialog(
                MainApplication.getMainFrame(),
                "No vertiports with unique Vertiport IDs are available.\n\n"
                        + "Assign unique node_id tags, then fix any missing or duplicate IDs and retry.",
                "Add / Edit Demand", JOptionPane.INFORMATION_MESSAGE);
        return null;
    }

    /** Distinct, sorted Vertiport IDs (stored as node_id) from the project's airspace network. */
    private List<String> vertiportChoices() {
        DataSet ds = NetworkLayers.networkDataSet();
        if (ds == null) {
            return List.of();
        }
        TreeSet<String> sorted = new TreeSet<>();
        TreeSet<String> duplicates = new TreeSet<>();
        int missingIds = 0;
        for (Node node : ds.getNodes()) {
            if (node.isDeleted() || !"vertiport".equals(node.get("node_type"))) {
                continue;
            }
            String nodeId = node.get("node_id");
            if (nodeId != null && !nodeId.isBlank()) {
                String value = nodeId.trim();
                if (SemanticIds.semanticIdMatches(ds, null, value).size() > 1) {
                    duplicates.add(value);
                    continue;
                }
                if (!sorted.add(value)) {
                    duplicates.add(value);
                }
            } else {
                missingIds++;
            }
        }
        if (missingIds > 0) {
            Log.notify(missingIds
                    + " vertiport(s) are missing Vertiport ID. Assign unique node_id tags before editing demand.");
        }
        if (!duplicates.isEmpty()) {
            Log.notify("Vertiport IDs must be globally unique across Nodes, Corridors, "
                    + "and Routes before editing demand: "
                    + String.join(", ", duplicates));
            return List.of();
        }
        return new ArrayList<>(sorted);
    }

}
