package org.loftsim.edit.validation;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;
import java.util.function.Supplier;

import org.openstreetmap.josm.command.ChangePropertyCommand;
import org.openstreetmap.josm.command.Command;
import org.openstreetmap.josm.command.SequenceCommand;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.Way;

import org.loftsim.edit.schema.CnsSiteTagSchema;
import org.loftsim.edit.schema.SemanticIds;

/**
 * Turns a validator finding into the map objects it names and the undoable command that
 * fixes it.
 */
public final class FindingFixes {
    private FindingFixes() {
    }

    /**
     * The objects a {@code mint_ids} finding is about, and the command that
     * fixes them.
     *
     * <p>Layer-wide by design: a missing-id finding cannot name its object -
     * there is no id to name it by - and a duplicate-id finding should be fixed
     * consistently across the shared node/corridor/route namespace. The fix
     * therefore covers every object in the layer that needs a missing or
     * duplicate id normalized, and the finding carries exactly those objects.
     * Carrying them is not cosmetic:
     * {@link org.openstreetmap.josm.data.validation.TestError#isFixable()} is
     * false for an error with no primitives, so a finding without them could
     * never be fixed through JOSM's Fix button.
     *
     * @param ds         the layer to mint into
     * @param targetsOut receives the objects that need an id (may be null)
     * @return the undoable minting command, or null when nothing needs an id
     */
    static Command mintMissingSemanticIdsCommand(DataSet ds, List<OsmPrimitive> targetsOut) {
        Set<String> reservedIds = SemanticIds.semanticIds(ds);
        Set<String> seenIds = new HashSet<>();
        List<Command> commands = new ArrayList<>();
        List<OsmPrimitive> targets = targetsOut == null ? new ArrayList<>() : targetsOut;
        Set<Node> airspaceNodes = new LinkedHashSet<>();
        int[] nextNode = {SemanticIds.nextSemanticNumber(reservedIds, "n")};
        int[] nextCorridor = {SemanticIds.nextSemanticNumber(reservedIds, "c")};
        int[] nextRoute = {SemanticIds.nextSemanticNumber(reservedIds, "r")};
        for (Way way : ds.getWays()) {
            if (way.isDeleted() || !SemanticIds.isAirspaceWay(way)) {
                continue;
            }
            for (Node node : way.getNodes()) {
                if (!node.isDeleted()) {
                    airspaceNodes.add(node);
                }
            }
            addSemanticIdFixIfNeeded(
                    commands, targets, seenIds, reservedIds,
                    way, "corridor_id", "c", nextCorridor);
        }
        for (Node node : ds.getNodes()) {
            if (!node.isDeleted() && SemanticIds.isAuthoredAirspaceNode(node)) {
                airspaceNodes.add(node);
            }
        }
        for (Node node : airspaceNodes) {
            if (CnsSiteTagSchema.isInfrastructureCandidate(node)) {
                continue;
            }
            addSemanticIdFixIfNeeded(
                    commands, targets, seenIds, reservedIds,
                    node, "node_id", "n", nextNode);
        }
        for (Relation relation : ds.getRelations()) {
            if (relation.isDeleted() || !SemanticIds.isRouteRelation(relation)) {
                continue;
            }
            addSemanticIdFixIfNeeded(
                    commands, targets, seenIds, reservedIds,
                    relation, "route_id", "r", nextRoute);
        }
        if (commands.isEmpty()) {
            return null;
        }
        return new SequenceCommand(tr("Normalize Airspace IDs"), commands);
    }

    private static void addSemanticIdFixIfNeeded(
            List<Command> commands,
            List<OsmPrimitive> targets,
            Set<String> seenIds,
            Set<String> reservedIds,
            OsmPrimitive primitive,
            String key,
            String prefix,
            int[] nextNumber) {
        String value = primitive.get(key);
        if (!SemanticIds.blankCorridorNodeTag(value) && seenIds.add(value.trim())) {
            return;
        }
        targets.add(primitive);
        commands.add(new ChangePropertyCommand(
                List.of(primitive), key,
                SemanticIds.nextSemanticId(prefix, reservedIds, nextNumber)));
    }

    /**
     * The objects one validator finding points at, resolved in the layer.
     *
     * <p>The validator names objects by their PUBLIC semantic id (node_id /
     * corridor_id / route_id), never by an internal OSM reference, so this is
     * the one place that turns a finding back into map objects. An empty result
     * means the finding is about the network as a whole (or about ids that do
     * not exist yet), and the native error is then reported without primitives:
     * not clickable, not fixable, still listed.
     *
     * <p>A finding that names several objects (LOFT-V-H34: a pair of corridors)
     * resolves to all of them, in the validator's order, so selecting the row
     * selects the pair and zooming frames both.
     */
    public static List<OsmPrimitive> findingPrimitives(DataSet ds, MessageEntry finding) {
        if (ds == null || finding == null) {
            return List.of();
        }
        if (finding.semanticId != null) {
            return SemanticIds.semanticIdMatches(ds, finding.idTag, finding.semanticId);
        }
        Set<OsmPrimitive> matches = new LinkedHashSet<>();
        for (String[] reference : finding.references) {
            matches.addAll(SemanticIds.semanticIdMatches(ds, reference[0], reference[1]));
        }
        return List.copyOf(matches);
    }

    /**
     * A finding's fix as a Command supplier for
     * {@link org.openstreetmap.josm.data.validation.TestError.Builder#fix},
     * or null when the finding carries no fix this editor can apply.
     *
     * <p>The supplier is called by JOSM when the user presses Fix, and what it
     * returns is run through JOSM's undo stack like any other command - the
     * plugin never touches {@code UndoRedoHandler} itself for a validator fix.
     *
     * @param fixTargets receives the objects the fix will change, for findings
     *                   that name no object of their own ({@code mint_ids})
     */
    public static Supplier<Command> findingFix(DataSet ds, MessageEntry finding, List<OsmPrimitive> fixTargets) {
        if (ds == null || finding == null || !finding.hasFix()) {
            return null;
        }
        if (MessageEntry.FIX_MINT_IDS.equals(finding.fixKind())) {
            List<OsmPrimitive> targets = new ArrayList<>();
            if (mintMissingSemanticIdsCommand(ds, targets) == null) {
                return null;
            }
            if (fixTargets != null) {
                fixTargets.addAll(targets);
            }
            // Re-derived on Fix: the layer may have changed since validation,
            // and a stale command would mint ids that are no longer free.
            return () -> mintMissingSemanticIdsCommand(ds, null);
        }
        if (MessageEntry.FIX_REMOVE_TAG.equals(finding.fixKind())) {
            List<OsmPrimitive> matches = findingPrimitives(ds, finding);
            if (matches.isEmpty()) {
                return null;
            }
            List<String> keys = finding.fixKeys();
            return () -> {
                List<Command> commands = new ArrayList<>();
                for (String key : keys) {
                    commands.add(new ChangePropertyCommand(matches, key, null));
                }
                return commands.isEmpty()
                        ? null
                        : new SequenceCommand(tr("Remove Restated Default Tags"), commands);
            };
        }
        return null;
    }
}
