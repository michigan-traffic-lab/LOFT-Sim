package org.loftsim.edit.demand;

import java.io.File;
import java.io.IOException;
import java.util.Locale;

import javax.swing.SwingUtilities;

import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.LayerManager;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

import org.loftsim.edit.bridge.PythonBridge;

/**
 * Marks every local airspace layer upload-discouraged: these files are scenario inputs,
 * never OSM data.
 */
public final class LocalUploadGuard {
    private LocalUploadGuard() {
    }

    private static LayerManager.LayerChangeListener localUploadGuard;

    public static void installLocalUploadGuard() {
        if (localUploadGuard != null) {
            return;
        }
        localUploadGuard = new LayerManager.LayerChangeListener() {
            @Override
            public void layerAdded(LayerManager.LayerAddEvent event) {
                Layer layer = event.getAddedLayer();
                markLocalLayerUploadDiscouraged(layer);
                SwingUtilities.invokeLater(() -> markLocalLayerUploadDiscouraged(layer));
            }

            @Override
            public void layerRemoving(LayerManager.LayerRemoveEvent event) {
                // Nothing to clean up.
            }

            @Override
            public void layerOrderChanged(LayerManager.LayerOrderChangeEvent event) {
                // Upload policy does not depend on layer order.
            }
        };
        MainApplication.getLayerManager().addAndFireLayerChangeListener(localUploadGuard);
    }

    private static void markLocalLayerUploadDiscouraged(Layer layer) {
        if (!(layer instanceof OsmDataLayer dataLayer)) {
            return;
        }
        File file = dataLayer.getAssociatedFile();
        if (!LocalUploadGuard.isLocalAirspaceFile(file)) {
            return;
        }
        dataLayer.setUploadDiscouraged(true);
    }

    public static boolean isLocalAirspaceFile(File file) {
        if (file == null || !file.getName().toLowerCase(Locale.ROOT).endsWith(".osm")) {
            return false;
        }
        try {
            File root = PythonBridge.repoRoot().getCanonicalFile();
            File candidate = file.getCanonicalFile();
            String rootPath = root.getPath();
            String candidatePath = candidate.getPath();
            return candidatePath.equals(rootPath)
                    || candidatePath.startsWith(rootPath + File.separator);
        } catch (IOException ex) {
            String rootPath = PythonBridge.repoRoot().getAbsoluteFile().getPath();
            String candidatePath = file.getAbsoluteFile().getPath();
            return candidatePath.equals(rootPath)
                    || candidatePath.startsWith(rootPath + File.separator);
        }
    }
}
