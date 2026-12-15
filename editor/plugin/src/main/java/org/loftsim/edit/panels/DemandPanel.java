package org.loftsim.edit.panels;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.awt.BorderLayout;
import java.awt.GridLayout;
import java.awt.event.MouseAdapter;
import java.awt.event.MouseEvent;
import java.io.File;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;

import javax.swing.BorderFactory;
import javax.swing.DefaultListModel;
import javax.swing.JButton;
import javax.swing.JLabel;
import javax.swing.JList;
import javax.swing.JOptionPane;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.ListSelectionModel;
import javax.swing.SwingUtilities;

import org.openstreetmap.josm.data.osm.DataSelectionListener;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.event.SelectionEventManager;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.dialogs.ToggleDialog;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;

import org.loftsim.edit.HelpLinks;
import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.demand.DemandEntry;
import org.loftsim.edit.demand.DemandMirrorLayer;
import org.loftsim.edit.demand.DemandMirrorService;
import org.loftsim.edit.demand.DemandWriter;
import org.loftsim.edit.menu.actions.EditDemandAction;
import org.loftsim.edit.schema.SemanticIds;

/**
 * Standard ToggleDialog layout: the title bar is JOSM's, not ours.
 *
 * <p>User feedback, second batch, item 4: the Schema panel could only be
 * dismissed by re-clicking its toolbar icon, because it had no close (X)
 * button - and the demand panel's Validate button appeared to float over
 * its content. One root cause. {@code ToggleDialog}'s constructor does
 * {@code setLayout(new BorderLayout())} and
 * {@code add(titleBar, BorderLayout.NORTH)}, and {@code createLayout(...)}
 * is what adds the CONTENT and finishes wiring the title bar. Both LOFT
 * panels used to call {@code setLayout(...)} on themselves - which strips
 * the constraint the title bar was added with - and then add their own
 * component at NORTH, evicting it. No title bar means no close button, no
 * detach/dock buttons and no context menu.
 *
 * <p>So: build ONE content panel and hand it to
 * {@code createLayout(content, false, null)}. Never call
 * {@code setLayout} on a ToggleDialog, and never hand-roll a header row or
 * an "x" button; Layers and Tags/Memberships do not, and neither should a
 * LOFT dockable.
 */
public class DemandPanel extends ToggleDialog {
    private final DefaultListModel<DemandEntry> demandModel = new DefaultListModel<>();
    private final JList<DemandEntry> demandList = new JList<>(demandModel);
    /** One line saying WHY the list is empty; hidden when it is not. */
    private final JLabel emptyState = new JLabel();
    private boolean updatingDemandSelectionFromMap;

    public DemandPanel() {
        super(
                // "Demand Panel", not the product name and not "Airspace
                // Editor": this dockable hosts the demand flow list and
                // nothing else, and a panel inside the editor says what it
                // is rather than which product ships it. The stale title was
                // left over from when this panel also carried validation.
                tr("Demand Panel"),
                // The flow-arrows glyph: this panel's content is the
                // demand flow list. The "validator" checkmark belongs to
                // JOSM's own Validation Results dockable, which is where
                // the validation findings now live.
                "loft_demand",
                // ONE SHORT SENTENCE. This tooltip used to read as a usage
                // manual - "add, edit and delete them, and select one to
                // edit its attributes in Tags/Memberships" - which is
                // guidance, and guidance belongs on the documentation site
                // (doc/airspace-editor/user-guide/edit-demand.md), not in a hover label on a
                // 20 px button. What a tooltip owes the user is what the
                // panel IS.
                tr("The scenario's demand flows."),
                null,
                190,
                true);
        // No hand-rolled header and no hand-rolled "x": the ToggleDialog
        // title bar carries the panel name AND the close button, and it is
        // the LAST thing a JOSM dockable should reimplement. See the class
        // comment.

        demandList.setSelectionMode(ListSelectionModel.SINGLE_SELECTION);
        demandList.setCellRenderer(new DemandEntryRenderer());
        demandList.addListSelectionListener(e -> {
            if (e.getValueIsAdjusting()) {
                return;
            }
            if (!updatingDemandSelectionFromMap) {
                // This panel's ONLY job is to select a flow. What shows the
                // flow's attributes is JOSM's own Tags/Memberships panel,
                // reading the mirror object selected here.
                selectFlowInMirror(demandList.getSelectedValue());
            }
        });
        JScrollPane demandScroll = new JScrollPane(demandList);
        demandScroll.setBorder(BorderFactory.createTitledBorder(
                "Flows (click one to edit it in Tags/Memberships)"));
        demandList.addMouseListener(new MouseAdapter() {
            @Override
            public void mousePressed(MouseEvent e) {
                if (!SwingUtilities.isLeftMouseButton(e)) {
                    return;
                }
                int row = demandList.locationToIndex(e.getPoint());
                if (row >= 0 && demandList.getCellBounds(row, row).contains(e.getPoint())) {
                    boolean alreadySelected = row == demandList.getSelectedIndex();
                    demandList.setSelectedIndex(row);
                    if (alreadySelected) {
                        // Re-clicking an already selected flow re-selects
                        // its mirror object, which is how you get the Tags
                        // panel back after clicking something on the map.
                        selectFlowInMirror(demandList.getModel().getElementAt(row));
                    }
                }
            }
        });
        SelectionEventManager.getInstance().addSelectionListenerForEdt(this::syncDemandListWithMapSelection);
        // Add and Delete only. Design decision, after using the panel:
        // there is NO Edit button, and it was removed rather than never
        // built. It had no editing surface of its own -- clicking it
        // reopened the creation dialog scoped to the selected flow's kind,
        // which is not where a flow gets edited. Editing a flow means
        // editing its tags, and the Tags/Memberships panel does that
        // already with JOSM's own undo, validation and multi-select. A
        // button whose only effect is to reopen a different dialog is a
        // second door to the wrong room.
        //
        // Add opens the flow creation dialog (what "Edit Demand" used to
        // open); Delete removes the selected flow from demand_config.xml.
        JButton addFlow = new JButton("Add");
        addFlow.setToolTipText("Create demand flows (opens the flow creation dialog).");
        addFlow.addActionListener(e -> new EditDemandAction().actionPerformed(e));
        JButton deleteFlow = new JButton("Delete");
        deleteFlow.setToolTipText("Delete the selected flow from demand_config.xml.");
        deleteFlow.addActionListener(e -> deleteSelectedFlow());
        JPanel demandActions = new JPanel(new GridLayout(1, 0, 4, 0));
        demandActions.add(addFlow);
        demandActions.add(deleteFlow);
        // There is NO "Flow attributes" table here any more. Owner
        // ruling: a flow's parameters belong in the native
        // Tags/Memberships panel, the same place a route relation's
        // parameters appear, and this panel only selects the flow.
        //
        // There is no hint line either. It listed the plugin's menus and had
        // drifted into "text, memberships, menus, workflow, checklists,
        // LOFT, validation, visualization, configuration" - a menu bar
        // leaking into a label, which is the user's word for it and the
        // right one. A panel does not narrate the menu bar.
        emptyState.setBorder(BorderFactory.createEmptyBorder(6, 6, 6, 6));
        emptyState.setVisible(false);

        JPanel content = new JPanel(new BorderLayout(6, 6));
        content.add(demandActions, BorderLayout.NORTH);
        content.add(demandScroll, BorderLayout.CENTER);
        content.add(emptyState, BorderLayout.SOUTH);
        createLayout(content, false, null);
        // The title bar's help button, pointed at the page that carries this
        // panel's usage guidance - the same guidance that left the tooltip
        // above. See redirectHelpButton for why the button's action is
        // replaced rather than the help topic renamed.
        HelpLinks.redirectHelpButton(this, HelpLinks.DEMAND_PANEL_DOC_URL);
    }

    /**
     * A readable help topic, so nothing user-visible says
     * {@code LoftEditPlugin$DemandPanel}.
     *
     * <p>{@code ToggleDialog.helpTopic()} derives it from the class name, which
     * leaked the inner-class dollar into the error dialog the user saw. The
     * help BUTTON no longer uses this value - see
     * {@link HelpLinks#redirectHelpButton(Container, String)} - but JOSM's
     * context-sensitive help ({@code HelpUtil.getContextSpecificHelpTopic}) can
     * still surface it, and what it surfaces should read like a topic.
     *
     * <p>There is no wiki content behind it and there cannot be: every topic
     * resolves against JOSM's own wiki. The documentation website is the door,
     * and the button is on it.
     */
    @Override
    public String helpTopic() {
        return "AirspaceDemandPanel";
    }

    public void refreshContext() {
        refreshDemandList();
    }

    /**
     * Rewrite demand_config.xml with one flow's attributes replaced.
     *
     * <p>This is the mirror's write-back: the attribute map comes from the
     * mirror object's TAGS, as the native Tags/Memberships panel left them.
     * It goes through the same write-demand tool as every other demand
     * write - Python stays the only writer of demand_config.xml - and the
     * edited flow keeps its position among the flows of its kind.
     *
     * <p>Only the schema's flow vocabulary is written; a tag the writer has
     * no key for is dropped with a notification rather than silently, since
     * a typo in the Tags panel would otherwise look like it took.
     */
    public void writeFlowAttributes(DemandEntry entry, Map<String, String> attributes) {
        File input = NetworkLayers.requireCurrentLayerFile();
        if (input == null) {
            return;
        }
        File scenario = NetworkLayers.requireScenarioRoot(input);
        if (scenario == null) {
            return;
        }
        File demand = new File(new File(scenario, "config"), "demand_config.xml");
        List<String> vocabulary = DemandWriter.demandFlowVocabulary();
        Map<String, String> merged = new LinkedHashMap<>();
        List<String> rejected = new ArrayList<>();
        for (Map.Entry<String, String> field : attributes.entrySet()) {
            String value = field.getValue() == null ? "" : field.getValue().trim();
            if (value.isEmpty()) {
                continue;
            }
            if (vocabulary.contains(field.getKey())) {
                merged.put(field.getKey(), value);
            } else {
                rejected.add(field.getKey());
            }
        }
        if (!rejected.isEmpty()) {
            Log.notify("Not a flow attribute, so not written: "
                    + String.join(", ", rejected)
                    + ". The flow vocabulary comes from airspace_schema.json.");
        }
        String edited = DemandWriter.entryFromAttributes(merged);
        if (edited == null) {
            Log.notify("A flow needs a path (route, or origin + destination) and "
                    + "exactly one arrival parameter; keep one of: "
                    + String.join(", ", DemandWriter.demandArrivalSourceOptions()) + ".");
            DemandMirrorService.refreshDemandMirror();
            return;
        }
        boolean editedIsRoute = !merged.getOrDefault("route", "").isBlank();
        List<String> odEntries = DemandWriter.odDemandEntries(demand, entry.flowIndex);
        List<String> routeEntries = DemandWriter.routeDemandEntries(demand, entry.flowIndex);
        if (editedIsRoute) {
            routeEntries.add(insertionIndex(
                    DemandWriter.routeDemandEntries(demand, -1), routeEntries), edited);
        } else {
            odEntries.add(insertionIndex(
                    DemandWriter.odDemandEntries(demand, -1), odEntries), edited);
        }
        List<String> args = new ArrayList<>();
        args.add("write-demand");
        args.add("--output");
        args.add(demand.getAbsolutePath());
        args.add("--network");
        args.add(input.getAbsolutePath());
        for (String odEntry : odEntries) {
            args.add("--od=" + odEntry);
        }
        for (String routeEntry : routeEntries) {
            args.add("--route=" + routeEntry);
        }
        PythonBridge.runWithSavedCurrentNetwork(input, List.of(args), null);
    }

    /** Where the excluded flow sat in its kind's entry list: the first
     *  index where the full list and the list-without-it diverge. */
    private static int insertionIndex(List<String> fullList, List<String> excludedList) {
        for (int i = 0; i < excludedList.size(); i++) {
            if (i >= fullList.size() || !fullList.get(i).equals(excludedList.get(i))) {
                return i;
            }
        }
        return excludedList.size();
    }

    /** Delete rewrites config/demand_config.xml without the selected
     *  flow, through the same write-demand tool every other demand write
     *  uses. */
    private void deleteSelectedFlow() {
        DemandEntry selected = demandList.getSelectedValue();
        if (selected == null) {
            Log.notify("Select a flow to delete.");
            return;
        }
        File input = NetworkLayers.requireCurrentLayerFile();
        if (input == null) {
            return;
        }
        File scenario = NetworkLayers.requireScenarioRoot(input);
        if (scenario == null) {
            return;
        }
        File demand = new File(new File(scenario, "config"), "demand_config.xml");
        int confirmed = JOptionPane.showConfirmDialog(
                MainApplication.getMainFrame(),
                "Delete this flow from demand_config.xml?\n\n" + selected,
                "Delete Flow",
                JOptionPane.OK_CANCEL_OPTION);
        if (confirmed != JOptionPane.OK_OPTION) {
            return;
        }
        List<String> args = new ArrayList<>();
        args.add("write-demand");
        args.add("--output");
        args.add(demand.getAbsolutePath());
        args.add("--network");
        args.add(input.getAbsolutePath());
        for (String entry : DemandWriter.odDemandEntries(demand, selected.flowIndex)) {
            args.add("--od=" + entry);
        }
        for (String entry : DemandWriter.routeDemandEntries(demand, selected.flowIndex)) {
            args.add("--route=" + entry);
        }
        demandList.clearSelection();
        PythonBridge.runWithSavedCurrentNetwork(input, List.of(args), null);
    }

    /**
     * Read the project's demand file into the Flows list.
     *
     * <p>Called when the project's layers open (see
     * {@link ProjectLoader#installDemandProjectLoader()}), so the list
     * is populated before the user asks, exactly as Relations is. Nothing
     * here can raise a dialog: it resolves the scenario from the network
     * layer's associated file, and when there is no demand file to read it
     * says so in one line rather than asking for one.
     */
    public void refreshDemandList() {
        DemandEntry selected = demandList.getSelectedValue();
        String selectedKey = selected == null ? "" : selected.selectionKey();
        demandModel.clear();
        File current = NetworkLayers.currentLayerFile();
        File scenario = NetworkLayers.scenarioRoot(current);
        if (scenario == null) {
            showEmptyState(current == null
                    ? "No airspace network is open yet."
                    : "This network is not inside a scenario folder, so it has no demand file.");
            return;
        }
        File demand = new File(new File(scenario, "config"), "demand_config.xml");
        // The mirror is rebuilt FIRST, so restoring the list selection below
        // finds a mirror object to select.
        DemandMirrorService.refreshDemandMirror();
        for (DemandEntry entry : DemandEntry.readDemand(demand)) {
            demandModel.addElement(entry);
            if (!selectedKey.isBlank() && selectedKey.equals(entry.selectionKey())) {
                demandList.setSelectedValue(entry, true);
            }
        }
        if (demandModel.isEmpty()) {
            showEmptyState(demand.isFile()
                    ? "This scenario's demand file has no flows yet - use Add."
                    : "This scenario has no config/demand_config.xml yet - use Add to create one.");
        } else {
            emptyState.setVisible(false);
        }
    }

    /**
     * Say WHY there are no flows, in one line.
     *
     * <p>Design decision: a scenario with no demand file shows an empty state
     * with an explanation, never a file chooser. The chooser was the old
     * behaviour and it asked the user to find a file the project is supposed
     * to own.
     */
    private void showEmptyState(String reason) {
        emptyState.setText("<html>" + reason + "</html>");
        emptyState.setVisible(true);
    }

    /**
     * Keep the flow list in step with the map: a selection that is not this
     * flow's mirror object clears the list selection, so the panel never
     * claims a flow is selected while Tags/Memberships shows something else.
     */
    private void syncDemandListWithMapSelection(DataSelectionListener.SelectionChangeEvent event) {
        DemandEntry selected = demandList.getSelectedValue();
        if (selected == null || selectionIsFlowMirror(event.getSelection())) {
            return;
        }
        clearDemandSelectionFromMap();
    }

    public void clearDemandSelectionFromMap() {
        updatingDemandSelectionFromMap = true;
        try {
            demandList.clearSelection();
        } finally {
            updatingDemandSelectionFromMap = false;
        }
    }

    /**
     * Select one flow's mirror object, so the NATIVE Tags/Memberships panel
     * shows and edits that flow's attributes.
     *
     * <p>Activating the mirror layer is not a shortcut, it is the mechanism:
     * {@code SelectionEventManager} only forwards selection events from the
     * ACTIVE data set, so the native panel can only ever show the active
     * layer's selection. The network layer stays open and untouched, one
     * click away in the Layers list.
     */
    private void selectFlowInMirror(DemandEntry entry) {
        if (entry == null) {
            return;
        }
        DemandMirrorLayer mirror = DemandMirrorService.requireDemandMirror();
        if (mirror == null) {
            return;
        }
        OsmPrimitive flowObject = PluginState.demandMirrorObjects.get(entry.selectionKey());
        // A flow object that is not IN the mirror's data set counts as
        // absent, not as usable. Selecting an orphaned primitive is how the
        // fourth-batch crash surfaced: JOSM dereferences getDataSet()
        // without a guard, so an orphan reaching a selection is a bug even
        // when the reference itself is still live.
        if (flowObject == null || flowObject.getDataSet() != mirror.getDataSet()) {
            DemandMirrorService.refreshDemandMirror();
            flowObject = PluginState.demandMirrorObjects.get(entry.selectionKey());
        }
        if (flowObject == null || flowObject.getDataSet() != mirror.getDataSet()) {
            Log.notify("Could not mirror this flow; refresh the demand list.");
            return;
        }
        selectRouteForFlow(entry);
        MainApplication.getLayerManager().setActiveLayer(mirror);
        mirror.getDataSet().setSelected(flowObject);
    }

    /**
     * Highlight the route named by a route-demand flow on the real network
     * layer while the flow mirror remains active for tag editing.
     */
    private void selectRouteForFlow(DemandEntry entry) {
        OsmDataLayer network = NetworkLayers.networkDataLayer();
        if (network == null || entry == null || !entry.isRouteDemand()) {
            return;
        }
        Relation route = uniqueRouteForDemand(network.getDataSet(), entry.routeId);
        if (route == null) {
            return;
        }
        network.getDataSet().setSelected(route);
        network.invalidate();
    }

    private Relation uniqueRouteForDemand(DataSet dataSet, String routeId) {
        if (dataSet == null || routeId == null || routeId.isBlank()) {
            return null;
        }
        Relation match = null;
        for (Relation relation : dataSet.getRelations()) {
            if (!SemanticIds.routeMatches(relation, routeId)) {
                continue;
            }
            if (match != null) {
                Log.notify("No unique route relation found for Route ID " + routeId);
                return null;
            }
            match = relation;
        }
        if (match == null) {
            Log.notify("No unique route relation found for Route ID " + routeId);
        }
        return match;
    }

    /** Whether a selection is one of the mirror's flow objects. */
    private boolean selectionIsFlowMirror(Set<? extends OsmPrimitive> selection) {
        if (selection == null || selection.isEmpty()) {
            return false;
        }
        for (OsmPrimitive primitive : selection) {
            if (PluginState.demandMirrorFlows.containsKey(primitive)) {
                return true;
            }
        }
        return false;
    }
}
