package org.loftsim.edit.menu.actions;

import org.loftsim.edit.menu.OverlayToggleAction;
import org.loftsim.edit.overlays.AltitudeColorLayer;
import org.loftsim.edit.overlays.OverlayManager;

public class AltitudeColoringAction extends OverlayToggleAction {
    public AltitudeColoringAction() {
        super("Altitude Coloring",
                "Show the altitude-gradient corridor overlay and its colorbar legend.");
    }

    @Override
    public void toggleOverlay() {
        OverlayManager.toggleAltitudeColoring();
    }

    @Override
    public boolean overlayShown() {
        return OverlayManager.overlayShown(AltitudeColorLayer.class);
    }
}
