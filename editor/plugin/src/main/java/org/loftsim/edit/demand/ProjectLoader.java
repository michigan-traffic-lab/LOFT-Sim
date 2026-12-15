package org.loftsim.edit.demand;

import javax.swing.SwingUtilities;

import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.LayerManager;

import org.loftsim.edit.PluginState;

/**
 * Loads the project's demand with the project, by re-reading it whenever a data layer
 * comes or goes.
 */
public final class ProjectLoader {
    private ProjectLoader() {
    }

    private static LayerManager.LayerChangeListener demandProjectLoader;

    /**
     * Load the project's demand with the project, not on request.
     *
     * <p>Owner feedback, third batch, item 4: the Flows list was EMPTY on
     * startup and only filled in by a menu item. A scenario is a FOLDER that
     * already contains config/demand_config.xml, and the launcher already opens
     * airspace_network.osm, infrastructure.osm and the basemap from it - so the
     * demand belongs in the same breath. Fourth batch, item 2: that menu item is
     * gone entirely. A panel is reached from the left sidebar, and the Demand
     * dockable's own toggle button is what re-shows it; see
     * {@link LoftEditPlugin#installPanel(MapFrame)} for the boolean that was hiding it.
     *
     * <p>The hook is layerAdded rather than the map-frame listener because the
     * map frame is created with the FIRST layer, which need not be the network:
     * refreshing only then would read the demand of whatever happened to open
     * first. Every added data layer re-resolves the scenario and re-reads the
     * file, which is cheap and is also what makes the list correct when the user
     * opens a second project later in the session.
     */
    public static void installDemandProjectLoader() {
        if (demandProjectLoader != null) {
            return;
        }
        demandProjectLoader = new LayerManager.LayerChangeListener() {
            @Override
            public void layerAdded(LayerManager.LayerAddEvent event) {
                if (event.getAddedLayer() instanceof DemandMirrorLayer) {
                    // Our own mirror; refreshing on it would recurse.
                    return;
                }
                SwingUtilities.invokeLater(PluginState::refreshDemandFromProject);
            }

            @Override
            public void layerRemoving(LayerManager.LayerRemoveEvent event) {
                if (event.getRemovedLayer() instanceof DemandMirrorLayer) {
                    return;
                }
                SwingUtilities.invokeLater(PluginState::refreshDemandFromProject);
            }

            @Override
            public void layerOrderChanged(LayerManager.LayerOrderChangeEvent event) {
                // The demand does not depend on layer order.
            }
        };
        MainApplication.getLayerManager().addAndFireLayerChangeListener(demandProjectLoader);
    }
}
