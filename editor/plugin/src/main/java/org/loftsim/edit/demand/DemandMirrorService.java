package org.loftsim.edit.demand;

import java.io.File;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import javax.swing.SwingUtilities;

import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.event.DataSetListenerAdapter;
import org.openstreetmap.josm.data.osm.event.DatasetEventManager;
import org.openstreetmap.josm.data.osm.event.TagsChangedEvent;
import org.openstreetmap.josm.gui.MainApplication;

import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.NetworkLayers;

/**
 * The in-memory demand mirror: one node per flow, its tags being the flow's attributes,
 * and the write-back that turns a tag edit into a write-demand call.
 */
public final class DemandMirrorService {
    private DemandMirrorService() {
    }

    /** The mirror layer, created and added on first use. Re-created when the
     *  user closes it by hand, which is a legitimate way to hide the flows. */
    public static DemandMirrorLayer requireDemandMirror() {
        installDemandMirrorWriteBack();
        for (DemandMirrorLayer existing
                : MainApplication.getLayerManager().getLayersOfType(DemandMirrorLayer.class)) {
            PluginState.demandMirrorLayer = existing;
            return existing;
        }
        PluginState.demandMirrorLayer = new DemandMirrorLayer();
        MainApplication.getLayerManager().addLayer(PluginState.demandMirrorLayer);
        refreshDemandMirror();
        return PluginState.demandMirrorLayer;
    }

    /**
     * A coordinate for the mirror nodes: the centre of the network's own nodes.
     *
     * <p>JOSM requires one - {@code DataSet.addPrimitive} throws
     * {@code DataIntegrityProblemException} for a complete node with none - and
     * a flow has no position of its own. The network's centre is the least
     * surprising answer for a value that is never drawn, never saved and never
     * read back: it keeps the mirror inside the study area rather than putting
     * phantom objects in the Gulf of Guinea.
     */
    private static LatLon networkAnchor() {
        DataSet network = NetworkLayers.networkDataSet();
        double latSum = 0.0;
        double lonSum = 0.0;
        int count = 0;
        if (network != null) {
            for (Node node : network.getNodes()) {
                if (!node.isDeleted() && node.isLatLonKnown()) {
                    latSum += node.lat();
                    lonSum += node.lon();
                    count++;
                }
            }
        }
        return count == 0 ? LatLon.ZERO : new LatLon(latSum / count, lonSum / count);
    }

    /**
     * Rebuild the mirror from config/demand_config.xml.
     *
     * <p>Rebuilt rather than patched: demand_config.xml is rewritten wholesale
     * by write-demand, so flow positions and generated flow_ids can move, and a
     * patched mirror would drift from the file it mirrors.
     *
     * <h2>Why it refuses to rebuild an unchanged mirror</h2>
     * This is the fix for the owner's fourth-batch item 1, the JOSM bug dialog
     * on the native Validate button, and the mechanism is worth recording
     * because nothing about it is obvious from the call site.
     *
     * <p>{@code DataSet.clear()} sets every one of its primitives' data set to
     * NULL (verified in the jar: {@code lambda$clear$26} walks
     * {@code allPrimitives} calling {@code setDataset(null)}). A flow node that
     * something else still holds a reference to therefore becomes an ORPHAN -
     * a live {@code Node} whose {@code getDataSet()} is null - and JOSM's own
     * code dereferences that without a guard:
     * {@code Addresses.initAddressMap} does
     * {@code primitive.getDataSet().allNonDeletedPrimitives()},
     * {@code OsmPrimitive.referrers} throws
     * {@code DataIntegrityProblemException} through {@code checkDataset}.
     *
     * <p>Something else DID hold one. {@code ValidateAction.doValidate}
     * snapshots {@code getActiveDataSet().getAllSelected()} before submitting
     * the {@code ValidationTask}, and with a flow selected the active data set
     * is this mirror - so JOSM was already iterating the selected flow node
     * when {@link LoftValidationTest#startTest} reached
     * {@link PythonBridge#collectValidatorFindings()} and, through
     * {@code requireCurrentLayerFile -> refreshSidePanels -> refreshDemandList},
     * arrived HERE and cleared it out from under JOSM. The two errors in the
     * owner's status report - an NPE on {@code getDataSet()} and, ten seconds
     * later, {@code Primitive must be part of the dataset} on a negative-id
     * tagged node sitting at the network centroid - are that one orphan, twice.
     *
     * <p>Two rules keep it from happening again:
     * <ul>
     *   <li>an UNCHANGED demand file rebuilds nothing. The overwhelmingly
     *       common call is a refresh triggered by an unrelated event (a layer
     *       opening, a menu action asking which file the layer came from), and
     *       those must be free;</li>
     *   <li>a real rebuild RE-SELECTS the new object of whichever flow was
     *       selected, so the selection can never be left empty or pointing at
     *       a primitive that is no longer in the data set.</li>
     * </ul>
     *
     * <p>And it only ever runs on the EDT. Mutating a DataSet from a worker
     * thread is illegal in JOSM whatever else is true, and the validator test
     * runs on {@code MainApplication.worker}.
     */
    public static void refreshDemandMirror() {
        if (!SwingUtilities.isEventDispatchThread()) {
            // A DataSet may not be mutated off the EDT. This is not a
            // convenience: the validator test runs on JOSM's worker.
            SwingUtilities.invokeLater(DemandMirrorService::refreshDemandMirror);
            return;
        }
        if (PluginState.demandMirrorLayer == null
                || !MainApplication.getLayerManager().containsLayer(PluginState.demandMirrorLayer)) {
            // Nothing to mirror into; the flows reappear the next time one is
            // selected, which re-creates the layer.
            PluginState.demandMirrorFlows.clear();
            PluginState.demandMirrorObjects.clear();
            return;
        }
        File current = NetworkLayers.currentLayerFile();
        File scenario = NetworkLayers.scenarioRoot(current);
        List<DemandEntry> flows = scenario == null
                ? List.of()
                : DemandEntry.readDemand(new File(new File(scenario, "config"), "demand_config.xml"));
        if (demandMirrorMatches(flows)) {
            // Nothing changed, so nothing is cleared and no live primitive is
            // orphaned. See the method comment.
            return;
        }
        DataSet ds = PluginState.demandMirrorLayer.getDataSet();
        Set<String> selectedKeys = selectedFlowKeys(ds);
        PluginState.demandMirrorSyncing = true;
        try {
            PluginState.demandMirrorFlows.clear();
            PluginState.demandMirrorObjects.clear();
            ds.clear();
            LatLon anchor = networkAnchor();
            for (DemandEntry entry : flows) {
                Node flowObject = new Node(anchor);
                for (Map.Entry<String, String> field : entry.fields) {
                    String value = field.getValue() == null ? "" : field.getValue().trim();
                    if (!value.isEmpty()) {
                        flowObject.put(field.getKey(), value);
                    }
                }
                // Added to the data set BEFORE anything can select, paint or
                // validate it, and with its coordinate already set because
                // addPrimitive rejects an incomplete node.
                ds.addPrimitive(flowObject);
                PluginState.demandMirrorFlows.put(flowObject, entry);
                PluginState.demandMirrorObjects.put(entry.selectionKey(), flowObject);
            }
            reselectFlowKeys(ds, selectedKeys);
        } finally {
            PluginState.demandMirrorSyncing = false;
        }
    }

    /**
     * Whether the mirror already holds exactly these flows, tag for tag.
     *
     * <p>Compared by the flow's selection key AND its attribute map, because
     * editing a flow's rate leaves the key alone: comparing keys only would
     * skip the rebuild that an edit needs.
     */
    private static boolean demandMirrorMatches(List<DemandEntry> flows) {
        if (PluginState.demandMirrorObjects.size() != flows.size()
                || PluginState.demandMirrorFlows.size() != flows.size()) {
            return false;
        }
        for (DemandEntry entry : flows) {
            OsmPrimitive existing = PluginState.demandMirrorObjects.get(entry.selectionKey());
            if (existing == null || existing.getDataSet() == null || existing.isDeleted()) {
                return false;
            }
            if (!existing.getKeys().equals(flowTags(entry))) {
                return false;
            }
        }
        return true;
    }

    /** One flow's attributes as the tag map its mirror object carries. */
    private static Map<String, String> flowTags(DemandEntry entry) {
        Map<String, String> tags = new LinkedHashMap<>();
        for (Map.Entry<String, String> field : entry.fields) {
            String value = field.getValue() == null ? "" : field.getValue().trim();
            if (!value.isEmpty()) {
                tags.put(field.getKey(), value);
            }
        }
        return tags;
    }

    /** The selection keys of the flows currently selected in the mirror. */
    private static Set<String> selectedFlowKeys(DataSet ds) {
        Set<String> keys = new LinkedHashSet<>();
        for (OsmPrimitive selected : ds.getAllSelected()) {
            DemandEntry entry = PluginState.demandMirrorFlows.get(selected);
            if (entry != null) {
                keys.add(entry.selectionKey());
            }
        }
        return keys;
    }

    /** Re-select the rebuilt objects of the flows that were selected before. */
    private static void reselectFlowKeys(DataSet ds, Set<String> keys) {
        List<OsmPrimitive> again = new ArrayList<>();
        for (String key : keys) {
            OsmPrimitive rebuilt = PluginState.demandMirrorObjects.get(key);
            if (rebuilt != null && rebuilt.getDataSet() == ds) {
                again.add(rebuilt);
            }
        }
        if (!again.isEmpty()) {
            ds.setSelected(again);
        }
    }

    /** The mirror's flow objects, for the runtime harnesses. */
    public static List<OsmPrimitive> demandMirrorFlowObjects() {
        return List.copyOf(PluginState.demandMirrorObjects.values());
    }

    /**
     * Whether a primitive is one flow's mirror object.
     *
     * <p>Identity lives in {@link PluginState#demandMirrorFlows}, not in a marker tag: a
     * flow object's tags are the flow's ATTRIBUTES and nothing else, which is
     * what keeps JOSM's Tags/Memberships panel showing the flow rather than the
     * plugin's bookkeeping. So "is this a flow?" is a map lookup, and it is the
     * first question {@code SchemaPanel.homogeneousClass} asks - a flow object
     * is a Node with no {@code node_type} and would otherwise be mistaken for a
     * waypoint.
     */
    public static boolean isDemandFlowObject(OsmPrimitive primitive) {
        return primitive != null && PluginState.demandMirrorFlows.containsKey(primitive);
    }

    /** The flow a mirror object represents, or null. */
    public static DemandEntry demandFlowOf(OsmPrimitive primitive) {
        return primitive == null ? null : PluginState.demandMirrorFlows.get(primitive);
    }

    /**
     * Write mirror tag edits back to demand_config.xml.
     *
     * <p>The native Tags/Memberships panel edits tags through ordinary undoable
     * commands, which is exactly what makes this work: the edit lands as a
     * TagsChangedEvent on the mirror DataSet and this listener turns the
     * object's whole tag map into a write-demand call. The Python writer stays
     * the only thing that writes demand_config.xml.
     */
    private static void installDemandMirrorWriteBack() {
        if (PluginState.demandMirrorWriteBack != null) {
            return;
        }
        PluginState.demandMirrorWriteBack = new DataSetListenerAdapter(event -> {
            if (PluginState.demandMirrorSyncing || !(event instanceof TagsChangedEvent tagsChanged)) {
                return;
            }
            if (PluginState.demandMirrorLayer == null
                    || tagsChanged.getDataset() != PluginState.demandMirrorLayer.getDataSet()) {
                return;
            }
            OsmPrimitive edited = tagsChanged.getPrimitive();
            DemandEntry entry = PluginState.demandMirrorFlows.get(edited);
            if (entry == null || PluginState.panel == null) {
                return;
            }
            PluginState.panel.writeFlowAttributes(entry, new LinkedHashMap<>(edited.getKeys()));
        });
        DatasetEventManager.getInstance().addDatasetListener(
                PluginState.demandMirrorWriteBack, DatasetEventManager.FireMode.IN_EDT_CONSOLIDATED);
    }
}
