package org.loftsim.edit;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.awt.Component;
import java.awt.Container;
import java.awt.Desktop;
import java.awt.event.ActionListener;
import java.io.IOException;
import java.net.URI;
import java.net.URISyntaxException;

import javax.swing.Action;
import javax.swing.JButton;

import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.bridge.Log;

/**
 * The documentation site, its page anchors, and the one route-creation hint; plus the
 * title-bar help-button redirect that points a dockable at its page.
 */
public final class HelpLinks {
    private HelpLinks() {
    }

    /**
     * The preset path that creates a route, named ONCE for every string that
     * needs it.
     *
     * <p>It used to be restated per dialog, and the restatements drifted. The
     * Demand dialog told the user to use
     * {@code Network Editing -> Create Route from Selected Corridors} - a menu
     * that never existed under that name, naming an action deleted in 92d34c1
     * when the presets took over route creation - and it shipped in the jar, on
     * the FIRST dialog anyone editing demand hits. So there is one constant, and
     * the {@code PresetValueProbe} harness reads the preset file
     * {@code dev-tools/generate_schema.py} actually writes with JOSM's own preset
     * reader and asserts that the item's full menu path is
     * {@link #ROUTE_PRESET_PATH}: renaming or moving the group, the sub-group or
     * the item now fails a check instead of stranding a reader.
     */
    public static final String ROUTE_PRESET_GROUP = "LOFT-Edit Objects";

    /**
     * The group inside {@link #ROUTE_PRESET_GROUP} that holds the route item. The
     * path used to leave it out, and so stopped one menu level short of the item.
     */
    static final String ROUTE_PRESET_SUBGROUP = "Route";

    /** The preset item inside {@link #ROUTE_PRESET_SUBGROUP} that builds a route. */
    static final String ROUTE_PRESET_ITEM = "Route";

    /** The full path, as a user reads it off JOSM's menu bar. */
    static final String ROUTE_PRESET_PATH = "Presets > " + ROUTE_PRESET_GROUP
            + " > " + ROUTE_PRESET_SUBGROUP + " > " + ROUTE_PRESET_ITEM;

    /**
     * How to create a route, in one sentence, for every place that says it.
     *
     * <p>The selection ORDER is load-bearing - the relation's member order is the
     * corridor sequence a flight flies - so it is part of the sentence rather than
     * left to the preset dialog. The right-click command comes first because it
     * is the shorter workflow (the manual's Create Routes page says so); its two
     * labels are {@code RoutePopup}'s, for one corridor and for several.
     */
    public static final String ROUTE_AUTHORING_HINT =
            "Select the corridor ways in travel order, right-click them and choose "
            + "Create Route (one corridor) or Create Route from Selection (several), "
            + "or use " + ROUTE_PRESET_PATH + ".";

    /**
     * The published documentation site. It is LOFT-Sim's site, built from the
     * simulator repository's {@code doc/} folder; the editor manual lives under
     * {@code airspace-editor/}.
     */
    public static final String DOC_SITE_URL = "https://michigan-traffic-lab.github.io/LOFT-Sim/";

    /**
     * The page that explains the Object Schema panel, at its heading. The
     * former section {@code airspace-editor/network-editing/objects/#the-object-schema-panel},
     * which older jars open, now points here.
     */
    public static final String SCHEMA_PANEL_DOC_URL =
            DOC_SITE_URL + "airspace-editor/user-guide/schema-panel/#object-schema-panel";

    /** The page that explains the Demand Panel, at its own section. */
    public static final String DEMAND_PANEL_DOC_URL =
            DOC_SITE_URL + "airspace-editor/user-guide/edit-demand/#demand-panel";

    /** The page that explains the Locate Object panel; the whole page is about it. */
    public static final String LOCATE_PANEL_DOC_URL =
            DOC_SITE_URL + "airspace-editor/user-guide/locate/";

    /**
     * Point a dockable's title-bar help button at OUR documentation page.
     *
     * <p>Every JOSM dockable's title bar carries an "Open help for this panel"
     * button, and on ours it produced an error dialog: <em>"Help content for the
     * help topic Dialog/LoftEditPlugin$SchemaPanel is not available yet."</em>
     * Two faults in one message. The topic is
     * {@code ToggleDialog.helpTopic()}, which returns
     * {@code getClass().getName().substring(lastIndexOf('.') + 1)} - our simple
     * class name, inner-class dollar and all. And the content does not exist,
     * because {@code HelpBrowser.setUrlForHelpTopic} resolves every topic against
     * JOSM's OWN WIKI ({@code HelpUtil.getWikiBaseHelpUrl}, i.e.
     * {@code josm.openstreetmap.de/wiki/Help/...}), which we cannot and should not
     * write to.
     *
     * <h2>The three mechanisms, and which one this uses</h2>
     * <ul>
     *   <li>Overriding {@code helpTopic()} - available, and done (see the panels),
     *       but it only renames the topic. Every topic still resolves against
     *       JOSM's wiki, so it cannot point at our site.</li>
     *   <li>Supplying an absolute URL as the topic - NOT available.
     *       {@code setUrlForHelpTopic} hands the string to
     *       {@code loadRelativeHelpTopic} / {@code getHelpTopicUrl}, which prefix
     *       the wiki base unconditionally.</li>
     *   <li>Replacing the BUTTON'S action - available, and what this does.</li>
     * </ul>
     *
     * <p>The title bar is added to the dialog with
     * {@code add(titleBar, BorderLayout.NORTH)} in {@code ToggleDialog}'s own
     * constructor, so it is an ordinary child of the dialog by the time a
     * subclass constructor body runs - no need for the protected field, and no
     * reflection. The button inside it is identified by its own TOOLTIP, which
     * {@code TitleBar.addButton} sets to {@code tr("Open help for this panel")}.
     * Asking {@code tr} to translate the same message id is what makes that match
     * exact in any locale rather than English-only. If JOSM ever changes the
     * message, no button is found, this does nothing, and the original behaviour
     * is left alone - which is the right failure: a wrong button is worse than
     * JOSM's own.
     *
     * <p>The single listener {@code addButton} attached is REMOVED rather than
     * left in place beside ours. Leaving it would open the error dialog and our
     * page on one click.
     *
     * @param dialog the dockable, whose title bar is one of its children
     * @param url    the documentation page for that dockable
     * @return the button now opening {@code url}, or null if none was found
     */
    public static JButton redirectHelpButton(Container dialog, String url) {
        JButton help = titleBarHelpButton(dialog);
        if (help == null) {
            Logging.warn("LOFT-Edit: no title-bar help button found, so this panel's help "
                    + "button still points at JOSM's wiki. Documentation: " + url);
            return null;
        }
        for (ActionListener listener : help.getActionListeners()) {
            help.removeActionListener(listener);
        }
        help.addActionListener(e -> openDocumentationPage(url));
        // The tooltip has to stop saying "help", because this no longer opens
        // JOSM's help browser - it opens a page on the documentation website, and
        // a user who is offline deserves to know that before clicking.
        help.setToolTipText(tr("Open this panel''s page on the documentation website"));
        return help;
    }

    /**
     * JOSM's title-bar help button inside a dockable, found by its own tooltip.
     *
     * <p>By tooltip and not by position: the title bar holds up to five buttons
     * and the preferences one is conditional on {@code preferenceClass}, so an
     * index would be a guess that a JOSM release could quietly invalidate.
     */
    public static JButton titleBarHelpButton(Container root) {
        return buttonWithTooltip(root, tr("Open help for this panel"));
    }

    private static JButton buttonWithTooltip(Container root, String tooltip) {
        if (root == null) {
            return null;
        }
        for (Component child : root.getComponents()) {
            if (child instanceof JButton button && tooltip.equals(button.getToolTipText())) {
                return button;
            }
            if (child instanceof Container container) {
                JButton found = buttonWithTooltip(container, tooltip);
                if (found != null) {
                    return found;
                }
            }
        }
        return null;
    }

    /**
     * Open one documentation page in the user's browser, and say so if it cannot.
     *
     * <p>ON THE LAUNCHER'S OFFLINE FLAGS, which is the question worth answering
     * here: the launcher ({@code loft_edit.launcher.josm}) runs JOSM with
     * {@code --offline=OSM_API,JOSM_WEBSITE,CACHE_UPDATES}, and none of that
     * touches this. Those flags gate JOSM's OWN network layer through
     * {@code NetworkManager.isOffline(OnlineResource)}, and their scope is JOSM's
     * API and website - our domain is not among the resources that enum can name.
     * More decisively, nothing here goes through JOSM's network layer at all:
     * {@code Desktop.browse} hands the URL to the operating system's default
     * browser, which fetches it in its own process with its own connectivity.
     *
     * <p>So the offline failure mode is the browser's own "cannot reach this page",
     * on a tab whose address bar holds the URL - which is informative, and is not
     * something this code can improve on. What it CAN do, and does, is make the
     * other failure - no browser to hand the URL to - not be a silent nothing: the
     * URL is logged either way, and a failure to launch a browser puts the URL in
     * a notification so it can be read and typed somewhere else.
     */
    static void openDocumentationPage(String url) {
        Log.append("Opening documentation: " + url);
        try {
            if (Desktop.isDesktopSupported()
                    && Desktop.getDesktop().isSupported(Desktop.Action.BROWSE)) {
                Desktop.getDesktop().browse(new URI(url));
                return;
            }
        } catch (IOException | URISyntaxException | SecurityException
                | UnsupportedOperationException ex) {
            Logging.warn("LOFT-Edit: could not open " + url + ": " + ex);
            Logging.debug(ex);
        }
        Log.notify("Could not open a browser. The documentation page is: " + url);
    }
}
