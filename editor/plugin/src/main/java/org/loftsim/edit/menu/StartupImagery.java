package org.loftsim.edit.menu;

import javax.swing.SwingUtilities;

import org.openstreetmap.josm.data.imagery.ImageryInfo;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.ImageryLayer;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.LayerManager;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.spi.preferences.Config;

import org.loftsim.edit.bridge.NetworkLayers;

/**
 * Optional startup imagery, enabled by the launcher through the {@code loft.edit.with_imagery}
 * preference.
 */
public final class StartupImagery {
    private StartupImagery() {
    }

    /** Set by the launcher ({@code --with-imagery}); also honoured as a system property. */
    public static final String STARTUP_IMAGERY_PROPERTY = "loft.edit.with_imagery";

    private static final String STARTUP_IMAGERY_TITLE = "Esri World Imagery";

    private static final String STARTUP_IMAGERY_URL =
            "tms[22]:https://services.arcgisonline.com/ArcGIS/rest/services/"
                    + "World_Imagery/MapServer/tile/{zoom}/{y}/{x}";

    private static LayerManager.LayerChangeListener startupImageryLoader;

    private static boolean startupImageryLoaded;

    /**
     * Optional startup imagery, enabled by the launcher with
     * {@code --with-imagery}.
     *
     * <p>The launcher already writes Esri World Imagery into JOSM's imagery
     * preferences so the menu entry exists. This hook is the extra step the
     * owner asked for: actually opening the imagery layer when a project opens.
     * It waits until a data layer exists, adds the imagery without making it the
     * active layer, and never duplicates a layer the user already opened by
     * hand.
     */
    public static void installStartupImageryLoader() {
        if (startupImageryLoader != null) {
            return;
        }
        startupImageryLoader = new LayerManager.LayerChangeListener() {
            @Override
            public void layerAdded(LayerManager.LayerAddEvent event) {
                SwingUtilities.invokeLater(StartupImagery::maybeAddStartupImagery);
            }

            @Override
            public void layerRemoving(LayerManager.LayerRemoveEvent event) {
                // Opening imagery is startup-only; removals are the user's choice.
            }

            @Override
            public void layerOrderChanged(LayerManager.LayerOrderChangeEvent event) {
                // Layer order does not create a missing project data layer.
            }
        };
        MainApplication.getLayerManager().addAndFireLayerChangeListener(startupImageryLoader);
    }

    public static void maybeAddStartupImagery() {
        if (startupImageryLoaded || !startupImageryRequested()
                || MainApplication.getMap() == null
                || MainApplication.getLayerManager().getLayersOfType(OsmDataLayer.class).isEmpty()) {
            return;
        }
        for (ImageryLayer layer : MainApplication.getLayerManager().getLayersOfType(ImageryLayer.class)) {
            if (STARTUP_IMAGERY_TITLE.equals(layer.getName())) {
                startupImageryLoaded = true;
                return;
            }
        }
        ImageryInfo info = new ImageryInfo(STARTUP_IMAGERY_TITLE, STARTUP_IMAGERY_URL);
        Layer layer = ImageryLayer.create(info);
        if (layer == null) {
            return;
        }
        startupImageryLoaded = true;
        MainApplication.getLayerManager().addLayer(layer, false);
        OsmDataLayer network = NetworkLayers.networkDataLayer();
        if (network != null) {
            MainApplication.getLayerManager().setActiveLayer(network);
        }
    }

    private static boolean startupImageryRequested() {
        String value = System.getProperty(
                STARTUP_IMAGERY_PROPERTY,
                Config.getPref().get(STARTUP_IMAGERY_PROPERTY, "false"));
        return "true".equalsIgnoreCase(value);
    }
}
