package org.loftsim.edit.bridge;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.OutputStreamWriter;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Arrays;
import java.util.List;

import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.io.OsmWriter;
import org.openstreetmap.josm.io.OsmWriterFactory;
import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.PluginState;
import org.loftsim.edit.demand.LocalUploadGuard;

/**
 * Writes layers to their files so the Python tools see what the user sees, and finds the
 * reports and manifests those tools leave behind.
 */
public final class LayerSnapshots {
    private LayerSnapshots() {
    }

    public static File temporaryCurrentNetworkSnapshot(File fallbackNetwork) {
        OsmDataLayer layer = NetworkLayers.networkDataLayer();
        if (layer == null) {
            return fallbackNetwork;
        }
        try {
            File snapshot = Files.createTempFile("loft-edit-network-", ".osm").toFile();
            snapshot.deleteOnExit();
            if (!writeLayerSnapshot(layer, snapshot, false)) {
                return null;
            }
            return snapshot;
        } catch (IOException ex) {
            Logging.error(ex);
            Log.notify("Could not prepare the current network for demand editing: " + ex.getMessage());
            return null;
        }
    }

    public static boolean writeLayerSnapshot(OsmDataLayer layer, File file) {
        return writeLayerSnapshot(layer, file, true);
    }

    public static boolean writeLayerSnapshot(OsmDataLayer layer, File file, boolean markLayerSaved) {
        File parent = file.getParentFile();
        if (parent != null) {
            parent.mkdirs();
        }
        if (markLayerSaved && LocalUploadGuard.isLocalAirspaceFile(file)) {
            layer.setUploadDiscouraged(true);
        }
        layer.getDataSet().getReadLock().lock();
        try (
                PrintWriter printWriter = new PrintWriter(new OutputStreamWriter(
                        new FileOutputStream(file), StandardCharsets.UTF_8));
                OsmWriter writer = OsmWriterFactory.createOsmWriter(printWriter, false, "0.6")) {
            writer.write(layer.getDataSet());
        } catch (IOException | RuntimeException ex) {
            Logging.error(ex);
            Log.notify("Could not write the current layer snapshot: " + ex.getMessage());
            return false;
        } finally {
            layer.getDataSet().getReadLock().unlock();
        }
        if (markLayerSaved) {
            layer.onPostSaveToFile();
        }
        return true;
    }

    public static boolean snapshotOpenScenarioLayerIfModified(File network, String siblingNetworkFileName) {
        File scenario = NetworkLayers.scenarioRoot(network);
        if (scenario == null || siblingNetworkFileName == null || siblingNetworkFileName.isBlank()) {
            return true;
        }
        File sibling = new File(new File(scenario, "network"), siblingNetworkFileName);
        List<OsmDataLayer> targetLayers = NetworkLayers.dataLayersForFile(sibling);
        if (targetLayers.size() == 1) {
            OsmDataLayer layer = targetLayers.get(0);
            if (!layer.isModified()) {
                return true;
            }
            Log.notify("Saving " + siblingNetworkFileName + " before running validation...");
            return writeLayerSnapshot(layer, sibling);
        }
        for (OsmDataLayer layer : targetLayers) {
            if (layer.isModified()) {
                Log.notify("The scenario has unsaved edits in multiple open "
                        + siblingNetworkFileName + " layers. Save or close duplicate layers, then retry.");
                return false;
            }
        }
        return true;
    }

    public static boolean snapshotCurrentNetworkIfNeeded(File network) {
        List<OsmDataLayer> targetLayers = NetworkLayers.dataLayersForFile(network);
        if (targetLayers.size() == 1 && targetLayers.get(0).isModified()) {
            Log.notify("Saving the current network before running command...");
            boolean ok = writeLayerSnapshot(targetLayers.get(0), network);
            if (!ok) {
                PluginState.refreshSidePanels();
            }
            return ok;
        }
        for (OsmDataLayer layer : targetLayers) {
            if (layer.isModified()) {
                Log.notify("The current network has unsaved edits in multiple open layers. "
                        + "Save or close duplicate layers, then retry.");
                return false;
            }
        }
        return true;
    }

    public static File validationReportPath(File input) {
        File scenario = NetworkLayers.scenarioRoot(input);
        if (scenario != null) {
            return new File(new File(new File(scenario, "export"), "validation"), "validation_report.html");
        }
        return new File(input.getParentFile(), "validation_report.html");
    }

    public static File latestValidationReportFromOpenLayers() {
        File best = null;
        long bestModified = Long.MIN_VALUE;
        for (Layer layer : MainApplication.getLayerManager().getLayers()) {
            if (!(layer instanceof OsmDataLayer)) {
                continue;
            }
            File layerFile = layer.getAssociatedFile();
            if (layerFile == null) {
                continue;
            }
            File candidate = validationReportPath(layerFile);
            if (candidate.isFile() && candidate.lastModified() > bestModified) {
                best = candidate;
                bestModified = candidate.lastModified();
            }
        }
        return best;
    }

    public static File latestPackageManifest(File scenario) {
        if (PluginState.lastPackageManifest != null && PluginState.lastPackageManifest.isFile()) {
            return PluginState.lastPackageManifest;
        }
        File defaultManifest = scenario == null ? null
                : new File(new File(new File(scenario, "export"), "package"), "package_manifest.json");
        if (defaultManifest != null && defaultManifest.isFile()) {
            return defaultManifest;
        }
        File export = scenario == null ? null : new File(scenario, "export");
        if (export == null || !export.isDirectory()) {
            return defaultManifest;
        }
        File[] candidates = export.listFiles(file ->
                file.isDirectory() && new File(file, "package_manifest.json").isFile());
        if (candidates == null || candidates.length == 0) {
            return defaultManifest;
        }
        Arrays.sort(candidates, (left, right) -> Long.compare(
                new File(right, "package_manifest.json").lastModified(),
                new File(left, "package_manifest.json").lastModified()));
        return new File(candidates[0], "package_manifest.json");
    }
}
