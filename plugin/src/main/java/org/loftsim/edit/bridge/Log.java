package org.loftsim.edit.bridge;

import javax.swing.SwingUtilities;

import org.openstreetmap.josm.gui.Notification;
import org.openstreetmap.josm.tools.Logging;

/**
 * Command echo, validator noise and user notifications.
 */
public final class Log {
    private Log() {
    }

    /** Command echo and progress output.
     *
     * <p>The Editor panel has no console. Its one job is selecting a flow,
     * and the validation output area was deliberately deleted in favour of
     * JOSM's own Validation Results window; re-adding a text area here just
     * to hold {@code $ python ...} lines would undo that. So this goes
     * where {@link #appendValidation} already goes - the JOSM log, reachable
     * from Help &gt; Show Status Report - and anything the user has to act
     * on gets a {@link #notify} as well. */
    public static void append(String text) {
        Logging.info("LOFT-Edit: {0}", text);
    }

    /** Non-LOFTMSG validator output. The findings go to JOSM's own
     *  Validation Results window and the detail to the HTML report, so what
     *  is left here is diagnostic noise: it belongs in the JOSM log. */
    public static void appendValidation(String text) {
        Logging.info("LOFT validation: {0}", text);
    }

    public static void notify(String text) {
        SwingUtilities.invokeLater(() -> new Notification(text).setDuration(Notification.TIME_LONG).show());
    }
}
