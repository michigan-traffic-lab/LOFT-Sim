package org.loftsim.edit.panels;

import java.util.List;

public final class SchemaRow {
    public String key;
    public String source;
    public String value;
    /** integer / float / boolean / string / enum, from the schema. */
    public String valueType;
    /** The physical unit, or empty when the value has none. */
    public String unit;
    public String defaultSource;
    public String description;
    public List<String> values;
    public boolean editable;
}
