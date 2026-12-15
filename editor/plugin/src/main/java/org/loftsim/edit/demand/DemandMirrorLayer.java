package org.loftsim.edit.demand;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.awt.Graphics2D;
import java.io.File;

import org.openstreetmap.josm.data.Bounds;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.visitor.BoundingXYVisitor;
import org.openstreetmap.josm.gui.MapView;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

/**
 * The in-memory demand mirror: one lightweight object per {@code <flow>}, so a
 * flow's attributes appear in JOSM's NATIVE Tags/Memberships panel.
 *
 * <p>Owner's model, and it is the right one: clicking a route relation shows
 * route parameters in the native Tags panel, so clicking a flow should show flow
 * parameters there. The Demand panel's only job is to let you SELECT a flow.
 *
 * <p>The obstacle is that a flow is not an OSM object - it lives in
 * {@code config/demand_config.xml}. The previously deleted {@code demand:*}
 * implementation solved that by stamping flow attributes onto the route
 * relation, which broke editing, polluted the network file on save, and bound
 * one flow to one route when a route can host many. This layer is the opposite
 * approach: the flows get their own DataSet, which the native panel can drive
 * because {@code SelectionEventManager} forwards selection events from the
 * ACTIVE data set (verified in the JOSM jar: on an active-layer change it
 * removes itself as a listener from the previous DataSet and registers on
 * {@code getActiveDataSet()}). Selecting a flow therefore activates this layer;
 * the network layer is one click away in the Layers list and is untouched.
 *
 * <h2>It is never saved. Ever.</h2>
 * Every route by which JOSM could write a layer to disk is closed here, and
 * this is the part that must not regress - the mirror must never touch
 * {@code airspace_network.osm} or {@code infrastructure.osm}, and must never
 * become an .osm file of its own:
 * <ul>
 *   <li>{@link #isSavable()} false - File&gt;Save / Save As refuse it, AND
 *       {@code AutosaveTask.layerAdded} checks exactly this before registering a
 *       layer, so the mirror never enters the autosave rotation;</li>
 *   <li>{@link #requiresSaveToFile()} / {@link #requiresUploadToServer()} false
 *       - the exit and "unsaved changes" prompts never mention it;</li>
 *   <li>{@link #isUploadable()} / {@link #isDownloadable()} false, upload
 *       discouraged;</li>
 *   <li>{@link #autosave(File)} does nothing, belt and braces;</li>
 *   <li>{@link #isMergable(Layer)} false - it cannot be merged into the network
 *       layer, which is how flow tags would otherwise reach the network file.
 *       One false side suffices in BOTH directions: JOSM's
 *       {@code LayerListModel.getPossibleMergeTargets} requires MUTUAL
 *       mergability ({@code target.isMergable(source) &&
 *       source.isMergable(target)});</li>
 *   <li>{@link #setAssociatedFile(File)} REFUSES to bind a file, so
 *       {@code getAssociatedFile()} stays null for the layer's whole life and
 *       no exporter has a target to write to.</li>
 * </ul>
 *
 * <h2>The flow objects are NODES, and this layer draws nothing</h2>
 * Owner feedback, third batch, item 1: with a flow selected, JOSM's own
 * Validation Results window filled up with complaints about the mirror. They
 * were JOSM's, not ours, and they were about an internal representation the user
 * never authored.
 *
 * <p>There is no supported way to hide a layer from JOSM's validator. Verified
 * in the jar: {@code ValidateAction} validates
 * {@code MainLayerManager.getActiveDataSet()}; {@code ValidationTask} filters
 * nothing per layer; and {@code Test.isPrimitiveUsable} skips only DELETED and
 * INCOMPLETE primitives - both of which also make a primitive unselectable
 * ({@code DataSet.getSelected()} filters by {@code isSelectable()}, which needs
 * {@code isDrawable()}), and an unselectable flow cannot reach the Tags panel at
 * all. Locking the DataSet fails the same way: {@code getEditDataSet()} returns
 * null for a locked layer, which is what the Tags panel reads.
 *
 * <p>So the mirror is not HIDDEN from JOSM's tests, it is shaped so they have
 * nothing to say about it. Measured against the real jar over all 43 enabled
 * core tests, with the six sample_demo flows:
 * <ul>
 *   <li>a {@code Relation} carrying the flow tags draws TWO errors - "Relation
 *       is empty" ({@code RelationChecker}, 1711) because a flow has no members
 *       to give it, and "relation without type" ({@code MapCSSTagChecker},
 *       3000) because a {@code type} tag would be a marker tag polluting the
 *       Tags panel. Adding {@code type} only trades it for "Relation type is
 *       unknown";</li>
 *   <li>a {@code Node} carrying the same tags draws NONE.</li>
 * </ul>
 * A node needs a coordinate ({@code DataSet.addPrimitive} throws
 * {@code DataIntegrityProblemException} for a complete node with none), so the
 * mirror nodes sit at the centre of the network layer's own nodes. That
 * coordinate is never seen, because this layer refuses to draw: {@link #paint}
 * is empty and {@link #visitBoundingBox} contributes nothing, so no flow marker
 * appears on the map and "Zoom to layer" cannot fly to one. The flows still
 * select, which is the only thing the mirror exists for.
 *
 * <p>The native Tags panel has no notion of "unauthored" or grey - an attribute
 * the flow does not author simply has no tag, exactly as an unauthored network
 * attribute has no tag - and the Schema panel remains the place that lists the
 * complete vocabulary including simulator defaults.
 */
public class DemandMirrorLayer extends OsmDataLayer {

    /** The layer name, also how the plugin finds an existing mirror.
     *
     *  <p>No product name: this is a panel-adjacent surface inside the editor,
     *  and the editor's own layers, panels and menus say what they are, not
     *  which product ships them. */
    static final String LAYER_NAME = "Demand (flows)";

    public DemandMirrorLayer() {
        super(new DataSet(), tr(LAYER_NAME), null);
        setUploadDiscouraged(true);
    }

    /**
     * Draw nothing at all.
     *
     * <p>The flow nodes carry a coordinate only because JOSM requires one; it
     * has no meaning, so it must never appear on the map. Suppressing it here
     * rather than by hiding the layer keeps the layer visible in the Layers
     * list, where the user can see the mirror exists and close it.
     */
    @Override
    public void paint(Graphics2D g, MapView mv, Bounds box) {
        // Intentionally empty.
    }

    /**
     * Contribute no bounding box, so "Zoom to layer" cannot fly to a flow node.
     */
    @Override
    public void visitBoundingBox(BoundingXYVisitor visitor) {
        // Intentionally empty.
    }

    @Override
    public boolean isSavable() {
        return false;
    }

    @Override
    public boolean isUploadable() {
        return false;
    }

    @Override
    public boolean isDownloadable() {
        return false;
    }

    @Override
    public boolean requiresSaveToFile() {
        return false;
    }

    @Override
    public boolean requiresUploadToServer() {
        return false;
    }

    @Override
    public boolean isMergable(Layer other) {
        return false;
    }

    @Override
    public boolean autosave(File file) {
        return false;
    }

    /**
     * Refuse to be bound to a file.
     *
     * <p>The one guarantee worth enforcing rather than documenting: with no
     * associated file there is no path for any exporter, autosave or Save action
     * to write this DataSet anywhere, whatever else changes around it.
     */
    @Override
    public void setAssociatedFile(File file) {
        // Intentionally empty.
    }
}
