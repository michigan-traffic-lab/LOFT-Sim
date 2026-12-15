package org.loftsim.edit.bridge;

import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

import org.loftsim.edit.PluginState;
import org.loftsim.edit.demand.DemandMirrorLayer;
import org.loftsim.edit.schema.CnsSiteTagSchema;
import org.loftsim.edit.schema.SemanticIds;

/**
 * Which open layer is THE airspace network, and the file and scenario folder behind it.
 */
public final class NetworkLayers {
    private NetworkLayers() {
    }

    /**
     * The data set the airspace checks run against, whatever is active.
     *
     * <p>Owner feedback, third batch, item 1: with a flow selected the
     * validation window showed nothing of ours. Selecting a flow ACTIVATES the
     * demand mirror - that is what makes the native Tags/Memberships panel show
     * the flow - and validation used to resolve "the layer" as the ACTIVE layer
     * and bail out on the mirror. So none of the airspace checks ran for
     * exactly as long as a flow was selected, which is also why
     * {@code Validate Airspace Network} looked like it did nothing.
     *
     * <p>The airspace network is a property of the PROJECT, not of whatever the
     * user last clicked, so validation resolves it the same way every other
     * airspace action does: through {@link NetworkLayers#networkDataLayer()},
     * which was added for this exact failure mode on the demand-write path.
     *
     * @return the network layer's data set, or null when no airspace network
     *         layer is open
     */
    public static DataSet networkDataSet() {
        OsmDataLayer layer = NetworkLayers.networkDataLayer();
        if (layer == null || layer instanceof DemandMirrorLayer) {
            return null;
        }
        DataSet ds = layer.getDataSet();
        return containsAirspaceNetwork(ds) ? ds : null;
    }

    /** Whether a layer holds an airspace network at all: one authored corridor
     *  way is enough, and it is what tells a LOFT layer from a background or
     *  infrastructure layer without asking the file path. */
    public static boolean containsAirspaceNetwork(DataSet ds) {
        if (ds == null) {
            return false;
        }
        for (Way way : ds.getWays()) {
            if (!way.isDeleted() && SemanticIds.isAirspaceWay(way)) {
                return true;
            }
        }
        return false;
    }

    /**
     * Whether a data set is a CNS INFRASTRUCTURE layer: CNS sites, and no
     * airspace network.
     *
     * <p>Recognised by CONTENT, not by file name. network/infrastructure.osm is
     * the conventional name but a project may have been assembled by hand, and
     * the question being asked - "is this the airspace network?" - is a question
     * about what the layer holds. Used only as a negative: an infrastructure
     * layer is never treated as the network layer, not even while it is the
     * ACTIVE one, which is exactly the state a freshly opened project is in.
     */
    public static boolean looksLikeInfrastructureLayer(DataSet ds) {
        if (ds == null || containsAirspaceNetwork(ds)) {
            return false;
        }
        for (Node node : ds.getNodes()) {
            if (!node.isDeleted() && CnsSiteTagSchema.isInfrastructureCandidate(node)) {
                return true;
            }
        }
        return false;
    }

    /**
     * The data layer the LOFT tools operate on.
     *
     * <p>Not simply the active layer any more: selecting a flow makes the
     * in-memory demand mirror active, and the mirror HAS no file - so
     * "the current layer" would have gone null exactly while the user was
     * editing a flow, and every demand write would have refused. The mirror
     * is skipped, and the last network layer that WAS active stands in for
     * it.
     */
    public static OsmDataLayer networkDataLayer() {
        org.openstreetmap.josm.gui.layer.MainLayerManager layers =
                MainApplication.getLayerManager();
        Layer active = layers.getActiveLayer();
        // 1. The ACTIVE layer, but only when it really holds an airspace
        //    network. Trusting the active layer merely for not being the
        //    demand mirror is what broke: infrastructure.osm is downloaded
        //    last, so it is on TOP and ACTIVE the moment a project opens,
        //    and it was handed back as "the network layer". networkDataSet()
        //    then rejected it - correctly, it holds no corridors - and every
        //    LOFT check silently returned nothing until the owner switched
        //    layers by hand. The mirror was never the special case; it was
        //    one instance of "the active layer is not the network layer".
        if (isNetworkCandidate(active)
                && containsAirspaceNetwork(((OsmDataLayer) active).getDataSet())) {
            return (OsmDataLayer) active;
        }
        // 2. The last layer that WAS the network, if it is still open and
        //    still holds one.
        if (PluginState.lastNetworkDataLayer != null
                && layers.containsLayer(PluginState.lastNetworkDataLayer)
                && containsAirspaceNetwork(PluginState.lastNetworkDataLayer.getDataSet())) {
            return PluginState.lastNetworkDataLayer;
        }
        // 3. ANY open layer that holds an airspace network, whatever is
        //    active. This is the clause that makes the checks independent of
        //    layer order.
        for (OsmDataLayer candidate : layers.getLayersOfType(OsmDataLayer.class)) {
            if (isNetworkCandidate(candidate)
                    && containsAirspaceNetwork(candidate.getDataSet())) {
                return candidate;
            }
        }
        // 4. No layer holds a network yet. That is the legitimate state of a
        //    project whose first corridor has not been drawn, so fall back to
        //    a plausible target rather than refusing to work - but never to
        //    the CNS infrastructure layer, which is a different file with a
        //    different owner even when it is the active one.
        if (isNetworkCandidate(active)
                && !looksLikeInfrastructureLayer(((OsmDataLayer) active).getDataSet())) {
            return (OsmDataLayer) active;
        }
        if (PluginState.lastNetworkDataLayer != null && layers.containsLayer(PluginState.lastNetworkDataLayer)) {
            return PluginState.lastNetworkDataLayer;
        }
        for (OsmDataLayer candidate : layers.getLayersOfType(OsmDataLayer.class)) {
            if (isNetworkCandidate(candidate)
                    && candidate.getAssociatedFile() != null
                    && !looksLikeInfrastructureLayer(candidate.getDataSet())) {
                return candidate;
            }
        }
        return null;
    }

    /** A data layer that could be the network: not the demand mirror, which
     *  holds flows rather than airspace objects and has no file. */
    private static boolean isNetworkCandidate(Layer layer) {
        return layer instanceof OsmDataLayer && !(layer instanceof DemandMirrorLayer);
    }

    /**
     * The file behind the network layer, WITHOUT ever opening a chooser.
     *
     * <p>Owner feedback, third batch, item 4: clicking a flow raised a
     * "Save OSM file" chooser. This is where it came from.
     * {@code SaveAction.getFile(layer)} is not a getter - verified in the
     * jar, it falls through to {@code layer.createAndOpenSaveFileChooser()}
     * whenever the layer has no associated file, or has one that no longer
     * exists. Every LOFT action that merely wanted to ASK which file a layer
     * came from could therefore raise a save dialog, and the loop above ran
     * it once per candidate layer.
     *
     * <p>{@code getAssociatedFile()} is the getter. A layer with no file
     * gets the plain notification in {@link #requireCurrentLayerFile()}
     * instead: "save this layer first" is a sentence, not a file chooser.
     */
    public static File currentLayerFile() {
        OsmDataLayer layer = networkDataLayer();
        if (layer == null) {
            return null;
        }
        return layer.getAssociatedFile();
    }

    public static File requireCurrentLayerFile() {
        return requireCurrentLayerFile(true);
    }

    /**
     * The network layer's file, with unsaved edits snapshotted to it first.
     *
     * @param refreshPanels whether to re-read the side panels afterwards.
     *        FALSE for the validator, and the reason is the whole of the
     *        owner's fourth-batch item 1: refreshing the Demand panel
     *        rebuilds the demand mirror's DataSet, and the validator reaches
     *        this method from {@code LoftValidationTest.startTest} - on
     *        JOSM's worker, in the middle of a validation run whose
     *        primitive collection JOSM has ALREADY snapshotted. Clearing the
     *        mirror there orphaned the selected flow node under JOSM's feet
     *        and crashed the run. A validator has no business refreshing a
     *        panel anyway: it reads, it does not edit.
     */
    public static File requireCurrentLayerFile(boolean refreshPanels) {
        File file = currentLayerFile();
        if (file == null) {
            Log.notify("Open or save a .osm layer before running this action.");
            return null;
        }
        OsmDataLayer layer = networkDataLayer();
        if (layer != null && layer.isModified()) {
            Log.notify("Writing current layer snapshot so LOFT-Sim tools see the latest OSM...");
            if (!LayerSnapshots.writeLayerSnapshot(layer, file)) {
                if (refreshPanels) {
                    PluginState.refreshSidePanels();
                }
                return null;
            }
        }
        if (refreshPanels) {
            PluginState.refreshSidePanels();
        }
        return file;
    }

    public static File requireCurrentLayerFileWithoutSnapshot() {
        File file = currentLayerFile();
        if (file == null) {
            Log.notify("Open or save a .osm layer before running this action.");
            return null;
        }
        return file;
    }

    public static File scenarioRoot(File current) {
        if (current == null) {
            return null;
        }
        File parent = current.getParentFile();
        if (parent != null && "network".equals(parent.getName())) {
            return parent.getParentFile();
        }
        return null;
    }

    public static File requireScenarioRoot(File current) {
        File scenario = scenarioRoot(current);
        if (scenario == null) {
            Log.notify("Current layer is not inside an Editor scenario network/ folder.");
            return null;
        }
        return scenario;
    }

    public static List<OsmDataLayer> dataLayersForFile(File file) {
        List<OsmDataLayer> matches = new ArrayList<>();
        for (OsmDataLayer layer : MainApplication.getLayerManager().getLayersOfType(OsmDataLayer.class)) {
            File layerFile = layer.getAssociatedFile();
            if (sameFile(layerFile, file)) {
                matches.add(layer);
            }
        }
        return matches;
    }

    static boolean sameFile(File left, File right) {
        if (left == null || right == null) {
            return false;
        }
        try {
            return left.getCanonicalFile().equals(right.getCanonicalFile());
        } catch (IOException ex) {
            return left.getAbsoluteFile().equals(right.getAbsoluteFile());
        }
    }
}
