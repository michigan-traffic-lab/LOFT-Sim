package org.loftsim.edit.menu;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.awt.event.ActionEvent;
import java.awt.event.MouseAdapter;
import java.awt.event.MouseEvent;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;

import javax.swing.AbstractAction;
import javax.swing.JMenu;
import javax.swing.JMenuItem;
import javax.swing.JOptionPane;
import javax.swing.JPopupMenu;

import org.openstreetmap.josm.command.AddCommand;
import org.openstreetmap.josm.data.UndoRedoHandler;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.RelationMember;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.MapFrame;
import org.openstreetmap.josm.gui.MapView;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPreset;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresetType;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresets;

import org.loftsim.edit.HelpLinks;
import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.schema.SemanticIds;

/**
 * The map right-click popup: LOFT preset shortcuts, Create Route, Split and Combine.
 */
public final class RoutePopup {
    private RoutePopup() {
    }

    private static MapView routePopupMapView;

    private static MouseAdapter routePopupListener;

    public static void installRoutePopup(MapFrame frame) {
        if (frame == null || frame.mapView == null) {
            return;
        }
        if (routePopupMapView == frame.mapView && routePopupListener != null) {
            return;
        }
        uninstallRoutePopup(null);
        routePopupMapView = frame.mapView;
        routePopupListener = new MouseAdapter() {
            @Override
            public void mousePressed(MouseEvent event) {
                showRoutePopup(event);
            }

            @Override
            public void mouseReleased(MouseEvent event) {
                showRoutePopup(event);
            }
        };
        routePopupMapView.addMouseListener(routePopupListener);
    }

    public static void uninstallRoutePopup(MapFrame frame) {
        MapView mapView = frame == null ? routePopupMapView : frame.mapView;
        if (mapView != null && routePopupListener != null) {
            mapView.removeMouseListener(routePopupListener);
        }
        if (frame == null || mapView == routePopupMapView) {
            routePopupMapView = null;
            routePopupListener = null;
        }
    }

    private static void showRoutePopup(MouseEvent event) {
        if (!event.isPopupTrigger()) {
            return;
        }
        DataSet dataSet = MainApplication.getLayerManager().getEditDataSet();
        List<Way> corridors = selectedCorridorWays(dataSet);
        List<Way> ways = selectedWays(dataSet);
        List<Node> nodes = selectedNodes(dataSet);
        boolean canSplitAtNode = hasSelectedInteriorNodeOnWay(dataSet);
        boolean canCombineWays = ways.size() >= 2;
        if (corridors.isEmpty() && ways.isEmpty() && nodes.isEmpty() && !canSplitAtNode && !canCombineWays) {
            return;
        }
        JPopupMenu popup = new JPopupMenu();
        addLoftPresetPopupItems(popup, ways, nodes);
        if (!corridors.isEmpty()) {
            if (popup.getComponentCount() > 0) {
                popup.addSeparator();
            }
            JMenuItem createRoute = new JMenuItem(new AbstractAction(
                    corridors.size() == 1 ? tr("Create Route") : tr("Create Route from Selection")) {
                @Override
                public void actionPerformed(ActionEvent ignored) {
                    createRouteFromSelectedCorridors();
                }
            });
            createRoute.setToolTipText(tr("Create an air_route relation from the selected corridor ways"));
            popup.add(createRoute);
        }
        if (canSplitAtNode) {
            if (popup.getComponentCount() > 0) {
                popup.addSeparator();
            }
            JMenuItem splitAtNode = new JMenuItem(new AbstractAction(tr("Split at Selected Node")) {
                @Override
                public void actionPerformed(ActionEvent ignored) {
                    MainApplication.getMenu().splitWay.actionPerformed(new ActionEvent(
                            ignored.getSource(),
                            ActionEvent.ACTION_PERFORMED,
                            "loft-split-at-selected-node"));
                }
            });
            splitAtNode.setEnabled(MainApplication.getMenu().splitWay.isEnabled());
            splitAtNode.setToolTipText(tr("Run JOSM's Split Way action on the selected node(s)"));
            popup.add(splitAtNode);
        }
        if (canCombineWays) {
            if (popup.getComponentCount() > 0) {
                popup.addSeparator();
            }
            JMenuItem combineWays = new JMenuItem(new AbstractAction(tr("Combine Ways")) {
                @Override
                public void actionPerformed(ActionEvent ignored) {
                    MainApplication.getMenu().combineWay.actionPerformed(new ActionEvent(
                            ignored.getSource(),
                            ActionEvent.ACTION_PERFORMED,
                            "loft-combine-ways"));
                }
            });
            combineWays.setEnabled(MainApplication.getMenu().combineWay.isEnabled());
            combineWays.setToolTipText(tr("Run JOSM's Combine Way action on the selected ways"));
            popup.add(combineWays);
        }
        popup.show(event.getComponent(), event.getX(), event.getY());
        event.consume();
    }

    private static void addLoftPresetPopupItems(JPopupMenu popup, List<Way> ways, List<Node> nodes) {
        JMenu presetMenu = new JMenu(tr("Create from LOFT Preset"));
        if (!ways.isEmpty()) {
            addPresetMenuItem(presetMenu, "Corridor", TaggingPresetType.WAY, ways);
            addPresetMenuItem(presetMenu, "Vertiport Terminal", TaggingPresetType.WAY, ways);
        }
        if (!nodes.isEmpty()) {
            List<Node> isolatedNodes = selectedNodesNotInWays(nodes);
            if (presetMenu.getItemCount() > 0) {
                presetMenu.addSeparator();
            }
            addPresetMenuItem(presetMenu, "Vertiport", TaggingPresetType.NODE, nodes);
            addPresetMenuItem(presetMenu, "Contingency Landing Site", TaggingPresetType.NODE, isolatedNodes);
            addPresetMenuItem(presetMenu, "Controlled Node", TaggingPresetType.NODE, nodes);
            addPresetMenuItem(presetMenu, "Diverging Point", TaggingPresetType.NODE, nodes);
            presetMenu.addSeparator();
            addPresetMenuItem(presetMenu, "Communication Site", TaggingPresetType.NODE, isolatedNodes);
            addPresetMenuItem(presetMenu, "Navigation Site", TaggingPresetType.NODE, isolatedNodes);
            addPresetMenuItem(presetMenu, "Surveillance Site", TaggingPresetType.NODE, isolatedNodes);
        }
        if (presetMenu.getItemCount() > 0) {
            popup.add(presetMenu);
        }
    }

    private static void addPresetMenuItem(
            JMenu menu,
            String presetName,
            TaggingPresetType type,
            Collection<? extends OsmPrimitive> selection) {
        TaggingPreset preset = loftPreset(presetName, type);
        JMenuItem item = new JMenuItem(new AbstractAction(tr(presetName)) {
            @Override
            public void actionPerformed(ActionEvent ignored) {
                if (preset != null) {
                    preset.showAndApply(new ArrayList<OsmPrimitive>(selection));
                }
            }
        });
        item.setEnabled(preset != null && !selection.isEmpty());
        if (preset == null) {
            item.setToolTipText(tr("LOFT preset not loaded: {0}", presetName));
        } else if (selection.isEmpty()) {
            item.setToolTipText(tr("This LOFT preset can only be applied to isolated nodes."));
        }
        menu.add(item);
    }

    private static List<Node> selectedNodesNotInWays(Collection<Node> nodes) {
        List<Node> isolated = new ArrayList<>();
        for (Node node : nodes) {
            if (node == null || node.isDeleted() || node.getDataSet() == null) {
                continue;
            }
            boolean inWay = false;
            for (Way way : node.getDataSet().getWays()) {
                if (!way.isDeleted() && way.containsNode(node)) {
                    inWay = true;
                    break;
                }
            }
            if (!inWay) {
                isolated.add(node);
            }
        }
        return isolated;
    }

    private static TaggingPreset loftPreset(String presetName, TaggingPresetType type) {
        TaggingPreset fallback = null;
        for (TaggingPreset preset : TaggingPresets.getTaggingPresets()) {
            if (preset == null || !presetNameMatches(preset, presetName) || !presetTypeMatches(preset, type)) {
                continue;
            }
            if (hasLoftPresetAncestor(preset)) {
                return preset;
            }
            if (fallback == null) {
                fallback = preset;
            }
        }
        return fallback;
    }

    private static boolean presetNameMatches(TaggingPreset preset, String presetName) {
        return presetName.equals(preset.getRawName())
                || presetName.equals(preset.getName())
                || presetName.equals(preset.name)
                || presetName.equals(preset.locale_name);
    }

    private static boolean presetTypeMatches(TaggingPreset preset, TaggingPresetType type) {
        return type == null || preset.types == null || preset.types.contains(type);
    }

    private static boolean hasLoftPresetAncestor(TaggingPreset preset) {
        TaggingPreset current = preset;
        while (current != null) {
            if (HelpLinks.ROUTE_PRESET_GROUP.equals(current.getRawName())) {
                return true;
            }
            current = current.group;
        }
        return false;
    }

    private static List<Way> selectedCorridorWays(DataSet dataSet) {
        List<Way> ways = new ArrayList<>();
        if (dataSet == null) {
            return ways;
        }
        for (OsmPrimitive primitive : dataSet.getSelected()) {
            if (primitive instanceof Way way && !way.isDeleted() && SemanticIds.isAirspaceWay(way)) {
                ways.add(way);
            }
        }
        return ways;
    }

    private static List<Node> selectedNodes(DataSet dataSet) {
        List<Node> nodes = new ArrayList<>();
        if (dataSet == null) {
            return nodes;
        }
        for (OsmPrimitive primitive : dataSet.getSelected()) {
            if (primitive instanceof Node node && !node.isDeleted()) {
                nodes.add(node);
            }
        }
        return nodes;
    }

    private static List<Way> selectedWays(DataSet dataSet) {
        List<Way> ways = new ArrayList<>();
        if (dataSet == null) {
            return ways;
        }
        for (OsmPrimitive primitive : dataSet.getSelected()) {
            if (primitive instanceof Way way && !way.isDeleted()) {
                ways.add(way);
            }
        }
        return ways;
    }

    private static boolean hasSelectedInteriorNodeOnWay(DataSet dataSet) {
        if (dataSet == null) {
            return false;
        }
        Set<Node> selectedNodes = new LinkedHashSet<>();
        for (OsmPrimitive primitive : dataSet.getSelected()) {
            if (primitive instanceof Node node && !node.isDeleted()) {
                selectedNodes.add(node);
            }
        }
        if (selectedNodes.isEmpty()) {
            return false;
        }
        for (Node node : selectedNodes) {
            for (Way way : dataSet.getWays()) {
                if (way.isDeleted()) {
                    continue;
                }
                List<Node> wayNodes = way.getNodes();
                int index = wayNodes.indexOf(node);
                if (index > 0 && index < wayNodes.size() - 1) {
                    return true;
                }
            }
        }
        return false;
    }

    static Relation createRouteFromSelectedCorridors() {
        DataSet dataSet = MainApplication.getLayerManager().getEditDataSet();
        if (dataSet == null) {
            Log.notify("Open the airspace network layer first.");
            return null;
        }
        List<Way> corridors = selectedCorridorWays(dataSet);
        if (corridors.isEmpty()) {
            Log.notify("Select one or more corridor ways first.");
            return null;
        }
        String routeId = chooseRouteId(dataSet, corridors);
        if (routeId == null) {
            return null;
        }
        if (SemanticIds.semanticIds(dataSet).contains(routeId)) {
            Log.notify("Route ID already exists: " + routeId);
            return null;
        }

        Relation relation = new Relation();
        relation.put("type", SemanticIds.routeRelationType());
        relation.put("route_id", routeId);
        for (Way corridor : corridors) {
            relation.addMember(new RelationMember("", corridor));
        }
        UndoRedoHandler.getInstance().add(new AddCommand(dataSet, relation));
        dataSet.setSelected(relation);
        PluginState.refreshSidePanels();
        Log.notify("Created route " + routeId + " from "
                + corridors.size() + " corridor(s).");
        return relation;
    }

    private static String chooseRouteId(DataSet dataSet, List<Way> corridors) {
        String suggestion = uniqueRouteId(dataSet, suggestedRouteId(dataSet, corridors));
        Object value = JOptionPane.showInputDialog(
                MainApplication.getMainFrame(),
                "Route ID used by demand_config.xml:",
                "Create Route",
                JOptionPane.QUESTION_MESSAGE,
                null,
                null,
                suggestion);
        if (value == null) {
            return null;
        }
        String routeId = value.toString().trim();
        if (routeId.isEmpty()) {
            Set<String> reservedIds = SemanticIds.semanticIds(dataSet);
            routeId = SemanticIds.nextSemanticId("r", reservedIds, new int[] {
                    SemanticIds.nextSemanticNumber(reservedIds, "r")
            });
        }
        return routeId;
    }

    private static String suggestedRouteId(DataSet dataSet, List<Way> corridors) {
        if (!corridors.isEmpty()) {
            Node origin = firstNode(corridors.get(0));
            Node destination = lastNode(corridors.get(corridors.size() - 1));
            String originId = origin == null ? "" : origin.get("node_id");
            String destinationId = destination == null ? "" : destination.get("node_id");
            if (!SemanticIds.blankCorridorNodeTag(originId) && !SemanticIds.blankCorridorNodeTag(destinationId)) {
                return "route_" + routeIdPart(originId) + "_to_" + routeIdPart(destinationId);
            }
        }
        Set<String> reservedIds = SemanticIds.semanticIds(dataSet);
        return SemanticIds.nextSemanticId("r", reservedIds, new int[] {
                SemanticIds.nextSemanticNumber(reservedIds, "r")
        });
    }

    private static Node firstNode(Way way) {
        return way.getNodesCount() == 0 ? null : way.getNode(0);
    }

    private static Node lastNode(Way way) {
        return way.getNodesCount() == 0 ? null : way.getNode(way.getNodesCount() - 1);
    }

    private static String routeIdPart(String value) {
        String cleaned = value.trim()
                .toLowerCase(Locale.ROOT)
                .replaceAll("[^a-z0-9]+", "_")
                .replaceAll("^_+|_+$", "");
        return cleaned.isEmpty() ? "node" : cleaned;
    }

    private static String uniqueRouteId(DataSet dataSet, String suggestion) {
        Set<String> reservedIds = SemanticIds.semanticIds(dataSet);
        if (!reservedIds.contains(suggestion)) {
            return suggestion;
        }
        int suffix = 2;
        String candidate;
        do {
            candidate = suggestion + "_" + suffix++;
        } while (reservedIds.contains(candidate));
        return candidate;
    }
}
