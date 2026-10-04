package org.loftsim.edit.menu.actions;

import org.loftsim.edit.menu.OverlayToggleAction;
import org.loftsim.edit.overlays.CnsCoverageLayer;
import org.loftsim.edit.overlays.OverlayManager;

public class CnsInfrastructureCoverageAction extends OverlayToggleAction {
    public CnsInfrastructureCoverageAction() {
        super("CNS Infrastructure Coverage",
                "Show coverage-radius circles for CNS infrastructure nodes.");
    }

    @Override
    public void toggleOverlay() {
        OverlayManager.toggleCnsInfrastructureCoverage();
    }

    @Override
    public boolean overlayShown() {
        return OverlayManager.overlayShown(CnsCoverageLayer.class);
    }
}
