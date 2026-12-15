package org.loftsim.edit.panels;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.data.osm.visitor.BoundingXYVisitor;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.demand.DemandMirrorLayer;
import org.loftsim.edit.demand.DemandMirrorService;
import org.loftsim.edit.schema.AirspaceSchema;
import org.loftsim.edit.schema.SemanticIds;

/**
 * The Locate panel's search: every locatable id on the open layers, and the jump to one.
 */
public final class Locator {
    private Locator() {
    }

    /** How many IDs one menu holds before it is split into labelled ranges. */
    public static final int ID_MENU_CHUNK = 25;

    /** One kind of locatable ID, as one submenu of the Locate panel's ID list. */
    public record IdGroup(String label, List<String> ids) {}

    /**
     * Every semantic ID the Locate panel can jump to, grouped by the tag that
     * classifies it: {@code node_type} for nodes, {@code way_type} for ways,
     * then routes and demand flows.
     *
     * <p>The group ORDER comes from the generated schema, not from a list
     * written here, so a simulator-side vocabulary change reaches this menu by
     * regenerating {@code airspace_schema.json}. A value the schema does
     * not know still gets its own group rather than being dropped: an object
     * carrying an unrecognized {@code node_type} is exactly the object someone
     * opens this panel to find.
     */
    public static List<IdGroup> locatableIdGroups() {
        AirspaceSchema schema = AirspaceSchema.load();
        Map<String, Set<String>> byKind = new LinkedHashMap<>();
        for (String type : schema.nodeTypes()) {
            byKind.computeIfAbsent(type, k -> new TreeSet<>(Locator::compareIds));
        }
        for (String type : schema.siteTypes()) {
            byKind.computeIfAbsent(type, k -> new TreeSet<>(Locator::compareIds));
        }
        for (String type : schema.wayTypes()) {
            byKind.computeIfAbsent(type, k -> new TreeSet<>(Locator::compareIds));
        }

        for (OsmDataLayer layer : locateSearchLayers()) {
            DataSet ds = layer.getDataSet();
            if (ds == null) {
                continue;
            }
            for (Node node : ds.getNodes()) {
                if (!node.isDeleted()) {
                    collectId(byKind, trimTag(node, "node_type"), "untyped node", trimTag(node, "node_id"));
                }
            }
            for (Way way : ds.getWays()) {
                if (!way.isDeleted()) {
                    collectId(byKind, trimTag(way, "way_type"), "untyped way", trimTag(way, "corridor_id"));
                }
            }
            for (Relation relation : ds.getRelations()) {
                if (!relation.isDeleted()) {
                    collectId(byKind, "route", "route", trimTag(relation, "route_id"));
                }
            }
        }

        List<IdGroup> groups = new ArrayList<>();
        for (Map.Entry<String, Set<String>> entry : byKind.entrySet()) {
            if (!entry.getValue().isEmpty()) {
                groups.add(new IdGroup(entry.getKey(), new ArrayList<>(entry.getValue())));
            }
        }

        if (PluginState.demandMirrorLayer != null) {
            DemandMirrorService.refreshDemandMirror();
            Set<String> flows = new TreeSet<>(Locator::compareIds);
            for (OsmPrimitive primitive : PluginState.demandMirrorFlows.keySet()) {
                if (!primitive.isDeleted()) {
                    String flowId = trimTag(primitive, "flow_id");
                    if (!flowId.isEmpty()) {
                        flows.add(flowId);
                    }
                }
            }
            if (!flows.isEmpty()) {
                groups.add(new IdGroup("flow", new ArrayList<>(flows)));
            }
        }
        return groups;
    }

    private static void collectId(
            Map<String, Set<String>> byKind, String kind, String fallbackKind, String id) {
        if (id == null || id.isEmpty()) {
            return;
        }
        String key = kind == null || kind.isBlank() ? fallbackKind : kind;
        byKind.computeIfAbsent(key, k -> new TreeSet<>(Locator::compareIds)).add(id);
    }

    /**
     * Orders IDs the way a person reads them, so {@code n2} sorts before
     * {@code n10} instead of after it. Plain lexicographic order puts the
     * minted {@code n0..n12} / {@code c0..c12} sequences in an order no one
     * scanning the menu would predict.
     */
    private static int compareIds(String a, String b) {
        int i = 0;
        int j = 0;
        while (i < a.length() && j < b.length()) {
            char ca = a.charAt(i);
            char cb = b.charAt(j);
            if (Character.isDigit(ca) && Character.isDigit(cb)) {
                int si = i;
                int sj = j;
                while (i < a.length() && Character.isDigit(a.charAt(i))) {
                    i++;
                }
                while (j < b.length() && Character.isDigit(b.charAt(j))) {
                    j++;
                }
                String na = a.substring(si, i).replaceFirst("^0+(?=.)", "");
                String nb = b.substring(sj, j).replaceFirst("^0+(?=.)", "");
                if (na.length() != nb.length()) {
                    return na.length() - nb.length();
                }
                int numeric = na.compareTo(nb);
                if (numeric != 0) {
                    return numeric;
                }
            } else {
                int cmp = Character.compare(Character.toLowerCase(ca), Character.toLowerCase(cb));
                if (cmp != 0) {
                    return cmp;
                }
                i++;
                j++;
            }
        }
        int remaining = (a.length() - i) - (b.length() - j);
        // Never return 0 for two different strings: these comparators back
        // TreeSets, which would silently drop one of the two IDs.
        return remaining != 0 ? remaining : a.compareTo(b);
    }

    public record LocateResult(boolean found, String message) {}

    public static LocateResult locateById(String id) {
        String target = id == null ? "" : id.trim();
        if (target.isBlank()) {
            return new LocateResult(false, "Enter an ID first.");
        }
        for (OsmDataLayer layer : locateSearchLayers()) {
            List<OsmPrimitive> matches = semanticIdMatchesInLayer(layer.getDataSet(), target);
            if (!matches.isEmpty()) {
                selectAndZoom(layer, matches);
                String plural = matches.size() == 1 ? "" : "s";
                return new LocateResult(true,
                        "Located " + matches.size() + " object" + plural + " for ID " + target + ".");
            }
        }
        LocateResult flow = locateFlowById(target);
        if (flow.found) {
            return flow;
        }
        return new LocateResult(false, "No LOFT object found for ID " + target + ".");
    }

    private static List<OsmDataLayer> locateSearchLayers() {
        List<OsmDataLayer> layers = new ArrayList<>();
        OsmDataLayer network = NetworkLayers.networkDataLayer();
        if (network != null) {
            layers.add(network);
        }
        for (OsmDataLayer layer : MainApplication.getLayerManager().getLayersOfType(OsmDataLayer.class)) {
            if (layer instanceof DemandMirrorLayer || layers.contains(layer)) {
                continue;
            }
            layers.add(layer);
        }
        return layers;
    }

    private static List<OsmPrimitive> semanticIdMatchesInLayer(DataSet ds, String target) {
        List<OsmPrimitive> matches = new ArrayList<>();
        if (ds == null || target == null || target.isBlank()) {
            return matches;
        }
        for (Node node : ds.getNodes()) {
            if (!node.isDeleted() && target.equals(trimTag(node, "node_id"))) {
                matches.add(node);
            }
        }
        for (Way way : ds.getWays()) {
            if (!way.isDeleted() && target.equals(trimTag(way, "corridor_id"))) {
                matches.add(way);
            }
        }
        for (Relation relation : ds.getRelations()) {
            if (SemanticIds.routeMatches(relation, target)) {
                matches.add(relation);
            }
        }
        return matches;
    }

    private static String trimTag(OsmPrimitive primitive, String key) {
        String value = primitive == null ? null : primitive.get(key);
        return value == null ? "" : value.trim();
    }

    private static LocateResult locateFlowById(String target) {
        DemandMirrorLayer mirror = DemandMirrorService.requireDemandMirror();
        if (mirror == null) {
            return new LocateResult(false, "No LOFT object found for ID " + target + ".");
        }
        DemandMirrorService.refreshDemandMirror();
        List<OsmPrimitive> matches = new ArrayList<>();
        for (OsmPrimitive primitive : PluginState.demandMirrorFlows.keySet()) {
            if (!primitive.isDeleted() && target.equals(trimTag(primitive, "flow_id"))) {
                matches.add(primitive);
            }
        }
        if (matches.isEmpty()) {
            return new LocateResult(false, "No LOFT object found for ID " + target + ".");
        }
        selectAndZoom(mirror, matches);
        return new LocateResult(true, "Located demand flow " + target + " in Tags/Memberships.");
    }

    private static void selectAndZoom(OsmDataLayer layer, List<OsmPrimitive> matches) {
        if (layer == null || matches == null || matches.isEmpty()) {
            return;
        }
        MainApplication.getLayerManager().setActiveLayer(layer);
        layer.getDataSet().setSelected(matches);
        layer.invalidate();
        if (MainApplication.getMap() == null || MainApplication.getMap().mapView == null) {
            return;
        }
        BoundingXYVisitor visitor = new BoundingXYVisitor();
        visitor.computeBoundingBox(matches);
        if (visitor.hasExtend()) {
            visitor.enlargeBoundingBox();
            MainApplication.getMap().mapView.zoomTo(visitor);
        }
    }
}
