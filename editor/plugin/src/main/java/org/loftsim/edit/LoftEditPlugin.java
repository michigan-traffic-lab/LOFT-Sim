package org.loftsim.edit;

import java.awt.Frame;
import java.awt.Image;
import java.awt.Taskbar;
import java.awt.Window;
import java.awt.event.MouseAdapter;
import java.awt.event.MouseEvent;
import java.awt.image.BufferedImage;
import java.io.File;
import java.io.IOException;
import java.util.List;

import javax.imageio.ImageIO;
import javax.swing.SwingUtilities;
import javax.swing.Timer;

import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.MapFrame;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.plugins.Plugin;
import org.openstreetmap.josm.plugins.PluginInformation;
import org.openstreetmap.josm.spi.preferences.Config;
import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.demand.DemandMirrorLayer;
import org.loftsim.edit.demand.LocalUploadGuard;
import org.loftsim.edit.demand.ProjectLoader;
import org.loftsim.edit.menu.Menus;
import org.loftsim.edit.menu.RoutePopup;
import org.loftsim.edit.menu.SidebarButtons;
import org.loftsim.edit.menu.StartupImagery;
import org.loftsim.edit.panels.DemandPanel;
import org.loftsim.edit.panels.LocatePanel;
import org.loftsim.edit.panels.SchemaPanel;
import org.loftsim.edit.schema.TagSynchronizers;
import org.loftsim.edit.validation.ValidatorDialogIntegration;

/**
 * The JOSM plugin entry point: the constructor wires every installer in.
 */
public class LoftEditPlugin extends Plugin {
    private static final String WINDOW_TITLE = "LOFT-Edit";

    public LoftEditPlugin(PluginInformation info) {
        super(info);
        Logging.info("LOFT-Edit plugin loaded. repo={0}, python={1}, schema={2}",
                Config.getPref().get(PythonBridge.PREF_REPO, ""),
                Config.getPref().get(PythonBridge.PREF_PYTHON, ""),
                Config.getPref().get(PythonBridge.PREF_SCHEMA, ""));
        Menus.installMenu();
        installNetworkLayerTracker();
        TagSynchronizers.installCnsSiteTagSynchronizer();
        TagSynchronizers.installCorridorNodeTagSynchronizer();
        LocalUploadGuard.installLocalUploadGuard();
        ProjectLoader.installDemandProjectLoader();
        Menus.installOverlayToggleSynchronizer();
        StartupImagery.installStartupImageryLoader();
        installWindowTitleSynchronizer();
        SwingUtilities.invokeLater(LoftEditPlugin::installApplicationIcon);
        MainApplication.addMapFrameListener((oldFrame, newFrame) -> {
            if (oldFrame != null) {
                RoutePopup.uninstallRoutePopup(oldFrame);
            }
            if (newFrame != null) {
                syncWindowTitle();
                installApplicationIcon();
                installPanel(newFrame);
                installSchemaPanel(newFrame);
                SidebarButtons.installAutoSplitSidebarButton(newFrame);
                ValidatorDialogIntegration.installValidationReportButton(newFrame);
                RoutePopup.installRoutePopup(newFrame);
                StartupImagery.maybeAddStartupImagery();
            }
        });
        if (MainApplication.getMap() != null) {
            installPanel(MainApplication.getMap());
            installSchemaPanel(MainApplication.getMap());
            SidebarButtons.installAutoSplitSidebarButton(MainApplication.getMap());
            ValidatorDialogIntegration.installValidationReportButton(MainApplication.getMap());
            RoutePopup.installRoutePopup(MainApplication.getMap());
            StartupImagery.maybeAddStartupImagery();
        }
    }

    private static void installWindowTitleSynchronizer() {
        if (PluginState.windowTitleTimer != null) {
            return;
        }
        PluginState.windowTitleTimer = new Timer(750, event -> syncWindowTitle());
        PluginState.windowTitleTimer.setRepeats(true);
        PluginState.windowTitleTimer.start();
        syncWindowTitle();
    }

    private static void syncWindowTitle() {
        Window mainFrame = MainApplication.getMainFrame();
        if (!(mainFrame instanceof Frame frame)) {
            return;
        }
        String current = frame.getTitle();
        String next = current != null && current.startsWith("*") ? "* " + WINDOW_TITLE : WINDOW_TITLE;
        if (!next.equals(current)) {
            frame.setTitle(next);
        }
    }

    private static void installApplicationIcon() {
        File iconFile = PythonBridge.iconFile();
        if (!iconFile.isFile()) {
            return;
        }
        try {
            BufferedImage icon = ImageIO.read(iconFile);
            if (icon == null) {
                return;
            }
            Window mainFrame = MainApplication.getMainFrame();
            if (mainFrame != null) {
                mainFrame.setIconImages(List.<Image>of(icon));
            }
            try {
                if (Taskbar.isTaskbarSupported()) {
                    Taskbar.getTaskbar().setIconImage(icon);
                }
            } catch (UnsupportedOperationException | SecurityException ex) {
                Logging.debug(ex);
            }
        } catch (IOException ex) {
            Logging.warn("Could not load LOFT-Edit icon: " + ex.getMessage());
        }
    }

    /**
     * Dock the Demand panel, with a sidebar button the user can actually see.
     *
     * <p>Owner feedback, fourth batch, item 2: anything that appears as a panel
     * must be reachable from the left sidebar the way {@code Schema} is. It was
     * not, and the reason was one boolean. {@code MapFrame.addToggleDialog(dialog,
     * expert)} builds {@code new IconToggleButton(action, isExpert)}, and
     * {@code applyButtonHiddenPreferences} hides an expert button outright while
     * expert mode is off (verified in the jar: with no explicit
     * {@code sidetoolbar.hidden.*} preference, {@code isExpert &&
     * !ExpertToggleAction.isExpert()} calls {@code setVisible(false)}). So the
     * Demand panel was registered as expert-only and its sidebar button simply
     * was not there, while {@code Schema} - registered with {@code false} - had
     * one. It is not an expert panel; it is the demand flow selector.
     */
    private static void installPanel(MapFrame frame) {
        if (PluginState.panel == null) {
            PluginState.panel = new DemandPanel();
        }
        if (PluginState.panel.getButton() == null) {
            // NOT expert: see the method comment. This is what puts the button
            // in the left sidebar beside Schema's.
            frame.addToggleDialog(PluginState.panel, false);
            PluginState.panel.showDialog();
        }
        installLocatePanel(frame);
        installDemandMirrorMapClickEscape(frame);
        PluginState.panel.refreshContext();
    }

    /** Dock the ID locator as a normal JOSM side panel. */
    private static void installLocatePanel(MapFrame frame) {
        if (PluginState.locatePanel == null) {
            PluginState.locatePanel = new LocatePanel();
        }
        if (PluginState.locatePanel.getButton() == null) {
            frame.addToggleDialog(PluginState.locatePanel, false);
        }
    }

    /** Dock the selection-driven Schema inspector next to Tags/Memberships. */
    private static void installSchemaPanel(MapFrame frame) {
        if (PluginState.schemaPanel == null) {
            PluginState.schemaPanel = new SchemaPanel();
        }
        if (PluginState.schemaPanel.getButton() == null) {
            frame.addToggleDialog(PluginState.schemaPanel, false);
        }
        PluginState.schemaPanel.refreshFromSelection();
    }

    private static void installDemandMirrorMapClickEscape(MapFrame frame) {
        if (PluginState.demandMirrorMapClickInstalled || frame == null || frame.mapView == null) {
            return;
        }
        PluginState.demandMirrorMapClickInstalled = true;
        frame.mapView.addMouseListener(new MouseAdapter() {
            @Override
            public void mousePressed(MouseEvent event) {
                if (!SwingUtilities.isLeftMouseButton(event)) {
                    return;
                }
                Layer active = MainApplication.getLayerManager().getActiveLayer();
                if (!(active instanceof DemandMirrorLayer)) {
                    return;
                }
                OsmDataLayer network = NetworkLayers.networkDataLayer();
                if (network != null) {
                    MainApplication.getLayerManager().setActiveLayer(network);
                }
                if (PluginState.demandMirrorLayer != null) {
                    PluginState.demandMirrorLayer.getDataSet().clearSelection();
                }
                if (PluginState.panel != null) {
                    PluginState.panel.clearDemandSelectionFromMap();
                }
            }
        });
    }

    /**
     * Remember which data layer is the NETWORK layer.
     *
     * <p>Selecting a flow activates the demand mirror, and the mirror has no
     * file. Without this, every LOFT action that asks for "the current layer"
     * would go blind for exactly as long as a flow was selected.
     */
    private static void installNetworkLayerTracker() {
        MainApplication.getLayerManager().addAndFireActiveLayerChangeListener(event -> {
            Layer active = MainApplication.getLayerManager().getActiveLayer();
            if (active instanceof OsmDataLayer && !(active instanceof DemandMirrorLayer)) {
                PluginState.lastNetworkDataLayer = (OsmDataLayer) active;
                if (PluginState.panel != null) {
                    PluginState.panel.clearDemandSelectionFromMap();
                }
            }
        });
    }

    public static void showPanel() {
        SwingUtilities.invokeLater(() -> {
            if (MainApplication.getMap() != null) {
                installPanel(MainApplication.getMap());
                if (PluginState.panel != null) {
                    PluginState.panel.showDialog();
                }
                PluginState.refreshSidePanels();
            }
        });
    }
}
