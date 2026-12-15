package org.loftsim.edit.overlays;

import java.awt.BasicStroke;
import java.awt.Color;
import java.awt.Font;
import java.awt.FontMetrics;
import java.awt.Graphics2D;
import java.awt.geom.Path2D;
import java.awt.geom.Point2D;
import java.util.ArrayList;
import java.util.List;

import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.gui.MapView;

public class CorridorHeatmapStyle {
    private static final Color HALO_COLOR = new Color(15, 23, 42, 170);
    private static final Color INK = new Color(15, 23, 42, 230);
    private static final float HALO_WIDTH = 9.0f;
    private static final float CORE_WIDTH = 5.0f;

    public static void paintConstantPath(Graphics2D g2, List<Point2D> pts, Color color) {
        if (pts.size() < 2) {
            return;
        }
        Path2D.Double path = new Path2D.Double();
        path.moveTo(pts.get(0).getX(), pts.get(0).getY());
        for (int i = 1; i < pts.size(); i++) {
            path.lineTo(pts.get(i).getX(), pts.get(i).getY());
        }
        g2.setStroke(new BasicStroke(HALO_WIDTH, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
        g2.setColor(HALO_COLOR);
        g2.draw(path);
        g2.setStroke(new BasicStroke(CORE_WIDTH, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
        g2.setColor(color);
        g2.draw(path);
    }

    public static List<Point2D> screenPoints(List<LatLon> latLons, MapView mv) {
        List<Point2D> pts = new ArrayList<>();
        for (LatLon latLon : latLons) {
            if (latLon != null) {
                pts.add(mv.getPoint2D(latLon));
            }
        }
        return pts;
    }

    public static List<Point2D> screenPoints(Way way, MapView mv) {
        List<Point2D> pts = new ArrayList<>();
        for (Node node : way.getNodes()) {
            LatLon ll = node.getCoor();
            if (ll != null) {
                pts.add(mv.getPoint2D(ll));
            }
        }
        return pts;
    }

    public static void paintColorbar(Graphics2D g2, MapView mv, String title, double min, double max,
            HeatmapRamp ramp, HeatmapFormatter formatter) {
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
            g2.setColor(ramp.color(t));
            g2.fillRect(x, y + i, barW, 1);
        }
        g2.setColor(INK);
        g2.setStroke(new BasicStroke(1.2f));
        g2.drawRect(x, y, barW, barH);

        Font titleFont = g2.getFont().deriveFont(Font.BOLD, 12f);
        AltitudeColorLayer.drawHaloText(g2, title, x + barW, y - 12, titleFont, true);

        Font labelFont = g2.getFont().deriveFont(Font.PLAIN, 11f);
        drawTick(g2, x, y, max, labelFont, formatter);
        drawTick(g2, x, y + barH / 2, (min + max) / 2.0, labelFont, formatter);
        drawTick(g2, x, y + barH, min, labelFont, formatter);
    }

    private static void drawTick(Graphics2D g2, int barX, int ty, double value,
            Font font, HeatmapFormatter formatter) {
        g2.setColor(INK);
        g2.setStroke(new BasicStroke(1.2f));
        g2.drawLine(barX - 4, ty, barX, ty);
        g2.setFont(font);
        FontMetrics fm = g2.getFontMetrics();
        String s = formatter.format(value);
        int tx = barX - 7 - fm.stringWidth(s);
        int by = ty + fm.getAscent() / 2 - 1;
        AltitudeColorLayer.drawHaloString(g2, s, tx, by);
    }

    public interface HeatmapRamp {
        Color color(double t);
    }

    public interface HeatmapFormatter {
        String format(double value);
    }
}
