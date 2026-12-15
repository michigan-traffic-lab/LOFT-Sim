package org.loftsim.edit.menu.actions;

import org.loftsim.edit.menu.OverlayToggleAction;
import org.loftsim.edit.overlays.DemandFlowLayer;
import org.loftsim.edit.overlays.OverlayManager;

public class DemandFlowAction extends OverlayToggleAction {
    public DemandFlowAction() {
        super("Demand Flow",
                "Show a corridor heatmap where each corridor's flow is the sum of route demand using it.");
    }

    @Override
    public void toggleOverlay() {
        OverlayManager.toggleDemandFlow();
    }

    @Override
    public boolean overlayShown() {
        return OverlayManager.overlayShown(DemandFlowLayer.class);
    }
}
