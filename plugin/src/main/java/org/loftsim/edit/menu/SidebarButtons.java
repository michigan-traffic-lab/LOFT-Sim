package org.loftsim.edit.menu;

import java.awt.Component;
import java.awt.Container;

import javax.swing.Action;
import javax.swing.JButton;
import javax.swing.JPanel;
import javax.swing.JToggleButton;

import org.openstreetmap.josm.gui.MapFrame;
import org.openstreetmap.josm.gui.SideButton;
import org.openstreetmap.josm.tools.ImageProvider;
import org.openstreetmap.josm.tools.ImageResource;

import org.loftsim.edit.PluginState;
import org.loftsim.edit.menu.actions.AutoSplitCorridorsAction;
import org.loftsim.edit.menu.actions.OpenValidationReportAction;
import org.loftsim.edit.validation.ValidatorDialogIntegration;

/**
 * Buttons added to JOSM's own button rows: Auto-Split Corridors in the left sidebar, and the
 * {@code SideButton} for the validation report.
 */
public final class SidebarButtons {
    private SidebarButtons() {
    }

    /**
     * A {@code SideButton} for the report action, or null if its glyph is absent.
     *
     * <p>{@code SideButton} REQUIRES an icon: the one-argument constructor throws
     * {@code IllegalArgumentException("No icon provided")} when the action has no
     * attached {@code ImageResource}, which is why the report ships a glyph of its
     * own rather than borrowing one.
     *
     * <p>The convenient {@code SideButton(Action, imagename)} constructor is
     * deliberately NOT used. It routes through the non-optional
     * {@code ImageProvider.get}, which on a miss throws
     * {@code JosmRuntimeException("Fatal: failed to locate image ... JOSM will
     * stop working")} - measured, not guessed: that is exactly what the harness
     * hit before the icon was on its search path. A glyph that failed to stage
     * into the jar would then take JOSM down over a button. Resolving it
     * optionally and returning null instead costs the button and keeps the menu
     * entry, which is the right way round.
     *
     * <p>The resource is attached to the shared action rather than set on the
     * button, so the Validation menu entry picks up the same glyph at its
     * own size - one icon, both doors, like the action itself.
     */
    public static SideButton validationReportSideButton() {
        OpenValidationReportAction action = Menus.validationReportAction();
        if (ImageResource.getAttachedImageResource(action) == null) {
            ImageResource glyph = new ImageProvider("dialogs", ValidatorDialogIntegration.VALIDATION_REPORT_ICON)
                    .setOptional(true)
                    .getResource();
            if (glyph == null) {
                return null;
            }
            glyph.attachImageIcon(action, true);
        }
        return new SideButton(action);
    }

    /**
     * The container that directly holds {@code SideButton}s, depth-first.
     *
     * <p>This is a dockable's button row; see
     * {@link ValidatorDialogIntegration#installValidationReportButton(ValidatorDialog)}. Identified by what
     * it CONTAINS, not by its position in the tree: JOSM wraps the row in an
     * outer {@code buttonsPanel} and may wrap it again, and a container holding a
     * {@code SideButton} is the row by definition.
     */
    public static JPanel sideButtonRow(Container root) {
        if (root == null) {
            return null;
        }
        if (root instanceof JPanel panel) {
            for (Component child : root.getComponents()) {
                if (child instanceof SideButton) {
                    return panel;
                }
            }
        }
        for (Component child : root.getComponents()) {
            if (child instanceof Container container) {
                JPanel found = sideButtonRow(container);
                if (found != null) {
                    return found;
                }
            }
        }
        return null;
    }

    /**
     * Auto-Split Corridors as a left-sidebar button, beside Schema and Demand.
     *
     * <p>Owner's UI-simplification round: it is a one-click verb over the whole
     * network, not a setting, and Configuration is for the scenario-file writers.
     * One click still runs it, and its semantics are untouched - one
     * {@code SequenceCommand} per split way on JOSM's undo stack, so Ctrl+Z
     * reverses it, and no confirmation dialog, because that is what the undo
     * stack is for.
     *
     * <p>JOSM's side toolbar is not public API - {@code MapFrame} keeps
     * {@code toolBarToggle} private and {@code addToggleDialog} is the only way
     * in - but every dockable's button IS public ({@code ToggleDialog.getButton},
     * set by that same method), and its parent is that toolbar by construction.
     * So the button joins the container Schema's button already sits in. No
     * reflection, and nothing to keep in step with a JOSM release beyond the two
     * public methods.
     */
    public static void installAutoSplitSidebarButton(MapFrame frame) {
        if (frame == null || (PluginState.autoSplitButton != null && PluginState.autoSplitButton.getParent() != null)) {
            return;
        }
        // Schema, not Demand: installSchemaPanel runs first, so its button is the
        // one guaranteed to be in the toolbar by the time this is called.
        JToggleButton anchor = PluginState.schemaPanel == null ? null : PluginState.schemaPanel.getButton();
        if (anchor == null || anchor.getParent() == null) {
            return;
        }
        AutoSplitCorridorsAction action = new AutoSplitCorridorsAction();
        PluginState.autoSplitButton = new JButton(action);
        // Icon only, like every other button in this toolbar; the name rides in
        // the tooltip, which is where a sidebar button says what it is.
        PluginState.autoSplitButton.setText(null);
        PluginState.autoSplitButton.setHideActionText(true);
        PluginState.autoSplitButton.setToolTipText((String) action.getValue(Action.NAME));
        PluginState.autoSplitButton.setIcon(new ImageProvider("dialogs", "loft_auto_split")
                .setSize(ImageProvider.ImageSizes.SIDEBUTTON)
                .setOptional(true)
                .get());
        PluginState.autoSplitButton.setFocusable(false);
        anchor.getParent().add(PluginState.autoSplitButton);
        anchor.getParent().revalidate();
    }
}
