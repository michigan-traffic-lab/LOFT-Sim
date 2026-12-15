package org.loftsim.edit.menu;

import java.awt.event.ActionEvent;

import javax.swing.JCheckBoxMenuItem;
import javax.swing.SwingUtilities;

/**
 * One Visualization entry: an overlay that is either on or off.
 *
 * <p>Owner's UI-simplification round. These entries used to be labelled
 * {@code "Altitude Coloring (toggle)"} and the owner could not tell from that
 * what the word was doing there - the label was naming a WIDGET KIND, which
 * is the menu's job to show, not the label's job to say. So the label is now
 * the name of the overlay itself, matching the layer that appears in the
 * Layers panel when it is on, and the {@link JCheckBoxMenuItem}'s checkmark
 * carries the state. That is what JOSM does for every one of its own overlay
 * entries.
 *
 * <p>The checkmark is never assumed to have flipped. Each subclass answers
 * "is the overlay layer in the layer manager?", and that answer is re-read
 * after the click and again whenever any layer is added or removed - the work
 * is queued onto the EDT and can decline (no data layer open), and the Layers
 * panel can remove an overlay behind the menu's back.
 */
public abstract class OverlayToggleAction extends AirspaceAction {
    private JCheckBoxMenuItem item;

    public OverlayToggleAction(String name, String tooltip) {
        super(name, tooltip);
    }

    /** Add the overlay when it is off, remove it when it is on. */
    public abstract void toggleOverlay();

    /** Whether the overlay is currently drawn. The single source of truth. */
    public abstract boolean overlayShown();

    public void attach(JCheckBoxMenuItem menuItem) {
        item = menuItem;
        syncCheckmark();
    }

    public void syncCheckmark() {
        if (item != null && item.isSelected() != overlayShown()) {
            item.setSelected(overlayShown());
        }
    }

    @Override
    public void actionPerformed(ActionEvent e) {
        toggleOverlay();
        SwingUtilities.invokeLater(this::syncCheckmark);
    }
}
