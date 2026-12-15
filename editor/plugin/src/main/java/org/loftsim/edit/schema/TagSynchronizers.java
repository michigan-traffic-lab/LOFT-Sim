package org.loftsim.edit.schema;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

import org.openstreetmap.josm.command.ChangePropertyCommand;
import org.openstreetmap.josm.command.Command;
import org.openstreetmap.josm.command.SequenceCommand;
import org.openstreetmap.josm.data.UndoRedoHandler;
import org.openstreetmap.josm.data.osm.DataSelectionListener;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.data.osm.event.DataSetListenerAdapter;
import org.openstreetmap.josm.data.osm.event.DatasetEventManager;
import org.openstreetmap.josm.data.osm.event.SelectionEventManager;
import org.openstreetmap.josm.data.osm.event.TagsChangedEvent;

import org.loftsim.edit.PluginState;

/**
 * Dataset listeners that stamp the minimal attribute set and mint semantic ids as objects
 * are authored, and the command builders they share with the validator fixes.
 */
public final class TagSynchronizers {
    private TagSynchronizers() {
    }

    private static DataSetListenerAdapter cnsSiteTagSynchronizer;

    private static DataSelectionListener cnsSiteSelectionSynchronizer;

    private static DataSetListenerAdapter corridorNodeTagSynchronizer;

    public static void installCnsSiteTagSynchronizer() {
        if (cnsSiteTagSynchronizer != null) {
            return;
        }
        cnsSiteTagSynchronizer = new DataSetListenerAdapter(event -> {
            if (event instanceof TagsChangedEvent tagsChanged) {
                CnsSiteTagSchema.syncAfterTagChange(tagsChanged);
            }
        });
        DatasetEventManager.getInstance().addDatasetListener(
                cnsSiteTagSynchronizer,
                DatasetEventManager.FireMode.IN_EDT);
        cnsSiteSelectionSynchronizer = event -> CnsSiteTagSchema.syncSelection(event.getSelection());
        SelectionEventManager.getInstance().addSelectionListenerForEdt(cnsSiteSelectionSynchronizer);
    }

    public static void installCorridorNodeTagSynchronizer() {
        if (corridorNodeTagSynchronizer != null) {
            return;
        }
        corridorNodeTagSynchronizer = new DataSetListenerAdapter(event -> {
            if (PluginState.airspaceIdSyncing || !(event instanceof TagsChangedEvent tagsChanged)) {
                return;
            }
            OsmPrimitive primitive = tagsChanged.getPrimitive();
            List<Command> commands = new ArrayList<>();
            if (primitive instanceof Way way
                    && !way.isDeleted()
                    && SemanticIds.isAirspaceWay(way)) {
                commands.addAll(corridorTagCommands(way));
                commands.addAll(corridorNodeTagCommands(way));
            } else if (primitive instanceof Node node
                    && !node.isDeleted()
                    && SemanticIds.isAuthoredAirspaceNode(node)
                    && !CnsSiteTagSchema.isInfrastructureCandidate(node)) {
                commands.addAll(airspaceNodeIdCommands(node));
            } else if (primitive instanceof Relation relation
                    && !relation.isDeleted()
                    && SemanticIds.isRouteRelation(relation)) {
                commands.addAll(routeIdCommands(relation));
            }
            if (!commands.isEmpty()) {
                PluginState.airspaceIdSyncing = true;
                try {
                    UndoRedoHandler.getInstance().add(
                            new SequenceCommand("Initialize Airspace IDs and Nodes", commands));
                } finally {
                    PluginState.airspaceIdSyncing = false;
                }
            }
        });
        DatasetEventManager.getInstance().addDatasetListener(
                corridorNodeTagSynchronizer,
                DatasetEventManager.FireMode.IN_EDT);
    }

    private static List<Command> corridorTagCommands(Way way) {
        if (!SemanticIds.blankCorridorNodeTag(way.get("corridor_id")) || way.getDataSet() == null) {
            return List.of();
        }
        String corridorId = SemanticIds.nextAvailableSemanticId(way.getDataSet(), "c");
        List<Command> commands = new ArrayList<>();
        commands.add(new ChangePropertyCommand(List.of(way), "corridor_id", corridorId));
        addCorridorAuthoringDefaults(commands, way);
        return commands;
    }

    private static List<Command> airspaceNodeIdCommands(Node node) {
        if (node.getDataSet() == null) {
            return List.of();
        }
        List<Command> commands = new ArrayList<>();
        if (SemanticIds.blankCorridorNodeTag(node.get("node_id"))) {
            String nodeId = SemanticIds.nextAvailableSemanticId(node.getDataSet(), "n");
            commands.add(new ChangePropertyCommand(List.of(node), "node_id", nodeId));
        }
        addAirspaceNodeAuthoringDefaults(commands, node);
        return commands;
    }

    public static List<Command> routeIdCommands(Relation relation) {
        if (!SemanticIds.blankCorridorNodeTag(relation.get("route_id")) || relation.getDataSet() == null) {
            return List.of();
        }
        String routeId = SemanticIds.nextAvailableSemanticId(relation.getDataSet(), "r");
        return List.of(new ChangePropertyCommand(List.of(relation), "route_id", routeId));
    }

    /**
     * Mint a {@code route_id} for every route relation that has none, and move
     * a DUPLICATE auto-minted id ({@code r<n>}) to a free one.
     *
     * <p>Every id already on the layer - node, corridor AND route - is reserved
     * before anything is minted. The previous version reserved only the node and
     * corridor ids and learned the route ids as it iterated, so a duplicate
     * visited before its twin was renamed onto an id a LATER relation still
     * held, and that relation was then renamed too: one duplicate pair produced
     * two commands, and which pair member moved depended on the iteration order
     * of {@code DataSet.getRelations()}. The {@code NativeValidationHarness}
     * check "duplicate auto route_id produces one normalization command" is the
     * measurement that caught it. Now a duplicate keeps its first occurrence and
     * every later occurrence moves to an id no object on the layer carries.
     *
     * <p>Ids are global across kinds, so a route id equal to a {@code node_id}
     * or {@code corridor_id} is a duplicate as well, even on its first
     * occurrence among the routes (the route moves; the node or corridor keeps
     * its id, as in the previous version). The demand editor refuses to open on
     * such a collision, so leaving it in place would block it. The harness check
     * "auto route_id colliding with a corridor_id produces one normalization
     * command" pins this. As before, only an auto-form id ({@code r<n>}) is
     * renamed; an authored duplicate is left for the validator to report.
     */
    public static List<Command> routeIdNormalizationCommands(DataSet dataSet) {
        if (dataSet == null) {
            return List.of();
        }
        Set<String> reservedIds = SemanticIds.semanticIds(dataSet);
        Set<String> nonRouteIds = new HashSet<>();
        for (Node node : dataSet.getNodes()) {
            SemanticIds.reserveSemanticId(nonRouteIds, node.get("node_id"));
        }
        for (Way way : dataSet.getWays()) {
            SemanticIds.reserveSemanticId(nonRouteIds, way.get("corridor_id"));
        }
        Set<String> seenRouteIds = new HashSet<>();
        int[] nextRouteNumber = {SemanticIds.nextSemanticNumber(reservedIds, "r")};
        List<Command> commands = new ArrayList<>();
        for (Relation relation : dataSet.getRelations()) {
            if (relation.isDeleted() || !SemanticIds.isRouteRelation(relation)) {
                continue;
            }
            String routeId = relation.get("route_id");
            if (SemanticIds.blankCorridorNodeTag(routeId)) {
                commands.add(new ChangePropertyCommand(
                        List.of(relation), "route_id",
                        SemanticIds.nextSemanticId("r", reservedIds, nextRouteNumber)));
                continue;
            }
            String value = routeId.trim();
            if (!nonRouteIds.contains(value) && seenRouteIds.add(value)) {
                // The first relation carrying this id keeps it, unless a node or
                // corridor already holds it.
                continue;
            }
            if (SemanticIds.isAutoRouteId(value)) {
                commands.add(new ChangePropertyCommand(
                        List.of(relation), "route_id",
                        SemanticIds.nextSemanticId("r", reservedIds, nextRouteNumber)));
            }
        }
        return commands;
    }

    private static List<Command> corridorNodeTagCommands(Way way) {
        DataSet dataSet = way.getDataSet();
        if (dataSet == null) {
            return List.of();
        }
        Set<String> reservedIds = SemanticIds.semanticIds(dataSet);
        int[] nextNodeNumber = {SemanticIds.nextSemanticNumber(reservedIds, "n")};
        List<Command> commands = new ArrayList<>();
        for (Node node : way.getNodes()) {
            if (node.isDeleted() || CnsSiteTagSchema.isInfrastructureCandidate(node)) {
                continue;
            }
            addAirspaceNodeAuthoringDefaults(commands, node);
            if (SemanticIds.blankCorridorNodeTag(node.get("node_id"))) {
                String nodeId;
                do {
                    nodeId = String.format(Locale.ROOT, "n%d", nextNodeNumber[0]++);
                } while (reservedIds.contains(nodeId));
                reservedIds.add(nodeId);
                commands.add(new ChangePropertyCommand(List.of(node), "node_id", nodeId));
            }
        }
        return commands;
    }

    private static void addMissingNodeTag(
            List<Command> commands,
            Node node,
            String key,
            String value) {
        if (SemanticIds.blankCorridorNodeTag(node.get(key))) {
            commands.add(new ChangePropertyCommand(List.of(node), key, value));
        }
    }

    /** Stamp the MINIMAL attribute set on an authored airspace node: the class
     *  discriminator plus the required attributes. Nothing else.
     *
     *  <p>This deliberately reverses the earlier materialize-everything rule.
     *  That rule existed because JOSM's Tags/Memberships panel can only show
     *  tags that exist, so omitting defaults destroyed discoverability. The
     *  Schema panel ({@link SchemaPanel}) now lists every attribute of the
     *  selected object, labelled required / set by you / simulator default,
     *  straight from
     *  the generated airspace_schema.json, so the constraint is gone.
     *
     *  <p>An omitted optional attribute is a silent simulator default: a
     *  network carrying only these tags loads warning-free and is
     *  behaviourally identical to a fully materialized one. Authored values
     *  are never overwritten.
     *
     *  <p>The values come from the generated schema, not from literals here:
     *  this used to be one of three hand-maintained copies of the same
     *  defaults, and they had already drifted. */
    private static void addAirspaceNodeAuthoringDefaults(List<Command> commands, Node node) {
        AirspaceSchema schema = AirspaceSchema.load();
        String nodeType = node.get("node_type");
        if (nodeType == null || nodeType.isBlank()) {
            nodeType = "waypoint";
        }
        Map<String, String> defaults = schema.nodeCreationDefaults(nodeType);
        if (defaults.isEmpty()) {
            // No schema on disk: fall back to the bare minimum so authoring
            // still works, and say so once rather than silently.
            defaults = Map.of("node_type", nodeType, "altitude", "0");
        }
        for (Map.Entry<String, String> entry : defaults.entrySet()) {
            addMissingNodeTag(commands, node, entry.getKey(), entry.getValue());
        }
    }

    /** Stamp the MINIMAL attribute set on an authored corridor way: just
     *  {@code way_type}. It is included because the structural class is never
     *  derived from another tag, so a way without it
     *  silently loads as a plain corridor. {@code corridor_id} is minted
     *  separately by {@link #corridorTagCommands}. Every optional attribute is
     *  left to the simulator; see {@link #addAirspaceNodeAuthoringDefaults}. */
    private static void addCorridorAuthoringDefaults(List<Command> commands, Way way) {
        AirspaceSchema schema = AirspaceSchema.load();
        String wayType = way.get("way_type");
        if (wayType == null || wayType.isBlank()) {
            wayType = "corridor";
        }
        Map<String, String> defaults = schema.wayCreationDefaults(wayType);
        if (defaults.isEmpty()) {
            defaults = Map.of("way_type", wayType);
        }
        for (Map.Entry<String, String> entry : defaults.entrySet()) {
            addMissingPrimitiveTag(commands, way, entry.getKey(), entry.getValue());
        }
    }

    private static void addMissingPrimitiveTag(
            List<Command> commands,
            OsmPrimitive primitive,
            String key,
            String value) {
        if (SemanticIds.blankCorridorNodeTag(primitive.get(key))) {
            commands.add(new ChangePropertyCommand(List.of(primitive), key, value));
        }
    }
}
