package org.loftsim.edit.overlays;

import java.awt.AlphaComposite;
import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Font;
import java.awt.FontMetrics;
import java.awt.GradientPaint;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.Line2D;
import java.awt.geom.Path2D;
import java.awt.geom.Point2D;
import java.util.ArrayList;
import java.util.List;

import javax.swing.Action;
import javax.swing.Icon;
import javax.swing.UIManager;

import org.openstreetmap.josm.data.Bounds;
import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.data.osm.visitor.BoundingXYVisitor;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.MapView;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.LayerPositionStrategy;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

import org.loftsim.edit.schema.SemanticIds;

/**
 * Visual overlay that colours corridors by altitude. Each corridor is
 * drawn as a gradient: every node carries an
 * altitude (its own {@code altitude} tag, vertiports pinned to 0, falling back
 * to the corridor {@code altitude} tag), and the segment between two nodes is
 * shaded between their two altitude colours. A deep-blue -> yellow ramp maps
 * low -> high altitude. A colourbar legend is painted at the map's right edge.
 *
 * <p>The overlay reads the live OSM data layer on every {@code paint}, so
 * editing a waypoint's altitude updates the gradient on the next repaint.
 */
public class AltitudeColorLayer extends Layer {
    private static final Color HALO_COLOR = new Color(15, 23, 42, 170);
    private static final Color INK = new Color(15, 23, 42, 230);
    private static final float HALO_WIDTH = 9.0f;
    private static final float CORE_WIDTH = 5.0f;

    // Deep blue (low) -> yellow (high). Each row is {t, r, g, b}.
    private static final double[][] RAMP = {
        {0.00, 12, 44, 132},
        {0.25, 32, 100, 170},
        {0.50, 46, 150, 168},
        {0.70, 90, 190, 120},
        {0.85, 180, 215, 70},
        {1.00, 253, 231, 37},
    };

    public AltitudeColorLayer() {
        super("Altitude Coloring");
        setOpacity(1.0);
    }

    /** The visible OSM data layer to colour: the active real network layer,
     * else the first visible real network layer. Generated OSM result
     * overlays such as route-flow layers are deliberately skipped, and the
     * legend disappears with the altitude layer/source visibility. */
    private static OsmDataLayer sourceLayer() {
        OsmDataLayer active = MainApplication.getLayerManager().getActiveDataLayer();
        if (active != null && active.isVisible() && hasCorridorWays(active.getDataSet())) {
            return active;
        }
        List<OsmDataLayer> layers = MainApplication.getLayerManager().getLayersOfType(OsmDataLayer.class);
        for (OsmDataLayer layer : layers) {
            if (layer.isVisible() && hasCorridorWays(layer.getDataSet())) {
                return layer;
            }
        }
        return null;
    }

    private static boolean hasCorridorWays(DataSet ds) {
        if (ds == null) {
            return false;
        }
        for (Way way : ds.getWays()) {
            if (!way.isDeleted()
                    && !way.isIncomplete()
                    && SemanticIds.isAirspaceWay(way)) {
                return true;
            }
        }
        return false;
    }

    public static List<Way> corridorWays(DataSet ds) {
        List<Way> corridors = new ArrayList<>();
        for (Way way : ds.getWays()) {
            if (way.isDeleted() || way.isIncomplete() || way.getNodesCount() < 2) {
                continue;
            }
            if (!SemanticIds.isAirspaceWay(way)) {
                continue;
            }
            corridors.add(way);
        }
        return corridors;
    }

    private static double nodeAltitude(Node node, Way corridor) {
        if ("vertiport".equals(node.get("node_type"))) {
            return 0.0;
        }
        Double z = parseDouble(node.get("altitude"));
        if (z != null) {
            return z;
        }
        Double cz = parseDouble(corridor.get("altitude"));
        return cz != null ? cz : 0.0;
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

    private static int clampByte(long v) {
        return (int) Math.max(0, Math.min(255, v));
    }

    public static Color rampColor(double t) {
        t = Math.max(0.0, Math.min(1.0, t));
        for (int i = 0; i < RAMP.length - 1; i++) {
            double t0 = RAMP[i][0];
            double t1 = RAMP[i + 1][0];
            if (t <= t1) {
                double f = (t1 - t0) < 1e-9 ? 0.0 : (t - t0) / (t1 - t0);
                int r = clampByte(Math.round(RAMP[i][1] + f * (RAMP[i + 1][1] - RAMP[i][1])));
                int g = clampByte(Math.round(RAMP[i][2] + f * (RAMP[i + 1][2] - RAMP[i][2])));
                int b = clampByte(Math.round(RAMP[i][3] + f * (RAMP[i + 1][3] - RAMP[i][3])));
                return new Color(r, g, b);
            }
        }
        double[] last = RAMP[RAMP.length - 1];
        return new Color(clampByte((long) last[1]), clampByte((long) last[2]), clampByte((long) last[3]));
    }

    private static Color colorForAltitude(double z, double min, double max) {
        double t = (max - min) < 1e-6 ? 0.5 : (z - min) / (max - min);
        return rampColor(t);
    }

    @Override
    public void paint(Graphics2D g, MapView mv, Bounds box) {
        if (!OverlayManager.shouldPaintCorridorLineOverlay(this)) {
            return;
        }
        OsmDataLayer source = sourceLayer();
        if (source == null || source.getDataSet() == null) {
            return;
        }
        List<Way> corridors = corridorWays(source.getDataSet());
        if (corridors.isEmpty()) {
            return;
        }

        double min = Double.POSITIVE_INFINITY;
        double max = Double.NEGATIVE_INFINITY;
        for (Way way : corridors) {
            for (Node node : way.getNodes()) {
                double z = nodeAltitude(node, way);
                min = Math.min(min, z);
                max = Math.max(max, z);
            }
        }
        if (!Double.isFinite(min) || !Double.isFinite(max)) {
            return;
        }

        Graphics2D g2 = (Graphics2D) g.create();
        try {
            g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
            g2.setRenderingHint(RenderingHints.KEY_STROKE_CONTROL, RenderingHints.VALUE_STROKE_PURE);
            float opacity = (float) Math.max(0.0, Math.min(1.0, getOpacity()));
            g2.setComposite(AlphaComposite.getInstance(AlphaComposite.SRC_OVER, opacity));
            BasicStroke haloStroke = new BasicStroke(HALO_WIDTH, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND);
            BasicStroke coreStroke = new BasicStroke(CORE_WIDTH, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND);
            for (Way way : corridors) {
                List<Point2D> pts = new ArrayList<>();
                List<Double> zs = new ArrayList<>();
                for (Node node : way.getNodes()) {
                    LatLon ll = node.getCoor();
                    if (ll == null) {
                        continue;
                    }
                    pts.add(mv.getPoint2D(ll));
                    zs.add(nodeAltitude(node, way));
                }
                if (pts.size() < 2) {
                    continue;
                }
                Path2D.Double path = new Path2D.Double();
                path.moveTo(pts.get(0).getX(), pts.get(0).getY());
                for (int i = 1; i < pts.size(); i++) {
                    path.lineTo(pts.get(i).getX(), pts.get(i).getY());
                }
                g2.setStroke(haloStroke);
                g2.setColor(HALO_COLOR);
                g2.draw(path);

                g2.setStroke(coreStroke);
                for (int i = 0; i < pts.size() - 1; i++) {
                    Point2D a = pts.get(i);
                    Point2D b = pts.get(i + 1);
                    if (a.distance(b) < 0.5) {
                        continue;
                    }
                    g2.setPaint(new GradientPaint(
                            a, colorForAltitude(zs.get(i), min, max),
                            b, colorForAltitude(zs.get(i + 1), min, max)));
                    g2.draw(new Line2D.Double(a, b));
                }
            }
            paintColorbar(g2, mv, min, max);
        } finally {
            g2.dispose();
        }
    }

    private void paintColorbar(Graphics2D g2, MapView mv, double min, double max) {
        int barW = 16;
        int barH = 200;
        int marginRight = 18;
        int marginTop = 44;
        int x = mv.getWidth() - marginRight - barW;
        int y = marginTop;
        if (x < 80 || mv.getHeight() < barH + marginTop + 30) {
            return;
        }

        for (int i = 0; i < barH; i++) {
            double t = 1.0 - (double) i / (barH - 1);
            g2.setColor(rampColor(t));
            g2.fillRect(x, y + i, barW, 1);
        }
        g2.setColor(INK);
        g2.setStroke(new BasicStroke(1.2f));
        g2.drawRect(x, y, barW, barH);

        Font titleFont = g2.getFont().deriveFont(Font.BOLD, 12f);
        drawHaloText(g2, "Altitude (m)", x + barW, y - 12, titleFont, true);

        Font labelFont = g2.getFont().deriveFont(Font.PLAIN, 11f);
        drawTick(g2, x, y, max, labelFont);
        drawTick(g2, x, y + barH / 2, (min + max) / 2.0, labelFont);
        drawTick(g2, x, y + barH, min, labelFont);
    }

    private static void drawTick(Graphics2D g2, int barX, int ty, double value, Font font) {
        g2.setColor(INK);
        g2.setStroke(new BasicStroke(1.2f));
        g2.drawLine(barX - 4, ty, barX, ty);
        g2.setFont(font);
        FontMetrics fm = g2.getFontMetrics();
        String s = formatAltitude(value);
        int tx = barX - 7 - fm.stringWidth(s);
        int by = ty + fm.getAscent() / 2 - 1;
        drawHaloString(g2, s, tx, by);
    }

    public static void drawHaloText(Graphics2D g2, String s, int anchorX, int baselineY,
            Font font, boolean rightAlign) {
        g2.setFont(font);
        FontMetrics fm = g2.getFontMetrics();
        int x = rightAlign ? anchorX - fm.stringWidth(s) : anchorX;
        drawHaloString(g2, s, x, baselineY);
    }

    public static void drawHaloString(Graphics2D g2, String s, int x, int y) {
        g2.setColor(INK);
        for (int dx = -1; dx <= 1; dx++) {
            for (int dy = -1; dy <= 1; dy++) {
                if (dx != 0 || dy != 0) {
                    g2.drawString(s, x + dx, y + dy);
                }
            }
        }
        g2.setColor(Color.WHITE);
        g2.drawString(s, x, y);
    }

    private static String formatAltitude(double v) {
        if (Math.abs(v - Math.rint(v)) < 1e-6) {
            return Long.toString(Math.round(v));
        }
        return String.format("%.1f", v);
    }

    @Override
    public Icon getIcon() {
        return UIManager.getIcon("FileView.fileIcon");
    }

    @Override
    public String getToolTipText() {
        return "Altitude-gradient corridor coloring";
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
        OsmDataLayer source = sourceLayer();
        if (source == null || source.getDataSet() == null) {
            return;
        }
        for (Way way : corridorWays(source.getDataSet())) {
            for (Node node : way.getNodes()) {
                if (!node.isIncomplete() && node.getCoor() != null) {
                    visitor.visit(node);
                }
            }
        }
    }

    @Override
    public Object getInfoComponent() {
        return "Altitude coloring overlay\n"
                + "Corridors are shaded by waypoint altitude (deep blue = low, yellow = high).";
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
