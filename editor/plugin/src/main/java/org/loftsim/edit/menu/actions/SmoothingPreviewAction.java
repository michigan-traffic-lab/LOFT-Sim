package org.loftsim.edit.menu.actions;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.config.SmoothingOptions;
import org.loftsim.edit.menu.OverlayToggleAction;
import org.loftsim.edit.overlays.OverlayManager;
import org.loftsim.edit.overlays.SmoothOverlayLayer;

/** The smoothing preview, as a Visualization overlay entry. */
public class SmoothingPreviewAction extends OverlayToggleAction {
    public SmoothingPreviewAction() {
        super("Smoothing Preview",
                "Show the non-editable smoothed-corridor overlay drawn from "
                        + "editor-local corridor geometry.");
    }

    public static File previewFile(File scenario) {
        File previewDir = new File(new File(scenario, "export"), "smoothing");
        return new File(previewDir, "smoothing_preview.osm");
    }

    public static List<String> exportCommand(File network, File additional, File scenario) {
        return List.of("export-smoothing-preview",
                "--network", network.getAbsolutePath(),
                "--additional", additional.getAbsolutePath(),
                "--output", previewFile(scenario).getAbsolutePath());
    }

    @Override
    public boolean overlayShown() {
        return OverlayManager.overlayShown(SmoothOverlayLayer.class);
    }

    @Override
    public void toggleOverlay() {
        if (overlayShown()) {
            OverlayManager.closeSmoothingPreview();
            return;
        }
        File input = NetworkLayers.requireCurrentLayerFile();
        if (input == null) {
            return;
        }
        File scenario = NetworkLayers.requireScenarioRoot(input);
        if (scenario == null) {
            return;
        }
        File additional = new File(new File(scenario, "config"), "additional.xml");
        SmoothingOptions current = SmoothingOptions.readExisting(additional);
        List<List<String>> commands = new ArrayList<>();
        if (!current.enabled) {
            Log.append(
                    "Smoothing is disabled in additional.xml; enabling it before opening the smoothing preview.");
            commands.add(SmoothingOptions.writeAdditionalCommand(additional, input, current, true));
        }
        commands.add(exportCommand(input, additional, scenario));
        PythonBridge.runWithSavedCurrentNetwork(
                input,
                commands,
                () -> OverlayManager.openSmoothOverlay(previewFile(scenario)));
    }
}
