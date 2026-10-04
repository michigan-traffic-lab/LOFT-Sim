package org.loftsim.edit.menu.actions;

import java.awt.event.ActionEvent;
import java.io.File;
import java.util.List;

import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.config.SmoothingOptions;
import org.loftsim.edit.dialogs.SmoothingOptionsDialog;
import org.loftsim.edit.menu.AirspaceAction;
import org.loftsim.edit.overlays.OverlayManager;

/**
 * Write the smoothing parameters, and show what they do.
 *
 * <p>Owner's UI-simplification round: setting smoothing up OPENS the preview.
 * Configuring a curve and then hunting for a second menu entry to look at it
 * was two steps for one intent, and the preview is the only thing that tells
 * the author whether the numbers they just chose are the numbers they wanted.
 * Afterwards the preview belongs to Visualization: it can be switched off
 * there and back on any time, which is why it is an overlay entry and not a
 * one-shot verb.
 */
public class ConfigureSmoothingAction extends AirspaceAction {
    public ConfigureSmoothingAction() {
        super("Configure Corridor Smoothing", "Write smoothing parameters to config/additional.xml.");
    }

    @Override
    public void actionPerformed(ActionEvent e) {
        File input = NetworkLayers.requireCurrentLayerFile();
        if (input == null) {
            return;
        }
        File scenario = NetworkLayers.requireScenarioRoot(input);
        if (scenario == null) {
            return;
        }
        File additional = new File(new File(scenario, "config"), "additional.xml");
        SmoothingOptions options = SmoothingOptionsDialog.showDialog(additional);
        if (options == null) {
            return;
        }
        // One argument builder for both the Configure and the Preview
        // path, so the two can never disagree about what was written.
        List<String> write = SmoothingOptions.writeAdditionalCommand(
                additional, input, options, options.enabled);
        if (!options.enabled) {
            // Nothing to preview, and a stale overlay would keep drawing a
            // curve the config no longer asks for.
            run(write);
            OverlayManager.closeSmoothingPreview();
            return;
        }
        PythonBridge.runWithSavedCurrentNetwork(
                input,
                List.of(write, SmoothingPreviewAction.exportCommand(input, additional, scenario)),
                () -> OverlayManager.openSmoothOverlay(
                        SmoothingPreviewAction.previewFile(scenario)));
    }
}
