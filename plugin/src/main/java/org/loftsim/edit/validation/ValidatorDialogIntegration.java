package org.loftsim.edit.validation;

import java.awt.Component;
import java.util.List;
import java.util.Locale;

import javax.swing.Action;
import javax.swing.Icon;
import javax.swing.JButton;
import javax.swing.JPanel;
import javax.swing.SwingUtilities;

import org.openstreetmap.josm.data.validation.Severity;
import org.openstreetmap.josm.data.validation.TestError;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.MapFrame;
import org.openstreetmap.josm.gui.SideButton;
import org.openstreetmap.josm.gui.dialogs.ValidatorDialog;
import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.menu.Menus;
import org.loftsim.edit.menu.SidebarButtons;
import org.loftsim.edit.menu.actions.RunValidationAction;

/**
 * What the plugin adds to JOSM's Validation Results dockable: the Open Report button, the
 * rewired Validate button, and the results view for a LOFT-only run.
 */
public final class ValidatorDialogIntegration {
    private ValidatorDialogIntegration() {
    }

    /** The report button's glyph, staged into the jar by {@code plugin/build_plugin.py}. */
    public static final String VALIDATION_REPORT_ICON = "loft_validation_report";

    /**
     * Put an {@code Open Report} button in the Validation Results button row.
     *
     * <p>The HTML report is the ONLY place the soft diagnostic checks
     * ({@code LOFT-V-S*}) are reported, so a user who cannot find it cannot read
     * those checks at all. The owner opened the panel, read
     * {@code Select | Lookup | Validation | Fix | Ignore | Manage Ignore}, and
     * found no route to the report. This adds the seventh button in that row.
     *
     * <h2>Why the right-click menu is gone rather than kept beside it</h2>
     * The report used to be registered on the dockable's popup menu, by handing
     * the action to the {@code PopupMenuHandler} that
     * {@code ValidatorDialog.getPopupMenuHandler} returns. The registration is real -
     * the item IS in that {@code JPopupMenu} - but the popup almost never opens.
     * {@code ValidatorDialog$MouseEventHandler.launch}, read out of the jar,
     * returns without showing anything unless BOTH of these hold: the click
     * landed on a tree row ({@code getPathForLocation != null}), and that row's
     * last path component is a {@code DefaultMutableTreeNode} whose
     * {@code getUserObject()} is a {@code TestError}. So:
     *
     * <ul>
     *   <li>right-clicking a GROUP row - which is what our findings are grouped
     *       under, one node per check id, and what a collapsed tree shows - opens
     *       nothing;</li>
     *   <li>right-clicking empty space opens nothing;</li>
     *   <li>and when the network has no HARD findings the tree holds no
     *       {@code TestError} at all, so the popup CANNOT open - which is exactly
     *       the case where the soft-check report is the only thing left to read.
     *       The one door to the soft checks was shut precisely when it was
     *       needed.</li>
     * </ul>
     *
     * <p>A second defect was in our own guard: it was keyed on the action being
     * null, so it fired at most once per JVM. {@code MapFrame} - and with it a
     * brand-new {@code ValidatorDialog} - is rebuilt every time the last data
     * layer is closed and another opened, and the second dialog got nothing. The
     * guard below is keyed on THIS dialog's row instead, so every dialog gets a
     * button and no dialog gets two.
     *
     * <h2>Reaching the row without reflection</h2>
     * {@code ToggleDialog.createLayout} keeps {@code buttonsPanel} private, so
     * there is no getter - but the row is an ordinary child in the dialog's
     * public component tree, and this is the same move
     * {@link SidebarButtons#installAutoSplitSidebarButton(MapFrame)} already makes for JOSM's
     * side toolbar. Read off the jar, {@code createLayout} builds
     * {@code buttonsPanel = new JPanel(GridLayout(rows, 1))} and then, per button
     * collection, an inner {@code JPanel} that the {@code SideButton}s are added
     * to. The inner panel IS the row, and {@link SidebarButtons#sideButtonRow(Container)} finds
     * it by looking for the container that directly holds a {@code SideButton} -
     * identified by what it contains rather than by where it sits, so a layout
     * change in a future JOSM release does not silently point us at the wrong
     * panel.
     *
     * <p>Nothing rebuilds that panel afterwards. {@code setContentVisible} and
     * {@code refreshHidingButtons} only call {@code setVisible} on it, and
     * {@code dock}/{@code detach} move the whole dialog component between the
     * dialogs pane and a detached {@code JDialog} with the row inside it - so the
     * button survives closing, reopening, undocking and redocking. Only a new
     * {@code MapFrame} replaces the row, and that path re-runs this method.
     *
     * <p>If the row cannot be found this does nothing and says so in the log. The
     * button is the convenient door; the Validation menu entry is the
     * guaranteed one, and it does not depend on JOSM's component tree.
     */
    public static void installValidationReportButton(MapFrame frame) {
        installValidationReportButton(frame == null ? null : frame.validatorDialog);
    }

    /**
     * Add the report button to one Validation Results dockable, idempotently.
     *
     * @param dialog the dockable, or null
     * @return the button now sitting in its row, or null if there is no row
     */
    public static JButton installValidationReportButton(ValidatorDialog dialog) {
        JPanel row = SidebarButtons.sideButtonRow(dialog);
        if (row == null) {
            if (dialog != null) {
                Logging.warn("LOFT-Edit: no SideButton row found in the Validation Results "
                        + "dockable, so Open Report stays on the Validation menu only.");
            }
            return null;
        }
        installLoftValidationButtonInto(row);
        return installValidationReportButtonInto(row);
    }

    /**
     * Rewire JOSM's Validation Results "Validation"/"Valid..." button to run
     * LOFT validation only.
     *
     * <p>The button remains in JOSM's native dockable and keeps JOSM's own
     * validator glyph, but the action is no longer JOSM's global
     * {@code ValidateAction}. That global action runs the full OSM validator
     * suite over the active data set, so with the Demand mirror or the
     * infrastructure layer active it can either report irrelevant OSM findings
     * or miss the airspace scenario the user is trying to check. The LOFT action
     * resolves the network layer itself and runs exactly {@link LoftValidationTest}.
     */
    public static JButton installLoftValidationButtonInto(JPanel row) {
        if (row == null) {
            return null;
        }
        for (Component existing : row.getComponents()) {
            if (existing instanceof JButton button
                    && button.getAction() instanceof RunValidationAction) {
                return button;
            }
        }
        for (Component existing : row.getComponents()) {
            if (existing instanceof JButton button && isValidationSideButton(button)) {
                Icon icon = button.getIcon();
                Action action = new RunValidationAction();
                if (icon != null) {
                    action.putValue(Action.SMALL_ICON, icon);
                }
                button.setAction(action);
                button.setText("Validate");
                button.setToolTipText("Run LOFT-Sim hard validation checks only.");
                row.revalidate();
                row.repaint();
                return button;
            }
        }
        Logging.warn("LOFT-Edit: no Validation button found in the Validation Results "
                + "dockable, so use the Validation menu entry.");
        return null;
    }

    private static boolean isValidationSideButton(JButton button) {
        String text = String.valueOf(button.getText() == null ? "" : button.getText()).trim();
        Action action = button.getAction();
        Object actionName = action == null ? "" : action.getValue(Action.NAME);
        String name = String.valueOf(actionName == null ? "" : actionName).trim();
        String normalizedText = text.replace('\u2026', '.').toLowerCase(Locale.ROOT);
        String normalizedName = name.replace('\u2026', '.').toLowerCase(Locale.ROOT);
        return "validation".equals(normalizedText)
                || "validate".equals(normalizedText)
                || normalizedText.startsWith("valid.")
                || "validation".equals(normalizedName)
                || "validate".equals(normalizedName)
                || normalizedName.startsWith("valid.");
    }

    /**
     * Add the report button to one button row, idempotently.
     *
     * <p>Separated from the dockable so it can be measured: no
     * {@code ToggleDialog} of any kind can be constructed outside a booted JOSM
     * window ({@code ToggleDialog}'s constructor calls
     * {@code MainApplication.redirectToMainContentPane}, which dereferences a
     * static assigned only in {@code MainApplication.mainJOSM}), but a
     * {@link JPanel} of real {@code SideButton}s can.
     *
     * @param row the row, from {@link SidebarButtons#sideButtonRow(Container)}
     * @return the button now in that row, whether this call put it there or a
     *         previous one did
     */
    public static JButton installValidationReportButtonInto(JPanel row) {
        for (Component existing : row.getComponents()) {
            if (existing instanceof JButton button
                    && button.getAction() == Menus.validationReportAction()) {
                return button;
            }
        }
        SideButton button = SidebarButtons.validationReportSideButton();
        if (button == null) {
            Logging.warn("LOFT-Edit: the " + VALIDATION_REPORT_ICON + " glyph did not resolve, "
                    + "so Open Report stays on the Validation menu only.");
            return null;
        }
        // "Open Report", not the action's full name: the row's widest existing
        // label is "Manage Ignore", and the full name rides in the tooltip the
        // action already carries.
        button.setText("Open Report");
        row.add(button);
        row.revalidate();
        row.repaint();
        return button;
    }

    public static void showLoftValidationResults(List<TestError> errors) {
        // Read when the run that produced these errors finishes, not inside the
        // deferred block below, by which time another run may have started.
        boolean validatorFailed = PythonBridge.lastValidationFailed();
        SwingUtilities.invokeLater(() -> {
            MapFrame frame = MainApplication.getMap();
            if (frame == null || frame.validatorDialog == null) {
                notifySummary(errors, validatorFailed);
                return;
            }
            installValidationReportButton(frame);
            frame.validatorDialog.showDialog();
            frame.validatorDialog.tree.setErrors(errors);
            frame.validatorDialog.tree.expandAll();
            frame.validatorDialog.tree.repaint();
            notifySummary(errors, validatorFailed);
        });
    }

    /**
     * The "finished: N error(s)" notification, withheld when the validator could
     * not run: PythonBridge has already said so, and "0 error(s)" would read as
     * an all-clear.
     */
    private static void notifySummary(List<TestError> errors, boolean validatorFailed) {
        if (!validatorFailed) {
            Log.notify(validationSummary(errors));
        }
    }

    private static String validationSummary(List<TestError> errors) {
        int errorCount = 0;
        int warningCount = 0;
        int infoCount = 0;
        for (TestError error : errors) {
            Severity severity = error.getSeverity();
            if (severity == Severity.ERROR) {
                errorCount++;
            } else if (severity == Severity.WARNING) {
                warningCount++;
            } else {
                infoCount++;
            }
        }
        return String.format("LOFT validation finished: %d error(s), %d warning(s), %d info.",
                errorCount, warningCount, infoCount);
    }
}
