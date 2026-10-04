package org.loftsim.edit.schema;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.Way;

/**
 * The semantic-id namespace shared by nodes, corridors and routes: what counts as an airspace
 * object, how ids are minted, and how an id is resolved back to map objects.
 */
public final class SemanticIds {
    private SemanticIds() {
    }

    public static List<OsmPrimitive> semanticIdMatches(DataSet ds, String idTag, String semanticId) {
        List<OsmPrimitive> matches = new ArrayList<>();
        if (ds == null || semanticId == null || semanticId.isBlank()) {
            return matches;
        }
        String target = semanticId.trim();
        if (idTag == null || "node_id".equals(idTag) || "semantic_id".equals(idTag)) {
            for (Node node : ds.getNodes()) {
                String value = node.get("node_id");
                if (!node.isDeleted() && value != null && target.equals(value.trim())) {
                    matches.add(node);
                }
            }
        }
        if (idTag == null || "corridor_id".equals(idTag) || "semantic_id".equals(idTag)) {
            for (Way way : ds.getWays()) {
                String value = way.get("corridor_id");
                if (!way.isDeleted() && value != null && target.equals(value.trim())) {
                    matches.add(way);
                }
            }
        }
        if (idTag == null || "route_id".equals(idTag) || "semantic_id".equals(idTag)) {
            for (Relation relation : ds.getRelations()) {
                if (routeMatches(relation, target)) {
                    matches.add(relation);
                }
            }
        }
        return matches;
    }

    public static boolean routeMatches(Relation relation, String routeId) {
        if (relation == null || relation.isDeleted() || routeId == null || routeId.isBlank()) {
            return false;
        }
        String target = routeId.trim();
        // route_id is the ONLY route identity. The retired shared object_id tag
        // is not consulted: the simulator ignores it, and the validator tells the
        // author to replace it with a unique route_id.
        String relationRouteId = relation.get("route_id");
        return relationRouteId != null && target.equals(relationRouteId.trim());
    }

    public static boolean isAutoRouteId(String value) {
        return value != null && value.matches("r\\d+");
    }

    public static boolean isAuthoredAirspaceNode(Node node) {
        return "yes".equals(node.get("airspace")) || !blankCorridorNodeTag(node.get("node_type"));
    }

    public static Set<String> semanticIds(DataSet dataSet) {
        Set<String> ids = new HashSet<>();
        for (Node node : dataSet.getNodes()) {
            reserveSemanticId(ids, node.get("node_id"));
        }
        for (Way way : dataSet.getWays()) {
            reserveSemanticId(ids, way.get("corridor_id"));
        }
        for (Relation relation : dataSet.getRelations()) {
            reserveSemanticId(ids, relation.get("route_id"));
        }
        return ids;
    }

    public static String nextAvailableSemanticId(DataSet dataSet, String prefix) {
        Set<String> reservedIds = semanticIds(dataSet);
        int[] nextNumber = {nextSemanticNumber(reservedIds, prefix)};
        return nextSemanticId(prefix, reservedIds, nextNumber);
    }

    public static int nextSemanticNumber(Set<String> reservedIds, String prefix) {
        int next = 0;
        while (reservedIds.contains(String.format(Locale.ROOT, "%s%d", prefix, next))) {
            next++;
        }
        return next;
    }

    public static String nextSemanticId(
            String prefix,
            Set<String> reservedIds,
            int[] nextNumber) {
        String candidate;
        do {
            candidate = String.format(
                    Locale.ROOT,
                    "%s%d",
                    prefix,
                    nextNumber[0]++);
        } while (reservedIds.contains(candidate));
        reservedIds.add(candidate);
        return candidate;
    }

    public static void reserveSemanticId(Set<String> reservedIds, String value) {
        if (!blankCorridorNodeTag(value)) {
            reservedIds.add(value.trim());
        }
    }

    public static boolean blankCorridorNodeTag(String value) {
        return value == null || value.isBlank();
    }

    /** Simulator way gate: a way is an airspace corridor iff it carries any
     *  of the way_type or corridor_id tags. */
    public static boolean isAirspaceWay(Way way) {
        return way.get("way_type") != null
                || way.get("corridor_id") != null;
    }

    /**
     * The route relation's gate value, from the generated schema.
     *
     * <p>Read through here and never written as a literal: the value is the
     * simulator's ingestion gate, {@code generate_schema.py} derives it from
     * the simulator, and the simulator REJECTS the previous spelling
     * ({@code type=route}, a public OSM transport-route type). A literal at a
     * call site is how the two drifted the last time.
     */
    public static String routeRelationType() {
        return AirspaceSchema.load().routeRelationType();
    }

    /** Whether a primitive is one of our route relations. */
    public static boolean isRouteRelation(OsmPrimitive primitive) {
        return routeRelationType().equals(primitive.get("type"));
    }
}
