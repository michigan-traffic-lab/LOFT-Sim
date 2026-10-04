package org.loftsim.edit.menu.actions;

import java.awt.event.ActionEvent;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.openstreetmap.josm.command.ChangePropertyCommand;
import org.openstreetmap.josm.command.Command;
import org.openstreetmap.josm.command.SequenceCommand;
import org.openstreetmap.josm.command.SplitWayCommand;
import org.openstreetmap.josm.data.UndoRedoHandler;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.menu.AirspaceAction;
import org.loftsim.edit.schema.SemanticIds;

public class AutoSplitCorridorsAction extends AirspaceAction {
    private static final Set<String> TOPOLOGY_NODE_TYPES =
            Set.of("intersection", "diverging_point", "vertiport", "cont_site");

    public AutoSplitCorridorsAction() {
        super("Auto-Split Corridors",
                "Split corridors at shared, intersection, diverging and vertiport nodes, "
                        + "assigning each segment a stable corridor_id.");
    }

    @Override
    public void actionPerformed(ActionEvent e) {
        OsmDataLayer layer = NetworkLayers.networkDataLayer();
        if (layer == null) {
            Log.notify("Open the airspace network layer first.");
            return;
        }
        try {
            DataSet dataSet = layer.getDataSet();
            List<Way> corridorWays = corridorWays(dataSet);
            Map<Node, Integer> usageCounts = corridorNodeUsageCounts(corridorWays);
            Set<String> reservedIds = SemanticIds.semanticIds(dataSet);
            int[] nextCorridorNumber = {
                    SemanticIds.nextSemanticNumber(reservedIds, "c")
            };
            int splitWays = 0;
            int createdWays = 0;
            int failedWays = 0;

            for (Way way : corridorWays) {
                if (way.isDeleted()) {
                    continue;
                }
                SplitResult result = splitOneWay(
                        dataSet, way, usageCounts, reservedIds, nextCorridorNumber);
                if (result.failed) {
                    failedWays++;
                } else if (result.split) {
                    splitWays++;
                    createdWays += result.createdWays;
                }
            }

            if (splitWays == 0 && failedWays == 0) {
                Log.notify("All corridors are already split.");
            } else {
                String message = "Auto-split " + splitWays + " corridor(s); created "
                        + createdWays + " independent corridor segment(s).";
                if (failedWays > 0) {
                    message += " Skipped " + failedWays + " corridor(s); see the JOSM log.";
                }
                Log.notify(message);
            }
            PluginState.refreshSidePanels();
        } catch (Exception | Error ex) {
            Logging.warn("Auto-Split Corridors failed: " + ex);
            Logging.debug(ex);
            Log.notify("Auto-Split Corridors could not finish; see the JOSM log.");
        }
    }

    public static int countWaysRequiringSplit(DataSet dataSet) {
        if (dataSet == null) {
            return 0;
        }
        List<Way> ways = corridorWays(dataSet);
        Map<Node, Integer> usageCounts = corridorNodeUsageCounts(ways);
        int count = 0;
        for (Way way : ways) {
            try {
                if (!way.isDeleted() && !splitNodesForWay(way, usageCounts).isEmpty()) {
                    count++;
                }
            } catch (RuntimeException | AssertionError ex) {
                Logging.warn("Workflow checklist skipped auto-split scan for way "
                        + way.getUniqueId() + ": " + ex);
            }
        }
        return count;
    }

    private static SplitResult splitOneWay(
            DataSet dataSet,
            Way way,
            Map<Node, Integer> usageCounts,
            Set<String> reservedIds,
            int[] nextCorridorNumber) {
        try {
            List<Node> splitNodes = splitNodesForWay(way, usageCounts);
            if (splitNodes.isEmpty()) {
                return SplitResult.noop();
            }
            List<List<Node>> chunks = SplitWayCommand.buildSplitChunks(way, splitNodes);
            if (chunks.size() <= 1) {
                return SplitResult.noop();
            }
            SplitWayCommand split = SplitWayCommand.splitWay(
                    way,
                    chunks,
                    dataSet.getSelected(),
                    SplitWayCommand.Strategy.keepFirstChunk());
            if (split == null) {
                return SplitResult.noop();
            }

            List<Command> commands = new ArrayList<>();
            commands.add(split);
            String baseCorridorId = way.get("corridor_id");
            if (SemanticIds.blankCorridorNodeTag(baseCorridorId)) {
                baseCorridorId = SemanticIds.nextSemanticId(
                        "c", reservedIds, nextCorridorNumber);
                commands.add(new ChangePropertyCommand(
                        List.of(way),
                        "corridor_id",
                        baseCorridorId));
            }
            int createdWays = 0;
            for (Way newWay : split.getNewWays()) {
                if (newWay == way) {
                    continue;
                }
                String newCorridorId = SemanticIds.nextSemanticId(
                        "c", reservedIds, nextCorridorNumber);
                commands.add(new ChangePropertyCommand(
                        List.of(newWay),
                        "corridor_id",
                        newCorridorId));
                createdWays++;
            }
            UndoRedoHandler.getInstance().add(
                    new SequenceCommand("Auto-Split Corridors", commands));
            return SplitResult.split(createdWays);
        } catch (Exception | Error ex) {
            Logging.warn("Auto-Split Corridors skipped way " + way.getUniqueId() + ": " + ex);
            Logging.debug(ex);
            return SplitResult.failed();
        }
    }

    public static class SplitResult {
        final boolean split;
        final boolean failed;
        final int createdWays;

        private SplitResult(boolean split, boolean failed, int createdWays) {
            this.split = split;
            this.failed = failed;
            this.createdWays = createdWays;
        }

        static SplitResult noop() {
            return new SplitResult(false, false, 0);
        }

        static SplitResult split(int createdWays) {
            return new SplitResult(true, false, createdWays);
        }

        static SplitResult failed() {
            return new SplitResult(false, true, 0);
        }
    }

    private static List<Way> corridorWays(DataSet dataSet) {
        List<Way> ways = new ArrayList<>();
        for (Way way : dataSet.getWays()) {
            if (!way.isDeleted() && SemanticIds.isAirspaceWay(way)) {
                ways.add(way);
            }
        }
        return ways;
    }

    private static Map<Node, Integer> corridorNodeUsageCounts(List<Way> ways) {
        Map<Node, Integer> counts = new HashMap<>();
        for (Way way : ways) {
            for (Node node : way.getNodes()) {
                counts.merge(node, 1, Integer::sum);
            }
        }
        return counts;
    }

    private static List<Node> splitNodesForWay(
            Way way,
            Map<Node, Integer> usageCounts) {
        List<Node> nodes = way.getNodes();
        List<Node> splitNodes = new ArrayList<>();
        for (int index = 1; index < nodes.size() - 1; index++) {
            Node node = nodes.get(index);
            boolean shared = usageCounts.getOrDefault(node, 0) > 1;
            boolean topologyNode = TOPOLOGY_NODE_TYPES.contains(node.get("node_type"));
            if (shared || topologyNode) {
                splitNodes.add(node);
            }
        }
        return splitNodes;
    }

}
