package org.loftsim.edit.panels;

import java.util.ArrayList;
import java.util.List;

import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.OsmPrimitive;

/**
 * What the Schema panel must display for one selection: EITHER a table -
 * an element class, its rows, and the objects an edit writes to - OR an
 * idle message. Never both, and never neither.
 *
 * <p>Owner feedback, fourth batch item 4, second half: after clicking a
 * flow the panel went on displaying the LAST airspace object's table,
 * which from the user's seat is indistinguishable from a frozen panel.
 * Every "there is nothing to show" branch used to be its own early return
 * out of {@code refreshFromSelection}, so a branch that forgot to clear
 * the table would leave the previous object's rows on screen. Making the
 * decision a VALUE retires that whole class of bug: the panel computes one
 * SchemaView and hands it to a single render step, and an idle view
 * therefore CLEARS the rows by construction rather than by remembering to.
 *
 * <p>It is also the seam {@code NativeValidationHarness} measures. The
 * panel itself needs a display; this value does not, so what the panel
 * would put on screen for a given selection is machine-checkable.
 */
public final class SchemaView {
    /** The resolved schema class, or null when the panel must sit idle. */
    private final String elementClass;
    private final String idleMessage;
    private final String hint;
    public final List<SchemaRow> rows;
    /** The objects an edit in this table writes to. */
    public final List<OsmPrimitive> targets;

    private SchemaView(
            String elementClass,
            String idleMessage,
            String hint,
            List<SchemaRow> rows,
            List<OsmPrimitive> targets) {
        this.elementClass = elementClass;
        this.idleMessage = idleMessage;
        this.hint = hint;
        this.rows = rows;
        this.targets = targets;
    }

    /** A view with no table at all, only a reason. */
    public static SchemaView idle(String message) {
        return new SchemaView(null, message, " ", List.of(), List.of());
    }

    public static SchemaView table(
            String elementClass,
            String hint,
            List<SchemaRow> rows,
            List<OsmPrimitive> targets) {
        return new SchemaView(elementClass, null, hint, rows, targets);
    }

    /** True when the panel must show its message and NO rows. */
    public boolean isIdle() {
        return elementClass == null;
    }

    /** The header line: the class, and how many objects it covers. */
    public String header() {
        return targets.size() == 1
                ? elementClass
                : elementClass + " (" + targets.size() + " selected)";
    }

    /** The hint line under the header. A flow's also names its one-of
     *  groups, because a flow's rows list only the choice it took. */
    public String hint() {
        return hint;
    }

    /** The schema class this selection resolved to, or null when idle. */
    public String elementClass() {
        return elementClass;
    }

    /** Why the panel is idle, or null when it has a table to show. */
    public String idleMessage() {
        return idleMessage;
    }

    /** The rendered rows' attribute keys, in order; empty when idle. */
    public List<String> rowKeys() {
        List<String> keys = new ArrayList<>();
        for (SchemaRow row : rows) {
            keys.add(row.key);
        }
        return keys;
    }

    /**
     * One row's Source column - {@code required}, {@code set by you} or
     * {@code simulator default} - or null when the row is not rendered.
     */
    public String sourceOf(String key) {
        SchemaRow row = rowOf(key);
        return row == null ? null : row.source;
    }

    /** One row's Value column, or null when the row is not rendered. */
    public String valueOf(String key) {
        SchemaRow row = rowOf(key);
        return row == null ? null : row.value;
    }

    private SchemaRow rowOf(String key) {
        for (SchemaRow row : rows) {
            if (row.key.equals(key)) {
                return row;
            }
        }
        return null;
    }

    /** The view the Schema panel would render for a data set's selection; the
     *  runtime harness's way in. See {@link SchemaView}. */
    public static SchemaView schemaViewForSelection(DataSet dataSet) {
        return SchemaPanel.viewForSelection(dataSet);
    }
}
