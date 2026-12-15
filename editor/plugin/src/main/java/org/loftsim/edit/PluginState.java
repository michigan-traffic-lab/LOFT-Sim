package org.loftsim.edit;

import java.io.File;
import java.util.LinkedHashMap;
import java.util.Map;

import javax.swing.JButton;
import javax.swing.SwingUtilities;
import javax.swing.Timer;

import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.event.DataSetListenerAdapter;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

import org.loftsim.edit.demand.DemandEntry;
import org.loftsim.edit.demand.DemandMirrorLayer;
import org.loftsim.edit.menu.actions.SmoothingPreviewAction;
import org.loftsim.edit.panels.DemandPanel;
import org.loftsim.edit.panels.LocatePanel;
import org.loftsim.edit.panels.SchemaPanel;

/**
 * The plugin's static mutable state, shared across its modules: the docked panels,
 * the demand mirror bookkeeping, and the last files the Python tools reported.
 */
public final class PluginState {
    private PluginState() {
    }

    public static DemandPanel panel;

    public static SchemaPanel schemaPanel;

    public static LocatePanel locatePanel;

    public static boolean airspaceIdSyncing;

    public static boolean demandMirrorMapClickInstalled;

    public static Timer windowTitleTimer;

    /** Held so {@link ConfigureSmoothingAction} can open the preview the same
     *  way the Visualization entry does, rather than owning a second copy of it. */
    public static final SmoothingPreviewAction smoothingPreviewAction =
            new SmoothingPreviewAction();

    public static JButton autoSplitButton;

    /**
     * The in-memory demand mirror.
     *
     * <p>See {@link DemandMirrorLayer} for why this exists and how it is
     * kept out of every save path. This half is the mapping: one mirror object
     * per flow, its TAGS being that flow's attributes, and a dataset listener
     * that writes tag edits back to demand_config.xml through write-demand.
     *
     * <p>The objects are NODES. They used to be relations, on the reasoning that
     * a relation is the one OSM primitive that needs no coordinates - but that
     * is exactly what JOSM's own {@code RelationChecker} complains about, and
     * the mirror's job is to be invisible to JOSM's tests, not merely
     * geometry-free. {@link DemandMirrorLayer} records the measurement: a
     * relation draws two core errors, a node draws none, and the node's
     * coordinate never reaches the screen because the layer refuses to paint.
     * They carry NO marker tag: identity lives in these two maps, so the Tags
     * panel shows the flow's attributes and nothing else.
     */
    public static DemandMirrorLayer demandMirrorLayer;

    /** The last network data layer that was active; see
     *  {@link NetworkLayers#networkDataLayer()}. */
    public static OsmDataLayer lastNetworkDataLayer;

    /** Mirror object -> the flow it mirrors. */
    public static final Map<OsmPrimitive, DemandEntry> demandMirrorFlows = new LinkedHashMap<>();

    /** Flow selection key -> its mirror object. */
    public static final Map<String, OsmPrimitive> demandMirrorObjects = new LinkedHashMap<>();

    /** True while the mirror is being rebuilt, so the write-back listener does
     *  not mistake our own tag writes for the user's edits. */
    public static boolean demandMirrorSyncing;

    public static DataSetListenerAdapter demandMirrorWriteBack;

    /** Re-read the panels' context, on the EDT.
     *
     *  <p>{@link DemandPanel#refreshDemandList()} rebuilds the demand mirror,
     *  which is a DataSet mutation, so this may never run on a worker thread.
     *  See {@link DemandMirrorService#refreshDemandMirror()} for what happened when it did. */
    public static void refreshSidePanels() {
        if (panel == null) {
            return;
        }
        if (!SwingUtilities.isEventDispatchThread()) {
            SwingUtilities.invokeLater(PluginState::refreshSidePanels);
            return;
        }
        panel.refreshContext();
    }

    /** Re-read the scenario's demand file into the Flows list. */
    public static void refreshDemandFromProject() {
        if (panel != null) {
            panel.refreshDemandList();
        }
    }

    public static File lastValidationReport;

    public static File lastPackageManifest;
}
