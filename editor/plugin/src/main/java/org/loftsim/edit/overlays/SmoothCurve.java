package org.loftsim.edit.overlays;

import java.awt.Color;
import java.util.List;

import org.openstreetmap.josm.data.coor.LatLon;

public class SmoothCurve {
    public final List<LatLon> points;
    public final Color color;
    public final boolean smoothed;
    public final String label;

    public SmoothCurve(List<LatLon> points, Color color, boolean smoothed, String label) {
        this.points = points;
        this.color = color;
        this.smoothed = smoothed;
        this.label = label;
    }
}
