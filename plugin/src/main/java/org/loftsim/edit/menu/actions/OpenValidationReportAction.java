package org.loftsim.edit.menu.actions;

import java.awt.event.ActionEvent;
import java.io.File;

import org.loftsim.edit.bridge.DesktopOpener;
import org.loftsim.edit.bridge.LayerSnapshots;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.menu.AirspaceAction;

/**
 * Open the standalone HTML validation report.
 *
 * <p>ONE instance, reached from two doors - see
 * {@link Menus#validationReportAction()}. The name is what the
 * Validation menu shows and stays the full
 * {@code Open Validation Report}; the button in the Validation Results row
 * shortens its own label and leans on this tooltip, which is where the point
 * of the report belongs: the report is the complete one, and the soft
 * diagnostics are in it and NOWHERE else.
 */
public class OpenValidationReportAction extends AirspaceAction {
    public OpenValidationReportAction() {
        super("Open Validation Report",
                "Open the standalone HTML validation report. It carries every finding, "
                + "including the soft diagnostics (LOFT-V-S*) that the Validation Results "
                + "window does not show.");
    }

    @Override
    public void actionPerformed(ActionEvent e) {
        File input = NetworkLayers.currentLayerFile();
        File fallback = input == null ? null : LayerSnapshots.validationReportPath(input);
        if (fallback == null || !fallback.isFile()) {
            fallback = LayerSnapshots.latestValidationReportFromOpenLayers();
        }
        DesktopOpener.openLastValidationReport(fallback);
    }
}
