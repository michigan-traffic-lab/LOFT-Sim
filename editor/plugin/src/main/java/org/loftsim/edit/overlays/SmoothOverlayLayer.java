package org.loftsim.edit.overlays;

import java.awt.AlphaComposite;
import java.awt.BasicStroke;
import java.awt.Graphics2D;
import java.awt.RenderingHints;
import java.awt.geom.Path2D;
import java.awt.geom.Point2D;
import java.io.File;
import java.util.ArrayList;
import java.util.List;

import javax.swing.Action;
import javax.swing.Icon;
import javax.swing.UIManager;

import org.openstreetmap.josm.data.Bounds;
import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.visitor.BoundingXYVisitor;
import org.openstreetmap.josm.gui.MapView;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.LayerPositionStrategy;

public class SmoothOverlayLayer extends Layer {
    private static final float CORE_WIDTH = 4.0f;
    private final File sourceFile;
    private final List<SmoothCurve> curves;
    private final Bounds bounds;
    private final String geometryMode;

    public SmoothOverlayLayer(File sourceFile, List<SmoothCurve> curves, String geometryMode) {
        super("Smoothed Corridor Overlay");
        this.sourceFile = sourceFile;
        this.curves = curves;
        this.geometryMode = geometryMode == null || geometryMode.isBlank() ? "unknown" : geometryMode;
        this.bounds = computeBounds(curves);
        setOpacity(0.92);
    }

    @Override
    public void paint(Graphics2D g, MapView mv, Bounds box) {
        if (!isVisible() || curves.isEmpty()) {
            return;
        }
        Graphics2D g2 = (Graphics2D) g.create();
        try {
            g2.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON);
            g2.setRenderingHint(RenderingHints.KEY_STROKE_CONTROL, RenderingHints.VALUE_STROKE_PURE);
            float opacity = (float) Math.max(0.0, Math.min(1.0, getOpacity()));
            g2.setComposite(AlphaComposite.getInstance(AlphaComposite.SRC_OVER, opacity));
            for (SmoothCurve curve : curves) {
                Path2D path = screenPath(curve, mv);
                if (path == null) {
                    continue;
                }
                g2.setStroke(new BasicStroke(CORE_WIDTH, BasicStroke.CAP_ROUND, BasicStroke.JOIN_ROUND));
                g2.setColor(curve.color);
                g2.draw(path);
            }
        } finally {
            g2.dispose();
        }
    }

    private Path2D screenPath(SmoothCurve curve, MapView mv) {
        if (curve.points.size() < 2) {
            return null;
        }
        List<Point2D> screenPoints = new ArrayList<>();
        for (LatLon latLon : curve.points) {
            Point2D point = mv.getPoint2D(latLon);
            if (point != null) {
                screenPoints.add(point);
            }
        }
        if (screenPoints.size() < 2) {
            return null;
        }

        Path2D.Double path = new Path2D.Double();
        Point2D first = screenPoints.get(0);
        path.moveTo(first.getX(), first.getY());
        if (!curve.smoothed || screenPoints.size() < 3) {
            for (int i = 1; i < screenPoints.size(); i++) {
                Point2D point = screenPoints.get(i);
                path.lineTo(point.getX(), point.getY());
            }
            return path;
        }

        for (int i = 0; i < screenPoints.size() - 1; i++) {
            Point2D p0 = screenPoints.get(Math.max(0, i - 1));
            Point2D p1 = screenPoints.get(i);
            Point2D p2 = screenPoints.get(i + 1);
            Point2D p3 = screenPoints.get(Math.min(screenPoints.size() - 1, i + 2));
            double c1x = p1.getX() + (p2.getX() - p0.getX()) / 6.0;
            double c1y = p1.getY() + (p2.getY() - p0.getY()) / 6.0;
            double c2x = p2.getX() - (p3.getX() - p1.getX()) / 6.0;
            double c2y = p2.getY() - (p3.getY() - p1.getY()) / 6.0;
            path.curveTo(c1x, c1y, c2x, c2y, p2.getX(), p2.getY());
        }
        return path;
    }

    @Override
    public Icon getIcon() {
        return UIManager.getIcon("FileView.fileIcon");
    }

    @Override
    public String getToolTipText() {
        return "Smoothing visual overlay (" + geometryMode + " geometry)";
    }

    @Override
    public void mergeFrom(Layer from) {
        // This overlay is generated preview geometry and should not be merged into editable OSM data.
    }

    @Override
    public boolean isMergable(Layer other) {
        return false;
    }

    @Override
    public void visitBoundingBox(BoundingXYVisitor visitor) {
        if (bounds != null) {
            visitor.visit(bounds);
        }
    }

    @Override
    public Object getInfoComponent() {
        return "Smoothing overlay\n"
                + "Geometry mode: " + geometryMode + "\n"
                + "Curves: " + curves.size() + "\n"
                + "Source: " + sourceFile.getAbsolutePath();
    }

    @Override
    public Action[] getMenuEntries() {
        return new Action[0];
    }

    public String geometryMode() {
        return geometryMode;
    }

    @Override
    public LayerPositionStrategy getDefaultLayerPosition() {
        return LayerPositionStrategy.IN_FRONT;
    }

    private static Bounds computeBounds(List<SmoothCurve> curves) {
        Bounds computed = null;
        for (SmoothCurve curve : curves) {
            for (LatLon point : curve.points) {
                if (computed == null) {
                    computed = new Bounds(point);
                } else {
                    computed.extend(point);
                }
            }
        }
        return computed;
    }
}
