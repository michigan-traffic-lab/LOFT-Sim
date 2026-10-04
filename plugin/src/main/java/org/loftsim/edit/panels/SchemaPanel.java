package org.loftsim.edit.panels;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.awt.BorderLayout;
import java.awt.Color;
import java.awt.Component;
import java.awt.Font;
import java.io.File;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import javax.swing.BorderFactory;
import javax.swing.DefaultCellEditor;
import javax.swing.JComboBox;
import javax.swing.JComponent;
import javax.swing.JLabel;
import javax.swing.JPanel;
import javax.swing.JScrollPane;
import javax.swing.JTable;
import javax.swing.UIManager;
import javax.swing.table.AbstractTableModel;
import javax.swing.table.DefaultTableCellRenderer;
import javax.swing.table.TableCellEditor;

import org.openstreetmap.josm.command.ChangePropertyCommand;
import org.openstreetmap.josm.data.UndoRedoHandler;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.data.osm.event.DataSetListenerAdapter;
import org.openstreetmap.josm.data.osm.event.DatasetEventManager;
import org.openstreetmap.josm.data.osm.event.SelectionEventManager;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.Notification;
import org.openstreetmap.josm.gui.dialogs.ToggleDialog;
import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.HelpLinks;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.demand.DemandMirrorService;
import org.loftsim.edit.demand.DemandWriter;
import org.loftsim.edit.schema.AirspaceSchema;
import org.loftsim.edit.schema.CnsSiteTagSchema;
import org.loftsim.edit.schema.SemanticIds;

/**
 * The Schema inspector: a dockable, selection-driven view of the COMPLETE
 * attribute list of whatever is selected.
 *
 * <p>This panel is what makes minimal creation safe. JOSM's
 * Tags/Memberships panel can only display tags that exist, so for a long
 * time the editor stamped every simulator default at creation time just to
 * keep the attribute vocabulary discoverable - at the cost of a noisy tag
 * panel and a network file full of values nobody chose. Reading
 * the generated airspace_schema.json at run time moves that discovery job here,
 * where an attribute can be listed whether or not a tag backs it.
 *
 * <p>Every row is one attribute, and the Source column answers ONE
 * question in words that need no glossary: why does this row have the
 * value it shows?
 * <ul>
 *   <li><b>required</b> - the editor always writes it; it cannot be
 *       cleared back to anything;</li>
 *   <li><b>set by you</b> - you entered it, so the tag is in the OSM
 *       file;</li>
 *   <li><b>simulator default</b> - nothing is written; this is the value
 *       the simulator will use, shown in grey italics.</li>
 * </ul>
 *
 * <p>The middle one used to read "authored" and the last "inherited".
 * Both were jargon: they described the mechanism rather than answering the
 * question, and "authored" was misread as "anchored" on first contact.
 * Note that "optional" would be the WRONG word for the middle row - a
 * required row and a set-by-you row are BOTH in the file, and telling
 * those two apart from a default is the entire job of this column.</p>
 *
 * <p>Every row is therefore an OSM tag of the selected element. This panel
 * lists the AIRSPACE NETWORK, and nothing else: operation strategy is
 * configured outside the network and has no representation here.</p>
 *
 * <p>Editing a row writes the tag through an undoable
 * {@link ChangePropertyCommand}, INCLUDING when the typed value equals the
 * simulator default: OSM tags carry no "explicitly set" bit, so the
 * editor never infers intent. Blanking a row deletes the tag and the row
 * goes back to reading "simulator default".
 *
 * <p>Selection handling: one object shows its class schema; a homogeneous
 * multi-selection shows the shared schema and edits apply to all of it,
 * with disagreeing values rendered as {@code <differs>}; a mixed selection
 * and an empty selection each get an explicit idle message rather than a
 * blank box.
 */
/** Laid out through {@code createLayout}, so it carries JOSM's standard
 *  title bar and its close (X) button; see {@link DemandPanel}. */
public class SchemaPanel extends ToggleDialog {
    private static final String SOURCE_REQUIRED = "required";
    private static final String SOURCE_USER_SET = "set by you";
    private static final String SOURCE_SIMULATOR_DEFAULT = "simulator default";
    private static final String DIFFERS = "<differs>";
    /** The demand-flow record's class key; see {@link #homogeneousClass}. */
    private static final String CLASS_FLOW = "flow";

    private final JLabel headerLabel = new JLabel();
    private final JLabel hintLabel = new JLabel();
    private final SchemaTableModel model = new SchemaTableModel();
    private final JTable table = new JTable(model) {
        /** Enum-valued attributes are picked from their allowed values;
         *  the blank first entry is how the user clears a tag back to the
         *  simulator default. Free-form attributes keep a plain text
         *  editor. */
        @Override
        public TableCellEditor getCellEditor(int rowIndex, int columnIndex) {
            if (columnIndex == 1) {
                SchemaRow row = model.rowAt(convertRowIndexToModel(rowIndex));
                if (row != null && row.values != null && !row.values.isEmpty()) {
                    JComboBox<String> combo = new JComboBox<>();
                    combo.setEditable(true);
                    combo.addItem("");
                    for (String allowed : row.values) {
                        combo.addItem(allowed);
                    }
                    combo.setSelectedItem(row.value == null ? "" : row.value);
                    return new DefaultCellEditor(combo);
                }
            }
            return super.getCellEditor(rowIndex, columnIndex);
        }
    };

    public SchemaPanel() {
        super(
                // "Object Schema": the panel that lists the COMPLETE
                // attribute set of the selected airspace object, including
                // what the simulator supplies. "Object" is doing work here -
                // it separates this from airspace_schema.json, the
                // FILE, which is a different thing with the same short name.
                tr("Object Schema"),
                // Its own glyph, shipped in this jar at
                // images/dialogs/loft_schema.svg. It used to borrow JOSM's
                // "validator" checkmark, which is also what Open
                // Validation Window shows: one glyph, two unrelated
                // functions. This one is an attribute list, with the last
                // value row broken up the way the panel greys out a row
                // nothing is written for.
                "loft_schema",
                // One short sentence, for the reason given on the Demand
                // Panel's tooltip above. The part that was cut - that the
                // list includes the values inherited from the simulator, and
                // that a grey italic row is one nothing is written for - is
                // NOT lost: it is on the panel itself, in the hint line
                // under the header, and in doc/airspace-editor/network-authoring/objects.md.
                tr("Every attribute of the selected object."),
                null,
                192,
                true);

        JPanel top = new JPanel(new BorderLayout(4, 2));
        headerLabel.setText("Select an airspace object.");
        top.add(headerLabel, BorderLayout.NORTH);
        hintLabel.setFont(hintLabel.getFont().deriveFont(Font.ITALIC));
        hintLabel.setText("Grey italic = not written to the file; the simulator supplies the value.");
        top.add(hintLabel, BorderLayout.CENTER);
        top.setBorder(BorderFactory.createEmptyBorder(0, 4, 4, 4));

        table.setRowSelectionAllowed(true);
        table.setFillsViewportHeight(true);
        table.getTableHeader().setReorderingAllowed(false);
        table.setDefaultRenderer(Object.class, new SchemaCellRenderer());
        // The Source column now spells its values out in words, so it
        // needs real width; "simulator default" must not ellipsize into
        // something unreadable.
        table.getColumnModel().getColumn(0).setPreferredWidth(150);
        table.getColumnModel().getColumn(1).setPreferredWidth(100);
        table.getColumnModel().getColumn(2).setPreferredWidth(50);
        table.getColumnModel().getColumn(3).setPreferredWidth(60);
        table.getColumnModel().getColumn(4).setPreferredWidth(110);

        JPanel content = new JPanel(new BorderLayout(4, 4));
        content.add(top, BorderLayout.NORTH);
        content.add(new JScrollPane(table), BorderLayout.CENTER);
        // createLayout is what gives a ToggleDialog its standard title bar,
        // and with it the close (X) button, the detach/dock buttons and the
        // Windows-menu behaviour every native JOSM dockable has. See the
        // class comment for why the panel must not lay itself out instead.
        createLayout(content, false, null);
        // The title bar's help button, pointed at the page that explains this
        // panel; see DemandPanel.helpTopic and redirectHelpButton.
        HelpLinks.redirectHelpButton(this, HelpLinks.SCHEMA_PANEL_DOC_URL);

        SelectionEventManager.getInstance()
                .addSelectionListenerForEdt(event -> refreshFromSelection());
        // Tag edits made anywhere else (Tags/Memberships, a preset dialog,
        // undo) must be reflected here too, otherwise the inspector shows
        // a stale set-by-you / simulator-default split.
        DatasetEventManager.getInstance().addDatasetListener(
                new DataSetListenerAdapter(event -> refreshFromSelection()),
                DatasetEventManager.FireMode.IN_EDT);
    }

    /** A readable help topic; see {@code DemandPanel.helpTopic}. */
    @Override
    public String helpTopic() {
        return "AirspaceObjectSchemaPanel";
    }

    public void refreshFromSelection() {
        // Dataset events fire per command, and a bulk action such as
        // Auto-Split Corridors emits a lot of them. There is nothing to
        // recompute while the dialog is collapsed.
        refreshFromSelection(false);
    }

    private void refreshFromSelection(boolean force) {
        if (!force && !isDialogShowing()) {
            return;
        }
        try {
            render(viewForSelection(MainApplication.getLayerManager().getEditDataSet()));
        } catch (RuntimeException ex) {
            Logging.warn(ex);
            showIdle("Object Schema could not be refreshed for this selection.");
        }
    }

    /**
     * The view for one data set's selection, computed and returned rather
     * than painted, so that "there is nothing to show" is a VALUE and not a
     * branch that skips the render. See {@link SchemaView} for why: every
     * one of these used to be an early return, and the one that fired for a
     * demand flow left the previous object's table on screen.
     */
    public static SchemaView viewForSelection(DataSet dataSet) {
        if (dataSet == null) {
            return SchemaView.idle("No editable layer open.");
        }
        List<OsmPrimitive> selected = new ArrayList<>();
        for (OsmPrimitive primitive : dataSet.getAllSelected()) {
            if (!primitive.isDeleted()) {
                selected.add(primitive);
            }
        }
        if (selected.isEmpty()) {
            return SchemaView.idle("Nothing selected. Select a node or corridor to see"
                    + " its complete attribute list.");
        }
        String elementClass = homogeneousClass(selected);
        if (elementClass == null) {
            return SchemaView.idle(selected.size() == 1
                    ? "The selected object is not an airspace node or"
                            + " corridor, so it has no schema."
                    : selected.size() + " objects of mixed types selected."
                            + " Select a single object, or several of the"
                            + " same type.");
        }
        // The launcher stages a COPY of the generated schema (loft.edit.schema),
        // so regenerating it takes effect only once loft-edit-launch copies it
        // again; the message names the file actually read and says so.
        File schemaFile = PythonBridge.schemaFile();
        AirspaceSchema schema = AirspaceSchema.load(schemaFile);
        if (schema.isEmpty()) {
            return SchemaView.idle(schemaFile.getPath() + " could not be read;"
                    + " run 'python dev-tools/generate_schema.py' and restart"
                    + " with loft-edit-launch (it re-stages the schema).");
        }
        List<SchemaRow> rows = buildRows(schema, elementClass, selected);
        if (rows.isEmpty()) {
            return SchemaView.idle("No schema entry for '" + elementClass + "'.");
        }
        return SchemaView.table(
                elementClass, hintFor(schema, elementClass), rows, selected);
    }

    /**
     * The ONLY place that writes this panel's labels or its table, so an
     * idle view necessarily clears the rows the last one put there.
     */
    private void render(SchemaView view) {
        if (view.isIdle()) {
            showIdle(view.idleMessage());
            return;
        }
        headerLabel.setText(view.header());
        headerLabel.setToolTipText(null);
        hintLabel.setText(view.hint());
        model.setRows(view.rows, view.targets);
    }

    /** The hint line under the header. A flow adds its "choose one" groups,
     *  because the rows only list the alternative the flow actually took;
     *  see {@link #buildFlowRows}. */
    private static String hintFor(AirspaceSchema schema, String elementClass) {
        String grey = "Grey italic = not written to the file;"
                + " the simulator supplies the value.";
        if (!CLASS_FLOW.equals(elementClass)) {
            return grey;
        }
        String banner = DemandWriter.flowOneOfBanner();
        return banner.isEmpty() ? grey : grey + "      " + banner;
    }

    private void showIdle(String message) {
        headerLabel.setText(message);
        // A narrow panel ellipsizes a long message (the schema one carries a
        // path); the tooltip keeps the whole text readable.
        headerLabel.setToolTipText(message);
        hintLabel.setText(" ");
        model.setRows(List.of(), List.of());
    }

    /**
     * The shared schema class of a selection, or null when it is mixed.
     * Ways and nodes never share a class, so the primitive kind is part of
     * the identity.
     *
     * <p>A DEMAND FLOW comes first, before anything is read off the tags.
     * Owner feedback, fourth batch item 4: selecting a flow changed the
     * native Tags panel and left this one showing the previous object. A
     * flow's mirror object is a {@code Node} carrying no {@code node_type},
     * so it fell into the "node with no node_type defaults to waypoint"
     * branch below and the panel rendered a WAYPOINT table whose every row
     * was blank or grey - which from the user's seat is indistinguishable
     * from a frozen panel. A flow is not a waypoint; it has its own record
     * in the schema, and {@link #buildFlowRows} renders it.
     */
    private static String homogeneousClass(List<OsmPrimitive> selected) {
        String shared = null;
        for (OsmPrimitive primitive : selected) {
            String current;
            if (DemandMirrorService.isDemandFlowObject(primitive)) {
                current = CLASS_FLOW;
            } else if (primitive instanceof Node) {
                if (CnsSiteTagSchema.isInfrastructureCandidate((Node) primitive)) {
                    // The canonical type, not the raw tag: a legacy site
                    // identified by a model tag or a retired spelling must
                    // still inspect against a real schema entry.
                    current = "site:" + CnsSiteTagSchema.inferSiteType((Node) primitive);
                } else {
                    String nodeType = primitive.get("node_type");
                    current = "node:" + (nodeType == null || nodeType.isBlank()
                            ? "waypoint" : nodeType.trim());
                }
            } else if (primitive instanceof Way) {
                if (!SemanticIds.isAirspaceWay((Way) primitive)) {
                    return null;
                }
                String wayType = primitive.get("way_type");
                current = "way:" + (wayType == null || wayType.isBlank()
                        ? "corridor" : wayType.trim());
            } else if (primitive instanceof Relation) {
                if (!SemanticIds.isRouteRelation(primitive)) {
                    return null;
                }
                current = "relation:" + SemanticIds.routeRelationType();
            } else {
                return null;
            }
            if (shared == null) {
                shared = current;
            } else if (!shared.equals(current)) {
                return null;
            }
        }
        return shared;
    }

    private static String blankToNull(String value) {
        return value == null || value.isBlank() ? "?" : value.trim();
    }

    /** Build the required rows, then the optional ones, for one class. */
    private static List<SchemaRow> buildRows(
            AirspaceSchema schema,
            String elementClass,
            List<OsmPrimitive> selected) {
        List<SchemaRow> rows = new ArrayList<>();
        boolean isNode = elementClass.startsWith("node:");
        boolean isWay = elementClass.startsWith("way:");
        if (elementClass.startsWith("site:")) {
            return buildSiteRows(
                    schema, elementClass.substring("site:".length()), selected);
        }
        if (("relation:" + schema.routeRelationType()).equals(elementClass)) {
            return buildRouteRows(schema, selected);
        }
        if (CLASS_FLOW.equals(elementClass)) {
            return buildFlowRows(schema, selected);
        }
        if (!isNode && !isWay) {
            return rows;
        }
        String type = elementClass.substring(elementClass.indexOf(':') + 1);
        List<String> required = isNode ? schema.nodeRequired(type) : schema.wayRequired(type);
        List<String> optional = isNode ? schema.nodeOptional(type) : schema.wayOptional(type);

        String discriminator = isNode ? "node_type" : "way_type";
        rows.add(row(discriminator, SOURCE_REQUIRED,
                sharedValue(selected, discriminator),
                schema.requiredAttribute(discriminator), "",
                "Class discriminator; always written.", List.of(), false));
        for (String key : required) {
            AirspaceSchema.AttributeSpec spec = schema.requiredAttribute(key);
            rows.add(row(key, SOURCE_REQUIRED, sharedValue(selected, key), spec, "",
                    "Always written; it cannot be cleared.  " + spec.description,
                    List.of(), true));
        }
        for (String key : optional) {
            AirspaceSchema.AttributeSpec spec = isNode
                    ? schema.nodeAttribute(type, key)
                    : schema.wayAttribute(type, key);
            String value = sharedValue(selected, key);
            boolean authored = value != null;
            rows.add(row(
                    key,
                    authored ? SOURCE_USER_SET : SOURCE_SIMULATOR_DEFAULT,
                    authored ? value : spec.simulatorDefault,
                    spec,
                    spec.defaultSource,
                    spec.description,
                    spec.values,
                    true));
        }
        return rows;
    }

    /**
     * Rows for a route relation, from the schema's route record: the
     * type=air_route discriminator plus the required route_id. The ordered
     * way members live in JOSM's own Tags/Memberships panel; this panel
     * lists the ATTRIBUTES the simulator reads.
     */
    private static List<SchemaRow> buildRouteRows(
            AirspaceSchema schema,
            List<OsmPrimitive> selected) {
        List<SchemaRow> rows = new ArrayList<>();
        Map<String, String> discriminator = schema.routeDiscriminator();
        if (discriminator.isEmpty()) {
            return rows;
        }
        for (Map.Entry<String, String> gate : discriminator.entrySet()) {
            rows.add(row(gate.getKey(), SOURCE_REQUIRED,
                    sharedValue(selected, gate.getKey()), null, "",
                    "Relation gate; always written. " + schema.routeDescription(),
                    List.of(), false));
        }
        for (String key : schema.routeRequired()) {
            AirspaceSchema.AttributeSpec spec = schema.routeAttribute(key);
            rows.add(row(key, SOURCE_REQUIRED, sharedValue(selected, key), spec, "",
                    "Always written; minted at creation when blank.  " + spec.description,
                    List.of(), true));
        }
        return rows;
    }

    /**
     * Rows for a demand flow, from the schema's flow record.
     *
     * <p>A flow is not an OSM object - it is a {@code <flow>} row in
     * config/demand_config.xml, mirrored onto a node so JOSM's own panels
     * can drive it (see {@link DemandMirrorLayer}). Everything the panel
     * renders for a node applies unchanged: the required attribute, the
     * optional ones with their simulator defaults in grey, and an edit that
     * writes the tag through {@link ChangePropertyCommand} - which lands on
     * the mirror as a {@code TagsChangedEvent} and is written back to
     * demand_config.xml through {@code write-demand}, exactly as an edit made
     * in Tags/Memberships is.
     *
     * <h2>The two one-of groups</h2>
     * The flow record's {@code path} and {@code arrival} groups are
     * "choose exactly one", and they are rendered without inventing a fourth
     * Source value, because the Source column answers ONE question and three
     * answers is the whole design:
     * <ul>
     *   <li>a one-of key the flow AUTHORS reads {@code set by you};</li>
     *   <li>a key of the same CHOICE that is still blank reads
     *       {@code required} - picking {@code origin} makes
     *       {@code destination} required, and the validator says so;</li>
     *   <li>the keys of the choices the flow did NOT take are not listed at
     *       all. They have no value, no default, and no bearing on this
     *       flow; listing them with a grey default would claim the simulator
     *       supplies one, which is false. The alternatives are named in the
     *       hint line instead, so nothing is hidden.</li>
     * </ul>
     * A flow that has authored NO choice in a group yet lists every
     * alternative as {@code required}, which is what a half-authored flow
     * needs to see.
     */
    private static List<SchemaRow> buildFlowRows(
            AirspaceSchema schema,
            List<OsmPrimitive> selected) {
        List<SchemaRow> rows = new ArrayList<>();
        List<String> required = schema.flowRequired();
        if (required.isEmpty()) {
            return rows;
        }
        for (String key : required) {
            AirspaceSchema.AttributeSpec spec = schema.flowAttribute(key);
            rows.add(row(key, SOURCE_REQUIRED, sharedValue(selected, key), spec, "",
                    "Always written; minted at creation when blank.  " + spec.description,
                    spec.values, true));
        }
        for (String group : schema.flowOneOfGroups()) {
            List<List<String>> choices = schema.flowOneOfChoices(group);
            boolean anyAuthored = false;
            for (List<String> choice : choices) {
                for (String key : choice) {
                    if (sharedValue(selected, key) != null) {
                        anyAuthored = true;
                        break;
                    }
                }
            }
            for (List<String> choice : choices) {
                boolean thisChoice = !anyAuthored;
                for (String key : choice) {
                    if (sharedValue(selected, key) != null) {
                        thisChoice = true;
                    }
                }
                if (!thisChoice) {
                    // A choice this flow did not take; see the method
                    // comment for why it is named in the hint instead.
                    continue;
                }
                for (String key : choice) {
                    AirspaceSchema.AttributeSpec spec = schema.flowAttribute(key);
                    String value = sharedValue(selected, key);
                    rows.add(row(
                            key,
                            value == null ? SOURCE_REQUIRED : SOURCE_USER_SET,
                            value,
                            spec,
                            "",
                            "One of the '" + group + "' group.  "
                                    + schema.flowOneOfDescription(group) + "  "
                                    + spec.description,
                            spec.values,
                            true));
                }
            }
        }
        for (String key : schema.flowOptional()) {
            AirspaceSchema.AttributeSpec spec = schema.flowAttribute(key);
            String value = sharedValue(selected, key);
            boolean authored = value != null;
            rows.add(row(
                    key,
                    authored ? SOURCE_USER_SET : SOURCE_SIMULATOR_DEFAULT,
                    authored ? value : spec.simulatorDefault,
                    spec,
                    spec.defaultSource,
                    spec.description,
                    spec.values,
                    true));
        }
        return rows;
    }

    /**
     * Rows for a CNS infrastructure site.
     *
     * <p>Sites used to be the one class this panel refused, because they
     * carried their whole parameter set as tags. They no longer do, so
     * they need the panel more than anything else does: the model in
     * force can have twenty device parameters and only two of them are in
     * the file.
     *
     * <p>Only the parameters of the model IN FORCE are listed. The others
     * are not read by the simulator for this site and the normalizer
     * prunes them, so offering them would invite writing dead tags.
     */
    private static List<SchemaRow> buildSiteRows(
            AirspaceSchema schema,
            String siteType,
            List<OsmPrimitive> selected) {
        List<SchemaRow> rows = new ArrayList<>();
        List<String> models = schema.siteModels(siteType);
        if (models.isEmpty()) {
            return rows;
        }
        String modelKey = schema.siteModelKey(siteType);
        String authoredModel = modelKey.isEmpty() ? null : sharedValue(selected, modelKey);
        String model = authoredModel != null && models.contains(authoredModel)
                ? authoredModel
                : schema.siteDefaultModel(siteType);
        if (!models.contains(model)) {
            model = models.get(0);
        }

        rows.add(row("node_type", SOURCE_REQUIRED, sharedValue(selected, "node_type"),
                schema.requiredAttribute("node_type"), "",
                "Class discriminator; always written.", List.of(), false));
        rows.add(row("node_id", SOURCE_REQUIRED, sharedValue(selected, "node_id"),
                schema.requiredAttribute("node_id"), "",
                "Always written; it cannot be cleared.", List.of(), true));
        if (!modelKey.isEmpty()) {
            rows.add(row(
                    modelKey,
                    SOURCE_REQUIRED,
                    authoredModel == null ? model : authoredModel,
                    schema.siteModelAttribute(siteType),
                    "",
                    "Selects which parameter block the simulator evaluates;"
                            + " always written.",
                    models,
                    true));
        }
        for (String key : schema.siteRequiredParameters()) {
            AirspaceSchema.AttributeSpec spec = schema.siteAttribute(siteType, model, key);
            rows.add(row(key, SOURCE_REQUIRED, sharedValue(selected, key), spec, "",
                    spec.description, spec.values, true));
        }
        for (String key : schema.siteModelParameters(siteType, model)) {
            if (schema.siteRequiredParameters().contains(key)) {
                continue;
            }
            AirspaceSchema.AttributeSpec spec = schema.siteAttribute(siteType, model, key);
            String value = sharedValue(selected, key);
            boolean authored = value != null;
            rows.add(row(
                    key,
                    authored ? SOURCE_USER_SET : SOURCE_SIMULATOR_DEFAULT,
                    authored ? value : spec.simulatorDefault,
                    spec,
                    spec.defaultSource,
                    spec.description,
                    spec.values,
                    true));
        }
        return rows;
    }

    private static SchemaRow row(
            String key,
            String source,
            String value,
            AirspaceSchema.AttributeSpec spec,
            String defaultSource,
            String description,
            List<String> values,
            boolean editable) {
        SchemaRow schemaRow = new SchemaRow();
        schemaRow.key = key;
        schemaRow.source = source;
        schemaRow.value = value == null ? "" : value;
        schemaRow.valueType = spec == null ? "" : spec.valueType;
        schemaRow.unit = spec == null ? "" : spec.displayUnit();
        schemaRow.defaultSource = defaultSource;
        schemaRow.description = description;
        schemaRow.values = values;
        schemaRow.editable = editable;
        return schemaRow;
    }

    /**
     * The value all selected objects agree on, {@link #DIFFERS} when they
     * disagree, or null when none of them carries the tag.
     */
    private static String sharedValue(List<OsmPrimitive> selected, String key) {
        String shared = null;
        boolean seen = false;
        for (OsmPrimitive primitive : selected) {
            String value = primitive.get(key);
            String normalized = value == null || value.isBlank() ? null : value;
            if (!seen) {
                shared = normalized;
                seen = true;
            } else if (shared == null ? normalized != null : !shared.equals(normalized)) {
                return DIFFERS;
            }
        }
        return shared;
    }

    /**
     * Writes edits straight through to the primitives as undoable
     * commands. A typed value is always written, even when it equals the
     * simulator default; an emptied cell removes the tag.
     */
    public final class SchemaTableModel extends AbstractTableModel {
        // Value stays at index 1: it is the one editable column, and
        // isCellEditable/setValueAt key on that index.
        private final String[] columns = {"Attribute", "Value", "Unit", "Type", "Source"};
        private List<SchemaRow> rows = new ArrayList<>();
        private List<OsmPrimitive> targets = new ArrayList<>();

        void setRows(List<SchemaRow> newRows, List<OsmPrimitive> newTargets) {
            this.rows = new ArrayList<>(newRows);
            this.targets = new ArrayList<>(newTargets);
            fireTableDataChanged();
        }

        SchemaRow rowAt(int index) {
            return index >= 0 && index < rows.size() ? rows.get(index) : null;
        }

        @Override
        public int getRowCount() {
            return rows.size();
        }

        @Override
        public int getColumnCount() {
            return columns.length;
        }

        @Override
        public String getColumnName(int column) {
            return columns[column];
        }

        @Override
        public Object getValueAt(int rowIndex, int columnIndex) {
            SchemaRow row = rows.get(rowIndex);
            switch (columnIndex) {
                case 0: return row.key;
                case 1: return row.value;
                case 2: return row.unit;
                case 3: return row.valueType;
                default: return row.source;
            }
        }

        @Override
        public boolean isCellEditable(int rowIndex, int columnIndex) {
            return columnIndex == 1 && rows.get(rowIndex).editable && !targets.isEmpty();
        }

        @Override
        public void setValueAt(Object value, int rowIndex, int columnIndex) {
            if (columnIndex != 1) {
                return;
            }
            SchemaRow row = rowAt(rowIndex);
            if (row == null || targets.isEmpty()) {
                return;
            }
            String text = value == null ? "" : value.toString().trim();
            if (DIFFERS.equals(text)) {
                return;
            }
            String current = row.value == null ? "" : row.value;
            if (text.equals(current) && !SOURCE_SIMULATOR_DEFAULT.equals(row.source)) {
                return;
            }
            // An empty cell deletes the tag: the attribute goes back to
            // being supplied silently by the simulator. Any other value is
            // written verbatim, default-equal or not.
            String newValue = text.isEmpty() ? null : text;
            try {
                UndoRedoHandler.getInstance().add(new ChangePropertyCommand(
                        new ArrayList<>(targets), row.key, newValue));
                refreshFromSelection();
            } catch (RuntimeException ex) {
                Logging.warn(ex);
                new Notification("Could not update this object attribute; see the JOSM log.")
                        .setDuration(Notification.TIME_LONG)
                        .show();
            }
        }
    }

    /** Greys out and italicises the rows that are not actually written. */
    public final class SchemaCellRenderer extends DefaultTableCellRenderer {
        @Override
        public Component getTableCellRendererComponent(
                JTable source,
                Object value,
                boolean isSelected,
                boolean hasFocus,
                int rowIndex,
                int columnIndex) {
            Component component = super.getTableCellRendererComponent(
                    source, value, isSelected, hasFocus, rowIndex, columnIndex);
            SchemaRow row = model.rowAt(source.convertRowIndexToModel(rowIndex));
            if (row == null) {
                return component;
            }
            boolean written = SOURCE_USER_SET.equals(row.source)
                    || SOURCE_REQUIRED.equals(row.source);
            component.setFont(component.getFont().deriveFont(
                    written ? Font.PLAIN : Font.ITALIC));
            if (!isSelected) {
                component.setForeground(written
                        ? UIManager.getColor("Table.foreground")
                        : Color.GRAY);
            }
            if (component instanceof JComponent) {
                String tip = row.description == null ? "" : row.description;
                if (SOURCE_SIMULATOR_DEFAULT.equals(row.source)
                        && !row.defaultSource.isEmpty()) {
                    tip = tip + "  Nothing is written for this attribute;"
                            + " the simulator takes the value from "
                            + row.defaultSource + ".";
                }
                ((JComponent) component).setToolTipText(tip.isEmpty() ? null : tip);
            }
            return component;
        }
    }

    /** Opening the panel must show the CURRENT selection immediately: no
     *  selection event fires just because the dialog became visible.
     *  Forced, because the showing flag may not be set yet at this point. */
    @Override
    public void showNotify() {
        super.showNotify();
        refreshFromSelection(true);
    }
}
