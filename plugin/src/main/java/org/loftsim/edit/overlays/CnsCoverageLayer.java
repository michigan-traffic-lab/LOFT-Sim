package org.loftsim.edit.overlays;

import java.awt.AlphaComposite;
import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Font;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.Ellipse2D;
import java.awt.geom.Point2D;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

import javax.swing.Action;
import javax.swing.Icon;
import javax.swing.UIManager;

import org.openstreetmap.josm.data.Bounds;
import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.visitor.BoundingXYVisitor;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.MapView;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.LayerPositionStrategy;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.schema.CnsSiteTagSchema;

public class CnsCoverageLayer extends Layer {
    private static final Color LEGEND_BG = new Color(248, 250, 252, 230);
    private static final Color LEGEND_INK = new Color(15, 23, 42, 235);
    private static final Color COMM_COLOR = new Color(37, 99, 235);
    private static final Color NAV_COLOR = new Color(22, 163, 74);
    private static final Color SURV_COLOR = new Color(147, 51, 234);
    private static final Color MIXED_COLOR = new Color(14, 165, 233);

    public CnsCoverageLayer() {
        super("CNS Infrastructure Coverage");
        setOpacity(0.72);
    }

    @Override
    public void paint(Graphics2D g, MapView mv, Bounds box) {
        OsmDataLayer source = sourceLayer();
        if (source == null || source.getDataSet() == null) {
            return;
        }
        List<Node> facilities = infrastructureNodes(source.getDataSet());
        if (facilities.isEmpty()) {
            return;
        }

        Graphics2D g2 = (Graphics2D) g.create();
        try {
            g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
            float opacity = (float) Math.max(0.0, Math.min(1.0, getOpacity()));
            g2.setComposite(AlphaComposite.getInstance(AlphaComposite.SRC_OVER, opacity));
            for (Node node : facilities) {
                try {
                    paintFacility(g2, mv, node);
                } catch (RuntimeException ex) {
                    Logging.warn("Skipping CNS infrastructure coverage paint for node "
                            + node.getUniqueId() + ": " + ex);
                }
            }
            paintLegend(g2, mv);
        } finally {
            g2.dispose();
        }
    }

    private static OsmDataLayer sourceLayer() {
        OsmDataLayer active = MainApplication.getLayerManager().getActiveDataLayer();
        if (active != null && active.isVisible() && hasInfrastructureNodes(active.getDataSet())) {
            return active;
        }
        for (OsmDataLayer layer : MainApplication.getLayerManager().getLayersOfType(OsmDataLayer.class)) {
            if (layer.isVisible() && hasInfrastructureNodes(layer.getDataSet())) {
                return layer;
            }
        }
        return null;
    }

    private static boolean hasInfrastructureNodes(DataSet ds) {
        return ds != null && !infrastructureNodes(ds).isEmpty();
    }

    private static List<Node> infrastructureNodes(DataSet ds) {
        List<Node> nodes = new ArrayList<>();
        if (ds == null) {
            return nodes;
        }
        for (Node node : ds.getNodes()) {
            if (node.isDeleted() || node.isIncomplete()
                    || !node.isLatLonKnown() || node.getCoor() == null) {
                continue;
            }
            String nodeType = CnsSiteTagSchema.normalizeSiteType(node.get("node_type"));
            if (nodeType != null) {
                Double radius = parseDouble(node.get("coverage_radius"));
                if (radius != null && radius > 0.0) {
                    nodes.add(node);
                }
            }
        }
        return nodes;
    }

    private static void paintFacility(Graphics2D g2, MapView mv, Node node) {
        LatLon ll = node.getCoor();
        if (mv == null || ll == null || !node.isLatLonKnown()) {
            return;
        }
        Point2D center = safePoint(mv, ll);
        if (!finitePoint(center)) {
            return;
        }
        double coverageRadius = Math.max(0.0, parseDouble(node.get("coverage_radius"), 0.0));
        double coreRadius = Math.max(0.0, Math.min(coverageRadius, parseDouble(node.get("core_radius"), 0.0)));
        double coveragePixels = radiusPixels(mv, ll, coverageRadius);
        if (!Double.isFinite(coveragePixels) || coveragePixels <= 0.0) {
            return;
        }
        Color color = dimensionColor(node.get("node_type"));
        Ellipse2D.Double coverage = circle(center, coveragePixels);
        g2.setColor(new Color(color.getRed(), color.getGreen(), color.getBlue(), 46));
        g2.fill(coverage);
        g2.setStroke(new BasicStroke(2.2f, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
        g2.setColor(new Color(color.getRed(), color.getGreen(), color.getBlue(), 185));
        g2.draw(coverage);

        if (coreRadius > 0.0) {
            double corePixels = radiusPixels(mv, ll, coreRadius);
            if (corePixels > 0.0) {
                g2.setStroke(new BasicStroke(1.8f, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND,
                        1.0f, new float[] {7.0f, 5.0f}, 0.0f));
                g2.setColor(new Color(color.getRed(), color.getGreen(), color.getBlue(), 210));
                g2.draw(circle(center, corePixels));
            }
        }

        g2.setComposite(AlphaComposite.getInstance(AlphaComposite.SRC_OVER, 0.95f));
        g2.setColor(new Color(15, 23, 42, 220));
        g2.fillOval((int) Math.round(center.getX()) - 5, (int) Math.round(center.getY()) - 5, 10, 10);
        g2.setColor(Color.WHITE);
        g2.fillOval((int) Math.round(center.getX()) - 2, (int) Math.round(center.getY()) - 2, 4, 4);
        String label = node.get("node_id");
        if (label == null || label.isBlank()) {
            label = node.get("node_type");
        }
        if (label != null && !label.isBlank()) {
            AltitudeColorLayer.drawHaloString(g2, label, (int) Math.round(center.getX()) + 8,
                    (int) Math.round(center.getY()) - 8);
        }
    }

    private static Ellipse2D.Double circle(Point2D center, double radiusPixels) {
        return new Ellipse2D.Double(
                center.getX() - radiusPixels,
                center.getY() - radiusPixels,
                radiusPixels * 2.0,
                radiusPixels * 2.0);
    }

    private static double radiusPixels(MapView mv, LatLon center, double radiusMeters) {
        if (radiusMeters <= 0.0 || center == null) {
            return 0.0;
        }
        double lat = center.lat();
        double lon = center.lon();
        if (!Double.isFinite(lat) || !Double.isFinite(lon)) {
            return 0.0;
        }
        double cos = Math.max(0.05, Math.cos(Math.toRadians(lat)));
        LatLon east = new LatLon(lat, lon + radiusMeters / (111_320.0 * cos));
        Point2D centerPoint = safePoint(mv, center);
        Point2D eastPoint = safePoint(mv, east);
        return finitePoint(centerPoint) && finitePoint(eastPoint)
                ? centerPoint.distance(eastPoint)
                : 0.0;
    }

    private static Point2D safePoint(MapView mv, LatLon latLon) {
        try {
            return mv.getPoint2D(latLon);
        } catch (RuntimeException ex) {
            return null;
        }
    }

    private static boolean finitePoint(Point2D point) {
        return point != null
                && Double.isFinite(point.getX())
                && Double.isFinite(point.getY());
    }

    /** Colour by CNS support dimension: comm / nav / surv. */
    private static Color dimensionColor(String nodeType) {
        String type = CnsSiteTagSchema.normalizeSiteType(nodeType);
        if (type == null) {
            return MIXED_COLOR;
        }
        return switch (type) {
            case "surv_site" -> SURV_COLOR;
            case "nav_site" -> NAV_COLOR;
            default -> COMM_COLOR;
        };
    }

    private void paintLegend(Graphics2D g2, MapView mv) {
        int w = 222;
        int h = 132;
        int x = Math.max(18, mv.getWidth() - w - 44);
        int y = Math.max(48, mv.getHeight() - h - 26);
        if (mv.getWidth() < w + 70 || mv.getHeight() < h + 80) {
            return;
        }
        g2.setColor(LEGEND_BG);
        g2.fillRoundRect(x, y, w, h, 8, 8);
        g2.setColor(new Color(15, 23, 42, 130));
        g2.drawRoundRect(x, y, w, h, 8, 8);

        g2.setFont(g2.getFont().deriveFont(Font.BOLD, 12f));
        g2.setColor(LEGEND_INK);
        g2.drawString("CNS Infrastructure Coverage", x + 12, y + 20);

        g2.setFont(g2.getFont().deriveFont(Font.PLAIN, 11f));
        drawLegendRow(g2, x + 14, y + 44, "comm", COMM_COLOR);
        drawLegendRow(g2, x + 14, y + 68, "nav", NAV_COLOR);
        drawLegendRow(g2, x + 14, y + 92, "surv", SURV_COLOR);
        drawLegendRow(g2, x + 14, y + 116, "mixed", MIXED_COLOR);
    }

    private static void drawLegendRow(Graphics2D g2, int x, int y, String label, Color color) {
        g2.setColor(new Color(color.getRed(), color.getGreen(), color.getBlue(), 46));
        g2.fillOval(x, y - 10, 20, 20);
        g2.setColor(new Color(color.getRed(), color.getGreen(), color.getBlue(), 185));
        g2.setStroke(new BasicStroke(2.0f));
        g2.drawOval(x, y - 10, 20, 20);
        g2.setColor(LEGEND_INK);
        g2.drawString(label, x + 32, y + 4);
    }

    private static String normalized(String raw) {
        if (raw == null) {
            return null;
        }
        String text = raw.trim().toLowerCase(Locale.ROOT);
        return text.isEmpty() ? null : text;
    }

    private static Double parseDouble(String raw) {
        if (raw == null || raw.isBlank()) {
            return null;
        }
        try {
            return Double.parseDouble(raw.trim());
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static double parseDouble(String raw, double fallback) {
        Double value = parseDouble(raw);
        return value == null ? fallback : value;
    }

    @Override
    public Icon getIcon() {
        return UIManager.getIcon("FileView.fileIcon");
    }

    @Override
    public String getToolTipText() {
        return "CNS infrastructure coverage-radius overlay";
    }

    @Override
    public void mergeFrom(Layer from) {
        // Generated visualization only.
    }

    @Override
    public boolean isMergable(Layer other) {
        return false;
    }

    @Override
    public void visitBoundingBox(BoundingXYVisitor visitor) {
        OsmDataLayer source = sourceLayer();
        if (source == null || source.getDataSet() == null) {
            return;
        }
        for (Node node : infrastructureNodes(source.getDataSet())) {
            if (!node.isIncomplete() && node.getCoor() != null) {
                visitor.visit(node);
            }
        }
    }

    @Override
    public Object getInfoComponent() {
        return "CNS infrastructure coverage overlay\n"
                + "Coverage radius is drawn from coverage_radius; dashed inner circle is core_radius.";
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
