package org.loftsim.edit.overlays;

import java.awt.AlphaComposite;
import java.awt.Color;
import java.awt.Font;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.Point2D;
import java.io.File;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import javax.swing.Action;
import javax.swing.Icon;
import javax.swing.UIManager;

import org.openstreetmap.josm.data.Bounds;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.RelationMember;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.data.osm.visitor.BoundingXYVisitor;
import org.openstreetmap.josm.gui.MapView;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.LayerPositionStrategy;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.demand.DemandEntry;
import org.loftsim.edit.schema.SemanticIds;

/**
 * Corridor-level demand heatmap. A corridor's value is the sum of every
 * route demand flow whose route relation contains that corridor as a way
 * member. OD flows without an explicit route are not projected here because
 * their actual path is resolved by the simulator, not by the editor.
 */
public class DemandFlowLayer extends Layer {
    private static final Color ZERO_COLOR = new Color(148, 163, 184);

    public DemandFlowLayer() {
        super("Demand Flow");
        setOpacity(1.0);
    }

    @Override
    public void paint(Graphics2D g, MapView mv, Bounds box) {
        if (!OverlayManager.shouldPaintCorridorLineOverlay(this)) {
            return;
        }
        OsmDataLayer source = NetworkLayers.networkDataLayer();
        if (source == null || source.getDataSet() == null) {
            return;
        }
        Map<Way, Double> corridorFlow = corridorDemandFlow(source);
        if (corridorFlow.isEmpty()) {
            return;
        }

        double max = 0.0;
        for (double value : corridorFlow.values()) {
            max = Math.max(max, value);
        }
        if (max <= 0.0) {
            return;
        }

        Graphics2D g2 = (Graphics2D) g.create();
        try {
            g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
            g2.setRenderingHint(RenderingHints.KEY_STROKE_CONTROL, RenderingHints.VALUE_STROKE_PURE);
            float opacity = (float) Math.max(0.0, Math.min(1.0, getOpacity()));
            g2.setComposite(AlphaComposite.getInstance(AlphaComposite.SRC_OVER, opacity));

            for (Way way : AltitudeColorLayer.corridorWays(source.getDataSet())) {
                double value = corridorFlow.getOrDefault(way, 0.0);
                List<Point2D> pts = CorridorHeatmapStyle.screenPoints(way, mv);
                Color color = value <= 0.0 ? ZERO_COLOR : AltitudeColorLayer.rampColor(value / max);
                CorridorHeatmapStyle.paintConstantPath(g2, pts, color);
                if (value > 0.0) {
                    paintFlowLabel(g2, pts, formatFlow(value));
                }
            }
            CorridorHeatmapStyle.paintColorbar(g2, mv, "Demand Flow (/h)", 0.0, max,
                    AltitudeColorLayer::rampColor, DemandFlowLayer::formatFlow);
        } finally {
            g2.dispose();
        }
    }

    private static Map<Way, Double> corridorDemandFlow(OsmDataLayer source) {
        DataSet ds = source.getDataSet();
        File network = source.getAssociatedFile();
        File scenario = NetworkLayers.scenarioRoot(network);
        if (scenario == null) {
            return Map.of();
        }
        File demand = new File(new File(scenario, "config"), "demand_config.xml");
        List<DemandEntry> flows = DemandEntry.readRouteDemand(demand);
        if (flows.isEmpty()) {
            return Map.of();
        }

        Map<String, List<Relation>> routesById = new HashMap<>();
        for (Relation relation : ds.getRelations()) {
            if (relation.isDeleted() || !SemanticIds.isRouteRelation(relation)) {
                continue;
            }
            String routeId = relation.get("route_id");
            if (routeId == null || routeId.isBlank()) {
                continue;
            }
            routesById.computeIfAbsent(routeId.trim(), ignored -> new ArrayList<>()).add(relation);
        }

        Map<Way, Double> result = new LinkedHashMap<>();
        for (DemandEntry flow : flows) {
            Double value = parsePositiveFlow(flow.arrivalValue);
            if (value == null || value <= 0.0) {
                continue;
            }
            List<Relation> routes = routesById.get(flow.routeId.trim());
            if (routes == null) {
                continue;
            }
            for (Relation route : routes) {
                for (RelationMember member : route.getMembers()) {
                    if (!member.isWay()) {
                        continue;
                    }
                    Way way = member.getWay();
                    if (way == null || way.isDeleted() || way.isIncomplete() || !SemanticIds.isAirspaceWay(way)) {
                        continue;
                    }
                    result.merge(way, value, Double::sum);
                }
            }
        }
        return result;
    }

    private static Double parsePositiveFlow(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            double value = Double.parseDouble(raw.trim());
            return Double.isFinite(value) ? value : null;
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static void paintFlowLabel(Graphics2D g2, List<Point2D> pts, String text) {
        if (pts.size() < 2) {
            return;
        }
        Point2D p = pts.get(pts.size() / 2);
        Font font = g2.getFont().deriveFont(Font.BOLD, 11f);
        AltitudeColorLayer.drawHaloText(g2, text, (int) Math.round(p.getX()),
                (int) Math.round(p.getY()) - 7, font, false);
    }

    private static String formatFlow(double value) {
        if (Math.abs(value - Math.rint(value)) < 1e-6) {
            return Math.round(value) + "/h";
        }
        return String.format(Locale.ROOT, "%.1f/h", value);
    }

    @Override
    public Icon getIcon() {
        return UIManager.getIcon("FileView.fileIcon");
    }

    @Override
    public String getToolTipText() {
        return "Demand-flow corridor heatmap";
    }

    @Override
    public void mergeFrom(Layer from) {
        // Generated overlay; nothing to merge into editable OSM data.
    }

    @Override
    public boolean isMergable(Layer other) {
        return false;
    }

    @Override
    public void visitBoundingBox(BoundingXYVisitor visitor) {
        OsmDataLayer source = NetworkLayers.networkDataLayer();
        if (source == null || source.getDataSet() == null) {
            return;
        }
        for (Way way : AltitudeColorLayer.corridorWays(source.getDataSet())) {
            for (Node node : way.getNodes()) {
                if (!node.isIncomplete() && node.getCoor() != null) {
                    visitor.visit(node);
                }
            }
        }
    }

    @Override
    public Object getInfoComponent() {
        return "Demand Flow overlay\n"
                + "Corridor color is the sum of all route demand flows whose routes use that corridor.";
    }

    @Override
    public Action[] getMenuEntries() {
        return new Action[0];
    }

    @Override
    public LayerPositionStrategy getDefaultLayerPosition() {
        return LayerPositionStrategy.IN_FRONT;
    }
}
