package org.loftsim.edit.overlays;

import java.awt.Color;
import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

import javax.swing.SwingUtilities;
import javax.xml.parsers.DocumentBuilderFactory;

import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.tools.Logging;

import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.bridge.NetworkLayers;

/**
 * Shows, hides and loads the Visualization overlays; the layer manager is their only state.
 */
public final class OverlayManager {
    private OverlayManager() {
    }

    public static boolean shouldPaintCorridorLineOverlay(Layer layer) {
        if (layer == null || !layer.isVisible()) {
            return false;
        }
        for (Layer candidate : MainApplication.getLayerManager().getLayers()) {
            if (candidate.isVisible() && isCorridorLineOverlay(candidate)) {
                return candidate == layer;
            }
        }
        return true;
    }

    private static boolean isCorridorLineOverlay(Layer layer) {
        return layer instanceof AltitudeColorLayer
                || layer instanceof DemandFlowLayer;
    }

    /** Whether an overlay of this kind is currently in the layer manager.
     *
     *  <p>The layer manager IS the state of an overlay - there is no second
     *  flag to keep in step with it - which is what lets the Visualization
     *  menu's checkmarks be read off it rather than remembered. */
    public static boolean overlayShown(Class<? extends Layer> overlay) {
        return MainApplication.getLayerManager() != null
                && !MainApplication.getLayerManager().getLayersOfType(overlay).isEmpty();
    }

    /** Drop the smoothing preview overlay, wherever the request came from:
     *  the Visualization entry unchecking it, or Configure Corridor Smoothing
     *  turning smoothing off and leaving a curve nothing asks for. */
    public static void closeSmoothingPreview() {
        SwingUtilities.invokeLater(() -> {
            for (SmoothOverlayLayer layer : new ArrayList<>(
                    MainApplication.getLayerManager().getLayersOfType(SmoothOverlayLayer.class))) {
                MainApplication.getLayerManager().removeLayer(layer);
            }
            if (MainApplication.getMap() != null && MainApplication.getMap().mapView != null) {
                MainApplication.getMap().mapView.repaint();
            }
        });
    }

    public static void toggleAltitudeColoring() {
        SwingUtilities.invokeLater(() -> {
            List<AltitudeColorLayer> existing = new ArrayList<>(
                    MainApplication.getLayerManager().getLayersOfType(AltitudeColorLayer.class));
            if (!existing.isEmpty()) {
                for (AltitudeColorLayer layer : existing) {
                    MainApplication.getLayerManager().removeLayer(layer);
                }
                Log.append("Altitude coloring overlay hidden.");
            } else {
                boolean hasData = MainApplication.getLayerManager().getActiveDataLayer() != null
                        || !MainApplication.getLayerManager().getLayersOfType(OsmDataLayer.class).isEmpty();
                if (!hasData) {
                    Log.notify("Open the airspace network layer before toggling altitude coloring.");
                    return;
                }
                MainApplication.getLayerManager().addLayer(new AltitudeColorLayer());
                Log.append("Altitude coloring overlay shown (deep blue = low, yellow = high).");
            }
            if (MainApplication.getMap() != null && MainApplication.getMap().mapView != null) {
                MainApplication.getMap().mapView.repaint();
            }
        });
    }

    public static void toggleDemandFlow() {
        SwingUtilities.invokeLater(() -> {
            List<DemandFlowLayer> existing = new ArrayList<>(
                    MainApplication.getLayerManager().getLayersOfType(DemandFlowLayer.class));
            if (!existing.isEmpty()) {
                for (DemandFlowLayer layer : existing) {
                    MainApplication.getLayerManager().removeLayer(layer);
                }
                Log.append("Demand Flow overlay hidden.");
            } else {
                OsmDataLayer network = NetworkLayers.networkDataLayer();
                if (network == null || network.getDataSet() == null) {
                    Log.notify("Open the airspace network layer before toggling Demand Flow.");
                    return;
                }
                File scenario = NetworkLayers.scenarioRoot(network.getAssociatedFile());
                File demand = scenario == null
                        ? null
                        : new File(new File(scenario, "config"), "demand_config.xml");
                if (demand == null || !demand.isFile()) {
                    Log.notify("Write demand_config.xml before toggling Demand Flow.");
                    return;
                }
                MainApplication.getLayerManager().addLayer(new DemandFlowLayer());
                Log.append("Demand Flow overlay shown (corridor value = sum of route demand using it).");
            }
            if (MainApplication.getMap() != null && MainApplication.getMap().mapView != null) {
                MainApplication.getMap().mapView.repaint();
            }
        });
    }

    public static void toggleCnsInfrastructureCoverage() {
        SwingUtilities.invokeLater(() -> {
            List<CnsCoverageLayer> existing = new ArrayList<>(
                    MainApplication.getLayerManager().getLayersOfType(CnsCoverageLayer.class));
            if (!existing.isEmpty()) {
                for (CnsCoverageLayer layer : existing) {
                    MainApplication.getLayerManager().removeLayer(layer);
                }
                Log.append("CNS infrastructure coverage overlay hidden.");
            } else {
                boolean hasData = MainApplication.getLayerManager().getActiveDataLayer() != null
                        || !MainApplication.getLayerManager().getLayersOfType(OsmDataLayer.class).isEmpty();
                if (!hasData) {
                    Log.notify("Open the airspace network layer before toggling CNS infrastructure coverage.");
                    return;
                }
                MainApplication.getLayerManager().addLayer(new CnsCoverageLayer());
                Log.append("CNS infrastructure coverage overlay shown (solid = coverage_radius, dashed = core_radius).");
            }
            if (MainApplication.getMap() != null && MainApplication.getMap().mapView != null) {
                MainApplication.getMap().mapView.repaint();
            }
        });
    }

    public static void openSmoothOverlay(File file) {
        if (!file.exists()) {
            Log.append("Smoothing geometry cache was not created: " + file.getAbsolutePath());
            Log.notify("Smoothing preview was not created. See the JOSM log (Help > Show Status Report).");
            return;
        }
        SmoothOverlayLayer overlay;
        try {
            overlay = parseSmoothOverlay(file);
        } catch (Exception ex) {
            Log.append("Failed to load smoothing preview overlay: " + ex.getMessage());
            Log.notify("Could not load smoothing preview overlay.");
            return;
        }
        SwingUtilities.invokeLater(() -> {
            for (SmoothOverlayLayer oldLayer : new ArrayList<>(
                    MainApplication.getLayerManager().getLayersOfType(SmoothOverlayLayer.class))) {
                MainApplication.getLayerManager().removeLayer(oldLayer);
            }
            MainApplication.getLayerManager().addLayer(overlay);
            if (MainApplication.getMap() != null && MainApplication.getMap().mapView != null) {
                MainApplication.getMap().mapView.repaint();
            }
            Log.append("Opened smoothing visual overlay: " + file.getAbsolutePath());
            if ("raw".equalsIgnoreCase(overlay.geometryMode())) {
                Log.append("WARNING: smoothing preview geometry is raw. Check config/additional.xml network_smoothing.enabled.");
                Log.notify("Smoothing preview is using raw geometry. Enable smoothing in additional.xml.");
            }
            Log.append("Layers now: " + layerNamesForLog());
        });
    }

    private static String layerNamesForLog() {
        List<String> names = new ArrayList<>();
        for (Layer layer : MainApplication.getLayerManager().getLayers()) {
            names.add(layer.getName());
        }
        return String.join(" | ", names);
    }

    private static SmoothOverlayLayer parseSmoothOverlay(File file) throws Exception {
        DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
        try {
            factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            factory.setFeature("http://xml.org/sax/features/external-general-entities", false);
            factory.setFeature("http://xml.org/sax/features/external-parameter-entities", false);
        } catch (Exception ex) {
            Logging.debug(ex);
        }
        factory.setExpandEntityReferences(false);
        Document document = factory.newDocumentBuilder().parse(file);
        document.getDocumentElement().normalize();

        Map<String, LatLon> nodes = new HashMap<>();
        NodeList nodeElements = document.getElementsByTagName("node");
        for (int i = 0; i < nodeElements.getLength(); i++) {
            Element nodeElement = (Element) nodeElements.item(i);
            String id = nodeElement.getAttribute("id");
            if (id == null || id.isBlank()) {
                continue;
            }
            try {
                double lat = Double.parseDouble(nodeElement.getAttribute("lat"));
                double lon = Double.parseDouble(nodeElement.getAttribute("lon"));
                nodes.put(id, new LatLon(lat, lon));
            } catch (NumberFormatException ex) {
                Logging.debug(ex);
            }
        }

        List<SmoothCurve> curves = new ArrayList<>();
        String geometryMode = "unknown";
        NodeList wayElements = document.getElementsByTagName("way");
        for (int i = 0; i < wayElements.getLength(); i++) {
            Element wayElement = (Element) wayElements.item(i);
            Map<String, String> tags = directTags(wayElement);
            if (!"air".equals(tags.get("route")) && !"yes".equals(tags.get("airspace"))) {
                continue;
            }
            List<LatLon> points = new ArrayList<>();
            for (Element ndElement : directChildElements(wayElement, "nd")) {
                LatLon point = nodes.get(ndElement.getAttribute("ref"));
                if (point != null) {
                    points.add(point);
                }
            }
            if (points.size() < 2) {
                continue;
            }
            String curveMode = tags.getOrDefault("loft_geometry_mode", "raw");
            if ("unknown".equals(geometryMode)) {
                geometryMode = curveMode;
            } else if (!geometryMode.equals(curveMode)) {
                geometryMode = "mixed";
            }
            curves.add(new SmoothCurve(
                    points,
                    colorForPreview(tags),
                    !"raw".equalsIgnoreCase(curveMode),
                    labelForPreview(tags, curves.size())));
        }
        if (curves.isEmpty()) {
            throw new IOException("no air route/corridor ways found in " + file.getAbsolutePath());
        }
        return new SmoothOverlayLayer(file, curves, geometryMode);
    }

    private static Map<String, String> directTags(Element parent) {
        Map<String, String> tags = new HashMap<>();
        for (Element tagElement : directChildElements(parent, "tag")) {
            String key = tagElement.getAttribute("k");
            if (!key.isBlank()) {
                tags.put(key, tagElement.getAttribute("v"));
            }
        }
        return tags;
    }

    private static List<Element> directChildElements(Element parent, String tagName) {
        List<Element> elements = new ArrayList<>();
        NodeList children = parent.getChildNodes();
        for (int i = 0; i < children.getLength(); i++) {
            org.w3c.dom.Node child = children.item(i);
            if (child instanceof Element) {
                Element element = (Element) child;
                if (tagName.equals(element.getTagName())) {
                    elements.add(element);
                }
            }
        }
        return elements;
    }

    /** Preview colour by STRUCTURAL class: the only way classification
     *  there is. The retired way labels/flags key nothing.
     *
     *  <p>One colour per CLASS, not per corridor. This used to cycle a
     *  six-colour palette by curve index, which dressed the preview up as
     *  an encoding: adjacent corridors got different colours that meant
     *  nothing, and the reader went looking for the meaning. The preview's
     *  one question is "what shape will the simulator fly" -- the geometry
     *  answers it, so identity stays with the hover/label, and colour is
     *  left to say the only thing it knows: terminal way or corridor. */
    private static Color colorForPreview(Map<String, String> tags) {
        if ("vertiport_terminal".equals(tags.getOrDefault("way_type", ""))) {
            return new Color(35, 111, 213);
        }
        return new Color(0, 156, 116);
    }

    private static String labelForPreview(Map<String, String> tags, int index) {
        String label = tags.getOrDefault("corridor_id", "").trim();
        if (label.isBlank()) {
            label = tags.getOrDefault("source_corridor_id", "").trim();
        }
        return label.isBlank() ? "curve_" + index : label;
    }
}
