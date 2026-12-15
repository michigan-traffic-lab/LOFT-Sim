package org.loftsim.edit.menu.actions;

import java.awt.event.ActionEvent;
import java.util.List;
import java.util.function.Consumer;

import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.validation.TestError;
import org.openstreetmap.josm.data.validation.ValidationTask;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.gui.progress.NullProgressMonitor;

import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.menu.AirspaceAction;
import org.loftsim.edit.validation.LoftValidationTest;
import org.loftsim.edit.validation.ValidatorDialogIntegration;

/**
 * Run the editor's validation without invoking JOSM's own core checks.
 */
public class RunValidationAction extends AirspaceAction {
    public RunValidationAction() {
        super("Validate",
                "Run LOFT-Sim hard validation checks and show them in Validation Results.");
    }

    @Override
    public void actionPerformed(ActionEvent e) {
        OsmDataLayer layer = NetworkLayers.networkDataLayer();
        if (layer == null || layer.getDataSet() == null) {
            Log.notify("Open an airspace network layer before running validation.");
            return;
        }
        MainApplication.getLayerManager().setActiveLayer(layer);
        MainApplication.worker.submit(validationTask(
                layer.getDataSet(), ValidatorDialogIntegration::showLoftValidationResults));
    }

    /**
     * The whole-network run both Validate entry points submit.
     *
     * <p>The former-selection argument is null, as in JOSM's own whole-layer
     * {@code ValidateAction}. Any non-null value, even an empty selection, makes
     * {@code ValidationTask} treat the run as a partial validation and, under
     * JOSM's default {@code validator.partial.removeIrrelevant=true}, drop every
     * error with no primitive in the validated set. That dropped every finding
     * that names no resolvable object: the whole-network rows (LOFT-V-H27, H12,
     * H44, the soft-report pointer) and rows about an object known only by a
     * placeholder id such as {@code node_id:<missing-node-id-3>}.
     */
    public static ValidationTask validationTask(DataSet dataSet, Consumer<List<TestError>> onFinish) {
        return new ValidationTask(
                onFinish,
                NullProgressMonitor.INSTANCE,
                List.of(new LoftValidationTest()),
                dataSet.allNonDeletedPrimitives(),
                null,
                false);
    }
}
