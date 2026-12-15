package org.loftsim.edit.menu;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.awt.event.KeyEvent;
import java.util.ArrayList;
import java.util.List;

import javax.swing.JCheckBoxMenuItem;
import javax.swing.JMenu;
import javax.swing.JMenuBar;
import javax.swing.SwingUtilities;

import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.MainMenu;
import org.openstreetmap.josm.gui.layer.LayerManager;

import org.loftsim.edit.PluginState;
import org.loftsim.edit.menu.actions.AltitudeColoringAction;
import org.loftsim.edit.menu.actions.CnsInfrastructureCoverageAction;
import org.loftsim.edit.menu.actions.ConfigureSmoothingAction;
import org.loftsim.edit.menu.actions.DemandFlowAction;
import org.loftsim.edit.menu.actions.ExportPackageAction;
import org.loftsim.edit.menu.actions.OpenValidationReportAction;
import org.loftsim.edit.menu.actions.RunValidationAction;
import org.loftsim.edit.menu.actions.WorkflowChecklistAction;
import org.loftsim.edit.menu.actions.WriteSimulationConfigAction;

/**
 * The four LOFT-Edit menus and the overlay checkmark bookkeeping.
 */
public final class Menus {
    private Menus() {
    }

    /** The Visualization menu's overlay entries, so their checkmarks can be
     *  re-read whenever a layer comes or goes. */
    private static final List<OverlayToggleAction> overlayToggles = new ArrayList<>();

    private static LayerManager.LayerChangeListener overlayToggleSynchronizer;

    /** ONE report action, shared by both of its doors - the Validation menu
     *  entry and the Validation Results button. It carries no state, so a
     *  second instance would only mean two things to keep in step: the label the
     *  menu shows and the tooltip the button shows would be free to drift. */
    private static OpenValidationReportAction validationReportEntry;

    /**
     * The one {@link OpenValidationReportAction}, created on first use.
     *
     * <p>Not a static initializer: {@link JosmAction}'s constructor reaches into
     * {@code MainApplication} (it registers a shortcut and redirects an input
     * map), so an action built at class-load time can be built before JOSM has a
     * content pane. Every caller here runs from the plugin constructor or later.
     */
    public static OpenValidationReportAction validationReportAction() {
        if (validationReportEntry == null) {
            validationReportEntry = new OpenValidationReportAction();
        }
        return validationReportEntry;
    }

    /**
     * Four menus, and each one short enough to read.
     *
     * <p>The editor adds
     * {@code Workflow Checklist | Validation | Visualization | Configuration}
     * to the menu bar. Validation is LOFT-only here, and the Validation Results
     * dockable's native Validate button is rewired to the same LOFT-only action:
     * JOSM's global ValidateAction runs JOSM's full test suite over the active
     * layer, which is exactly the wrong thing for the Demand mirror, whose
     * internal flow objects are nodes only so the native Tags panel can show
     * flow attributes. So every visible editor validation door runs only
     * {@link LoftValidationTest} and writes only LOFT hard checks into JOSM's
     * Validation Results tree.
     *
     * <p>Owner's UI-simplification round, after using the editor. Both menus are
     * cut to what they are for:
     *
     * <ul>
     *   <li>Visualization holds OVERLAYS: altitude coloring, demand flow, CNS
     *       infrastructure coverage, and the smoothing preview that moved here
     *       out of Configuration - each is a picture of the network, not a setting.
     *       Nominal speed coloring and the corridor-load heatmap are deleted.
     *       Every entry is a {@link JCheckBoxMenuItem} whose label names the
     *       overlay and whose CHECKMARK carries the on/off state, which is JOSM's
     *       own convention; the old {@code "... (toggle)"} labels said in words
     *       what the widget already says.</li>
     *   <li>Configuration holds exactly three verbs: configure corridor
     *       smoothing, write the simulation config, export the package. Those are
     *       the scenario-file writers, and nothing else belongs beside them.</li>
     * </ul>
     *
     * <p>What left Configuration, and where it went instead of nowhere:
     * {@code Validate Airspace Network} is the Validation menu's first entry;
     * {@code Open Validation Report} is the Validation menu's second entry AND a button on the
     * Validation Results dockable, see {@link #populateValidationMenu(JMenu)}
     * and
     * {@link ValidatorDialogIntegration#installValidationReportButton(ValidatorDialog)};
     * {@code Auto-Split Corridors} becomes a left-sidebar button, see
     * {@link SidebarButtons#installAutoSplitSidebarButton(MapFrame)}; {@code Create CNS Site}
     * and {@code Create Route from Selected Corridors} are deleted because the
     * presets do both (an Infrastructure site item per site type, and a Route
     * relation item with a roles block, so JOSM's own New Relation dialog builds
     * the route from the selected corridors); and the two output verbs are
     * deleted outright, output analysis being out of scope for 1.0.
     */
    public static void installMenu() {
        JMenu workflow = MainApplication.getMenu().addMenu(
                "loft-edit-workflow",
                tr("Workflow Checklist"),
                KeyEvent.VK_W,
                MainApplication.getMenu().getDefaultMenuPos(),
                "Airspace network workflow checklist");
        populateWorkflowMenu(workflow);

        JMenu validation = MainApplication.getMenu().addMenu(
                "loft-edit-validation",
                tr("Validation"),
                KeyEvent.VK_V,
                MainApplication.getMenu().getDefaultMenuPos(),
                "Airspace network validation");
        populateValidationMenu(validation);

        JMenu visualizations = MainApplication.getMenu().addMenu(
                "loft-edit-visualizations",
                tr("Visualization"),
                KeyEvent.VK_Z,
                MainApplication.getMenu().getDefaultMenuPos(),
                "Airspace network visualization");
        addOverlayToggle(visualizations, new AltitudeColoringAction());
        addOverlayToggle(visualizations, new DemandFlowAction());
        addOverlayToggle(visualizations, new CnsInfrastructureCoverageAction());
        addOverlayToggle(visualizations, PluginState.smoothingPreviewAction);
        // The old "CNS Support" submenu coloured corridors by the
        // comm_level / nav_level / surv_level tags. The simulator never read
        // them: CNS support is derived from the infrastructure layer at run
        // time, so the tags are gone and so is the submenu.

        JMenu configuration = MainApplication.getMenu().addMenu(
                "loft-edit-configuration",
                tr("Configuration"),
                KeyEvent.VK_C,
                MainApplication.getMenu().getDefaultMenuPos(),
                "Airspace network configuration");
        MainMenu.add(configuration, new ConfigureSmoothingAction());
        MainMenu.add(configuration, new WriteSimulationConfigAction());
        MainMenu.add(configuration, new ExportPackageAction());
        SwingUtilities.invokeLater(() -> movePluginMenusToFarRight(
                workflow, validation, visualizations, configuration));
    }

    /**
     * The Workflow Checklist menu entry.
     *
     * <p>Separated from {@link #installMenu()} so it can be measured: building a
     * real {@code MainMenu} needs a booted JOSM, but a {@link JMenu} does not, so
     * the harness hands this one an empty menu and reads back what it added.
     */
    static void populateWorkflowMenu(JMenu workflow) {
        MainMenu.add(workflow, new WorkflowChecklistAction());
    }

    /**
     * The LOFT-only validation menu.
     *
     * <p>It deliberately does not call JOSM's global ValidateAction. That action
     * runs every enabled JOSM core test on the active data set; when the active
     * data set is the Demand mirror, TagChecker reports flow attributes such as
     * {@code route=} as if they were authored on ordinary OSM nodes.
     */
    public static void populateValidationMenu(JMenu validation) {
        MainMenu.add(validation, new RunValidationAction());
        MainMenu.add(validation, validationReportAction());
    }

    /**
     * Add one overlay entry to the Visualization menu as a checkbox item.
     *
     * <p>Built here rather than through {@code MainMenu.addWithCheckbox}, which
     * reads {@code action.getShortcut().getKeyStroke()} unconditionally and
     * these actions carry no shortcut. Three lines of Swing is the same
     * mechanism JOSM uses and costs nothing: the item is what the action reads
     * and writes its checkmark through.
     */
    private static void addOverlayToggle(JMenu menu, OverlayToggleAction action) {
        JCheckBoxMenuItem item = new JCheckBoxMenuItem(action);
        action.attach(item);
        menu.add(item);
        overlayToggles.add(action);
    }

    /**
     * Keep every overlay checkmark honest, however the overlay went away.
     *
     * <p>An overlay is a {@code Layer}, so the Layers panel can remove it and
     * closing the project takes it with the rest. A checkmark that only updated
     * when its own menu entry was clicked would then be lying, and the whole
     * point of moving the state onto the checkmark is that it is where the user
     * reads the state.
     */
    public static void installOverlayToggleSynchronizer() {
        if (overlayToggleSynchronizer != null) {
            return;
        }
        overlayToggleSynchronizer = new LayerManager.LayerChangeListener() {
            @Override
            public void layerAdded(LayerManager.LayerAddEvent event) {
                syncOverlayToggles();
            }

            @Override
            public void layerRemoving(LayerManager.LayerRemoveEvent event) {
                // The layer is still in the manager while this fires, so the
                // answer is read after the removal has actually happened.
                SwingUtilities.invokeLater(Menus::syncOverlayToggles);
            }

            @Override
            public void layerOrderChanged(LayerManager.LayerOrderChangeEvent event) {
                // An overlay is shown or hidden, never re-ordered into existence.
            }
        };
        MainApplication.getLayerManager().addAndFireLayerChangeListener(
                overlayToggleSynchronizer);
    }

    private static void syncOverlayToggles() {
        for (OverlayToggleAction action : overlayToggles) {
            action.syncCheckmark();
        }
    }

    private static void movePluginMenusToFarRight(JMenu... menus) {
        if (menus == null || MainApplication.getMainFrame() == null) {
            return;
        }
        JMenuBar menuBar = MainApplication.getMainFrame().getJMenuBar();
        if (menuBar == null) {
            return;
        }
        for (JMenu menu : menus) {
            if (menu == null) {
                continue;
            }
            for (int i = 0; i < menuBar.getMenuCount(); i++) {
                if (menuBar.getMenu(i) == menu) {
                    menuBar.remove(i);
                    break;
                }
            }
            menuBar.add(menu);
        }
        menuBar.revalidate();
        menuBar.repaint();
    }
}
