package org.loftsim.edit.menu.actions;

import java.awt.event.ActionEvent;
import java.util.List;

import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.validation.Test;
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
        DataSet dataSet = layer.getDataSet();
        List<Test> tests = List.of(new LoftValidationTest());
        ValidationTask task = new ValidationTask(
                ValidatorDialogIntegration::showLoftValidationResults,
                NullProgressMonitor.INSTANCE,
                tests,
                dataSet.allNonDeletedPrimitives(),
                dataSet.getAllSelected(),
                false);
        MainApplication.worker.submit(task);
    }
}
