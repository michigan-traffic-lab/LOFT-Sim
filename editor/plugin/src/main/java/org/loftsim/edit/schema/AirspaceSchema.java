package org.loftsim.edit.schema;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.loftsim.edit.bridge.PythonBridge;

/**
 * The generated editor schema ({@code airspace_schema.json}), read at run time
 * from the file the launcher names; see {@link #load()}.
 *
 * <p>This is the plugin's ONLY defaults table. It used to carry its own
 * hardcoded copies of the node/way defaults, the CNS site parameter
 * vocabulary, and the smoothing knobs, alongside two more copies on the Python
 * side. The three drifted. The schema JSON is generated from the simulator's
 * own vocabulary by the {@code loft_edit} package's schema generator, so reading
 * it here means a simulator-side change reaches the JOSM forms by regenerating
 * the schema, not by editing Java.
 *
 * <p>The file is parsed with the small reader below rather than a JSON
 * library: the plugin ships as a bare jar against the JOSM classpath and has
 * no dependency mechanism of its own.
 */
public final class AirspaceSchema {

    private static AirspaceSchema cached;
    private static Path cachedPath;
    private static long cachedStamp;

    private final Map<String, Object> root;

    private AirspaceSchema(Map<String, Object> root) {
        this.root = root;
    }

    /**
     * Load (and cache) the schema the launcher staged: the file named by the
     * {@code loft.edit.schema} preference, else
     * {@code <repo>/src/loft_edit/resources/schema/airspace_schema.json}; see
     * {@link PythonBridge#schemaFile()}. Returns an empty schema when the file
     * is missing or unreadable: a missing schema must degrade the forms, never
     * prevent JOSM from opening a network.
     */
    public static AirspaceSchema load() {
        return load(PythonBridge.schemaFile());
    }

    /** Load (and cache) one specific schema file; see {@link #load()}. */
    public static synchronized AirspaceSchema load(java.io.File schemaFile) {
        Path path = schemaFile.toPath();
        long stamp = 0L;
        try {
            stamp = Files.getLastModifiedTime(path).toMillis();
        } catch (IOException ignored) {
            // handled below by the empty-schema fallback
        }
        if (cached != null && path.equals(cachedPath) && stamp == cachedStamp) {
            return cached;
        }
        Map<String, Object> parsed = new LinkedHashMap<>();
        try {
            String text = Files.readString(path, StandardCharsets.UTF_8);
            Object value = new JsonReader(text).readValue();
            if (value instanceof Map) {
                @SuppressWarnings("unchecked")
                Map<String, Object> map = (Map<String, Object>) value;
                parsed = map;
            }
        } catch (IOException | RuntimeException exc) {
            System.err.println("LOFT-Edit: could not read " + path + ": " + exc);
        }
        cached = new AirspaceSchema(parsed);
        cachedPath = path;
        cachedStamp = stamp;
        return cached;
    }

    public boolean isEmpty() {
        return root.isEmpty();
    }

    // -----------------------------------------------------------------
    // Node / way authoring defaults
    // -----------------------------------------------------------------

    /**
     * The COMPLETE tag set stamped on a newly authored node of
     * {@code nodeType}: the class discriminator plus the required attributes
     * that have a static seed. Optional attributes are deliberately absent -
     * the simulator supplies them silently at load time, and the Schema panel
     * is where they are discovered and set.
     */
    public Map<String, String> nodeCreationDefaults(String nodeType) {
        return stringMap(dig("node_types", nodeType, "creation_defaults"));
    }

    /** As {@link #nodeCreationDefaults} for a way. */
    public Map<String, String> wayCreationDefaults(String wayType) {
        return stringMap(dig("way_types", wayType, "creation_defaults"));
    }

    /** Attributes that must be present on a node of {@code nodeType}. */
    public List<String> nodeRequired(String nodeType) {
        return stringList(dig("node_types", nodeType, "required"));
    }

    /** Attributes that must be present on a way of {@code wayType}. */
    public List<String> wayRequired(String wayType) {
        return stringList(dig("way_types", wayType, "required"));
    }

    /** Optional attribute keys of a node class, in schema order. */
    public List<String> nodeOptional(String nodeType) {
        return keys(dig("node_types", nodeType, "optional"));
    }

    /** Optional attribute keys of a way class, in schema order. */
    public List<String> wayOptional(String wayType) {
        return keys(dig("way_types", wayType, "optional"));
    }

    /** One attribute's full specification, for rendering a Schema panel row. */
    public AttributeSpec nodeAttribute(String nodeType, String key) {
        return AttributeSpec.of(key, dig("node_types", nodeType, "optional", key));
    }

    /** As {@link #nodeAttribute} for a way class. */
    public AttributeSpec wayAttribute(String wayType, String key) {
        return AttributeSpec.of(key, dig("way_types", wayType, "optional", key));
    }

    /**
     * One of the always-written attributes (node_id, node_type, altitude,
     * corridor_id, way_type). They carry no {@code optional} entry, so their
     * type and unit live in one shared block rather than being repeated per
     * class - and {@code altitude} is exactly the attribute a form must not
     * leave the reader guessing the unit of.
     */
    public AttributeSpec requiredAttribute(String key) {
        return AttributeSpec.of(key, dig("required_attributes", key));
    }

    /** The one-paragraph statement of the creation/write rule. */
    public String authoringContract() {
        Object value = dig("authoring_contract");
        return value instanceof String ? (String) value : "";
    }

    /**
     * One attribute of one element class, as the Schema panel needs it.
     *
     * <p>{@code simulatorDefault} is the EFFECTIVE value when the attribute is
     * unset, which the panel labels "simulator default" rather than
     * "set by you".
     *
     * <p>{@code valueType} and {@code unit} come straight from the schema.
     * They are not decoration: the project's convention is that SI base units
     * are implicit and keys carry no unit suffix, so {@code geofencing_buffer}
     * says nowhere in its name that it is metres. The panel is where an author
     * finds that out.
     */
    public static final class AttributeSpec {
        /** Unit marker for a value that is not a magnitude at all. */
        public static final String NOT_A_QUANTITY = "none";
        /** Unit marker for a number with no physical unit. */
        public static final String DIMENSIONLESS = "dimensionless";

        public final String key;
        public final String description;
        public final String valueType;
        public final String unit;
        public final String simulatorDefault;
        public final String defaultSource;
        public final List<String> values;

        private AttributeSpec(
                String key,
                String description,
                String valueType,
                String unit,
                String simulatorDefault,
                String defaultSource,
                List<String> values) {
            this.key = key;
            this.description = description;
            this.valueType = valueType;
            this.unit = unit;
            this.simulatorDefault = simulatorDefault;
            this.defaultSource = defaultSource;
            this.values = values;
        }

        /**
         * The unit as a column reads best: a physical unit verbatim, and an
         * empty cell for the two "no unit" markers. The markers exist so the
         * JSON can never be ambiguous about whether a unit was looked up; a
         * table cell does not need to repeat that.
         */
        public String displayUnit() {
            if (unit.isEmpty() || NOT_A_QUANTITY.equals(unit) || DIMENSIONLESS.equals(unit)) {
                return "";
            }
            return unit;
        }

        /** The simulator default with its unit, as "40 m". */
        public String defaultWithUnit() {
            String shown = displayUnit();
            if (simulatorDefault.isEmpty() || shown.isEmpty() || !isNumeric(simulatorDefault)) {
                return simulatorDefault;
            }
            return simulatorDefault + " " + shown;
        }

        /**
         * A few defaults are symbolic rather than numeric - an unset
         * {@code max_interference_range} resolves to the site's
         * {@code coverage_radius} - and those already carry their unit.
         */
        private static boolean isNumeric(String text) {
            try {
                Double.parseDouble(text.trim());
                return true;
            } catch (NumberFormatException exc) {
                return false;
            }
        }

        static AttributeSpec of(String key, Object spec) {
            if (!(spec instanceof Map)) {
                return new AttributeSpec(key, "", "", "", "", "", List.of());
            }
            Map<?, ?> map = (Map<?, ?>) spec;
            return new AttributeSpec(
                    key,
                    specString(spec, "description"),
                    specString(spec, "type"),
                    specString(spec, "unit"),
                    specString(spec, "simulator_default"),
                    specString(spec, "default_source"),
                    stringList(map.get("values")));
        }

        static AttributeSpec raw(
                String key,
                String description,
                String valueType,
                String unit,
                String simulatorDefault,
                String defaultSource,
                List<String> values) {
            return new AttributeSpec(
                    key, description, valueType, unit, simulatorDefault, defaultSource,
                    values);
        }
    }

    public List<String> nodeTypes() {
        return keys(dig("node_types"));
    }

    public List<String> wayTypes() {
        return keys(dig("way_types"));
    }

    /** Allowed values of one way attribute, or an empty list when free-form. */
    public List<String> wayAttributeValues(String key) {
        return stringList(dig("way_shared_optional_attributes", key, "values"));
    }

    /** Network tags the editor must never author. */
    public Set<String> retiredNetworkTags() {
        return new LinkedHashSet<>(stringList(dig("retired_network_tags")));
    }

    /** One-time network tag renames applied when an old file is opened. */
    public Map<String, String> networkRenamedKeys() {
        return stringMap(dig("network_renamed_keys"));
    }

    // -----------------------------------------------------------------
    // CNS infrastructure sites
    // -----------------------------------------------------------------

    public List<String> siteTypes() {
        return keys(dig("infrastructure_sites", "site_types"));
    }

    /** The tag naming the propagation model of a site type (e.g. comm_model). */
    public String siteModelKey(String siteType) {
        Object value = dig("infrastructure_sites", "site_types", siteType, "model_key");
        return value instanceof String ? (String) value : "";
    }

    public List<String> siteModels(String siteType) {
        return keys(dig("infrastructure_sites", "site_types", siteType, "models"));
    }

    /**
     * The model a site of {@code siteType} falls back to when its model key is
     * absent. This is the SIMULATOR's fallback, not merely the first row of
     * the table, so the plugin prunes and inspects against the block the
     * simulator will actually evaluate.
     */
    public String siteDefaultModel(String siteType) {
        Object value = dig("infrastructure_sites", "site_types", siteType, "default_model");
        if (value instanceof String && !((String) value).isBlank()) {
            return (String) value;
        }
        List<String> models = siteModels(siteType);
        return models.isEmpty() ? "" : models.get(0);
    }

    /** Parameter keys of one model of one site type, in schema order. */
    public List<String> siteModelParameters(String siteType, String model) {
        return keys(dig("infrastructure_sites", "site_types", siteType, "models", model));
    }

    /**
     * Site parameters that are REQUIRED rather than defaulted, and so are
     * written whether or not the user touches them.
     */
    public List<String> siteRequiredParameters() {
        return keys(dig("infrastructure_sites", "required_parameters"));
    }

    /**
     * The COMPLETE tag set stamped on a newly authored site of
     * {@code siteType}: the class discriminator, the model key, and the
     * required parameters that have a static seed. Optional device parameters
     * are deliberately absent - the simulator supplies them silently, and the
     * Schema panel is where they are discovered and set.
     */
    public Map<String, String> siteCreationDefaults(String siteType) {
        return stringMap(dig("infrastructure_sites", "site_types", siteType, "creation_defaults"));
    }

    /** Description of one site parameter, for a form tooltip. */
    public String siteParameterDescription(String siteType, String model, String key) {
        return specString(siteParameterSpec(siteType, model, key), "description");
    }

    /**
     * The EFFECTIVE value of one site parameter when it is unset - what the
     * simulator will use, which the Schema panel labels "simulator default".
     * For a required parameter this is its creation seed instead, because a
     * required parameter is never unset.
     */
    public String siteParameterDefault(String siteType, String model, String key) {
        Object spec = siteParameterSpec(siteType, model, key);
        String value = specString(spec, "simulator_default");
        return value.isEmpty() ? specString(spec, "creation_default") : value;
    }

    /** Allowed values of one site parameter, or an empty list when free-form. */
    public List<String> siteParameterValues(String siteType, String model, String key) {
        Object spec = siteParameterSpec(siteType, model, key);
        if (spec instanceof Map) {
            return stringList(((Map<?, ?>) spec).get("values"));
        }
        return List.of();
    }

    /** One site parameter as the Schema panel needs it. */
    public AttributeSpec siteAttribute(String siteType, String model, String key) {
        Object spec = siteParameterSpec(siteType, model, key);
        if (!(spec instanceof Map)) {
            return AttributeSpec.of(key, spec);
        }
        Map<?, ?> map = (Map<?, ?>) spec;
        String simulatorDefault = specString(spec, "simulator_default");
        if (simulatorDefault.isEmpty()) {
            simulatorDefault = specString(spec, "creation_default");
        }
        return AttributeSpec.raw(
                key,
                specString(spec, "description"),
                specString(spec, "type"),
                specString(spec, "unit"),
                simulatorDefault,
                specString(spec, "default_source"),
                stringList(map.get("values")));
    }

    /** The model key of a site type, as a full attribute specification. */
    public AttributeSpec siteModelAttribute(String siteType) {
        return AttributeSpec.of(
                siteModelKey(siteType),
                dig("infrastructure_sites", "site_types", siteType, "model_attribute"));
    }

    private Object siteParameterSpec(String siteType, String model, String key) {
        Object spec = dig("infrastructure_sites", "site_types", siteType, "models", model, key);
        if (!(spec instanceof Map)) {
            spec = dig("infrastructure_sites", "required_parameters", key);
        }
        return spec;
    }

    /** Every canonical parameter key of a site type, across all its models. */
    public Set<String> siteParameterKeys(String siteType) {
        Set<String> keys = new LinkedHashSet<>(siteRequiredParameters());
        String modelKey = siteModelKey(siteType);
        if (!modelKey.isEmpty()) {
            keys.add(modelKey);
        }
        for (String model : siteModels(siteType)) {
            keys.addAll(siteModelParameters(siteType, model));
        }
        return keys;
    }

    public Set<String> siteRetiredKeys() {
        return new LinkedHashSet<>(stringList(dig("infrastructure_sites", "retired_keys")));
    }

    public Map<String, String> siteRenamedKeys() {
        return stringMap(dig("infrastructure_sites", "renamed_keys"));
    }

    /** Retired long site node_type spellings mapped to the abbreviated ones. */
    public Map<String, String> siteRenamedNodeTypes() {
        return stringMap(dig("infrastructure_sites", "renamed_node_types"));
    }

    /** File name of the CNS layer inside a scenario's network directory. */
    public String infrastructureLayerFile() {
        Object value = dig("infrastructure_sites", "layer_file");
        String text = value instanceof String ? (String) value : "network/infrastructure.osm";
        int slash = text.lastIndexOf('/');
        return slash >= 0 ? text.substring(slash + 1) : text;
    }

    // -----------------------------------------------------------------
    // Corridor smoothing
    // -----------------------------------------------------------------

    public List<String> smoothingParameters() {
        return keys(dig("network_smoothing", "parameters"));
    }

    public String smoothingDefault(String key, String fallback) {
        String value = specString(dig("network_smoothing", "parameters", key), "default");
        return value.isEmpty() ? fallback : value;
    }

    public String smoothingDescription(String key) {
        return specString(dig("network_smoothing", "parameters", key), "description");
    }

    public List<String> smoothingValues(String key) {
        Object spec = dig("network_smoothing", "parameters", key);
        if (spec instanceof Map) {
            return stringList(((Map<?, ?>) spec).get("values"));
        }
        return List.of();
    }

    /** Smoothing keys the simulator removed; authoring one is a load error. */
    public Set<String> smoothingRemovedKeys() {
        Object removed = dig("network_smoothing", "removed_keys");
        if (removed instanceof Map) {
            Set<String> keys = new LinkedHashSet<>();
            for (Object key : ((Map<?, ?>) removed).keySet()) {
                keys.add(String.valueOf(key));
            }
            return keys;
        }
        return Set.of();
    }

    // -----------------------------------------------------------------
    // Demand: the per-attribute flow record (schema demand/flow), generated
    // from the simulator loader's exported flow key sets.
    // -----------------------------------------------------------------

    public List<String> arrivalModels() {
        return stringList(dig("demand", "arrival_models"));
    }

    public List<String> arrivalParameters() {
        return keys(dig("demand", "flow", "arrival_parameters"));
    }

    /**
     * One arrival parameter as the demand dialog needs it. The record carries
     * the unit, which is the whole point here: {@code arrival_rate} is per
     * second and {@code arrival_rate_per_hour} is per hour, and confusing the
     * two is a factor-of-3600 error.
     */
    public AttributeSpec arrivalParameter(String key) {
        return AttributeSpec.of(key, dig("demand", "flow", "arrival_parameters", key));
    }

    public String arrivalParameterDescription(String key) {
        return specString(dig("demand", "flow", "arrival_parameters", key), "description");
    }

    public Map<String, String> demandRenamedKeys() {
        return stringMap(dig("demand", "renamed_keys"));
    }

    /** Required flow attributes (flow_id, minted when blank). */
    public List<String> flowRequired() {
        return keys(dig("demand", "flow", "required"));
    }

    /** Optional flow attributes, in schema order. */
    public List<String> flowOptional() {
        return keys(dig("demand", "flow", "optional"));
    }

    /** Path-definition flow attributes, in schema order. */
    public List<String> flowPathAttributes() {
        return keys(dig("demand", "flow", "path_attributes"));
    }

    /** One flow attribute's full specification, wherever its table is. */
    public AttributeSpec flowAttribute(String key) {
        for (String table : new String[] {
                "required", "path_attributes", "arrival_parameters", "optional"}) {
            Object spec = dig("demand", "flow", table, key);
            if (spec instanceof Map) {
                return AttributeSpec.of(key, spec);
            }
        }
        return AttributeSpec.of(key, null);
    }

    /** Names of the flow record's one-of groups (path, arrival). */
    public List<String> flowOneOfGroups() {
        return keys(dig("demand", "flow", "one_of_groups"));
    }

    /** The prose statement of one one-of group, for a dialog header. */
    public String flowOneOfDescription(String group) {
        return specString(dig("demand", "flow", "one_of_groups", group), "description");
    }

    /**
     * The choices of one one-of group, each choice as its ordered key list.
     * Exactly one choice may be authored per flow; the machine-readable
     * groups come from the generated schema, which mirrors the simulator
     * loader.
     */
    public List<List<String>> flowOneOfChoices(String group) {
        Object choices = dig("demand", "flow", "one_of_groups", group, "choices");
        List<List<String>> result = new ArrayList<>();
        if (choices instanceof List) {
            for (Object choice : (List<?>) choices) {
                if (choice instanceof Map) {
                    result.add(stringList(((Map<?, ?>) choice).get("keys")));
                }
            }
        }
        return Collections.unmodifiableList(result);
    }

    // -----------------------------------------------------------------
    // Routes: the route relation record, gated on type=air_route.
    // -----------------------------------------------------------------

    /**
     * The route relation's gate value to fall back on when the schema JSON
     * cannot be read.
     *
     * <p>{@link #load} degrades to an EMPTY schema on a missing or unreadable
     * file, because a bad schema must never stop JOSM opening a network. That
     * degradation is fine for a form - fewer rows - but not for a gate: an
     * empty gate value matches no relation, so every reader would silently
     * decide the document contains no routes. Hence one named fallback rather
     * than five literals at the call sites. The {@code NativeValidationHarness}
     * check "DEFAULT_ROUTE_RELATION_TYPE equals the generated schema's route
     * discriminator" pins it to the generated schema, and
     * {@code tests/test_schema_generation.py} pins that discriminator to
     * {@code loft_edit.contract.ROUTE_RELATION_TYPE}.
     *
     * <p>The value is {@code air_route} and not {@code route}: {@code
     * type=route} is a PUBLIC OSM relation type for real-world transport
     * routes, with a {@code route=<mode>} obligation a UAM corridor chain does
     * not satisfy. The simulator's loader rejects the old spelling outright.
     */
    public static final String DEFAULT_ROUTE_RELATION_TYPE = "air_route";

    /** Required route attributes (route_id). */
    public List<String> routeRequired() {
        return stringList(dig("routes", "required"));
    }

    /** One route attribute's full specification. */
    public AttributeSpec routeAttribute(String key) {
        return AttributeSpec.of(key, dig("routes", "attributes", key));
    }

    /** The relation gate the loader keys on ({@code type=air_route}). */
    public Map<String, String> routeDiscriminator() {
        return stringMap(dig("routes", "discriminator"));
    }

    /**
     * Just the gate VALUE, for authoring a route and for recognising one.
     * Falls back to {@link #DEFAULT_ROUTE_RELATION_TYPE} when the schema is
     * empty, so a gate never silently matches nothing.
     */
    public String routeRelationType() {
        String value = routeDiscriminator().get("type");
        return value == null || value.isBlank() ? DEFAULT_ROUTE_RELATION_TYPE : value;
    }

    /** The route record's one-paragraph description. */
    public String routeDescription() {
        Object value = dig("routes", "description");
        return value instanceof String ? (String) value : "";
    }

    public List<String> vehicleProfiles() {
        return stringList(dig("vehicle_profiles"));
    }

    public List<String> outputKinds() {
        return keys(dig("output_kinds"));
    }

    /** Extra attributes an output row of {@code kind} accepts, with defaults. */
    public Map<String, String> outputKindAttributes(String kind) {
        return stringMap(dig("output_kinds", kind, "attributes"));
    }

    // -----------------------------------------------------------------
    // Lookup helpers
    // -----------------------------------------------------------------

    private Object dig(String... path) {
        Object current = root;
        for (String key : path) {
            if (!(current instanceof Map)) {
                return null;
            }
            current = ((Map<?, ?>) current).get(key);
        }
        return current;
    }

    private static String specString(Object spec, String key) {
        if (spec instanceof Map) {
            Object value = ((Map<?, ?>) spec).get(key);
            if (value != null) {
                return scalarText(value);
            }
        }
        return "";
    }

    private static String scalarText(Object value) {
        if (value instanceof Double) {
            double number = (Double) value;
            if (number == Math.rint(number) && !Double.isInfinite(number)) {
                return String.valueOf((long) number);
            }
        }
        if (value instanceof Boolean) {
            return ((Boolean) value) ? "true" : "false";
        }
        return String.valueOf(value);
    }

    private static List<String> keys(Object value) {
        if (!(value instanceof Map)) {
            return List.of();
        }
        List<String> result = new ArrayList<>();
        for (Object key : ((Map<?, ?>) value).keySet()) {
            result.add(String.valueOf(key));
        }
        return Collections.unmodifiableList(result);
    }

    private static List<String> stringList(Object value) {
        if (!(value instanceof List)) {
            return List.of();
        }
        List<String> result = new ArrayList<>();
        for (Object item : (List<?>) value) {
            result.add(scalarText(item));
        }
        return Collections.unmodifiableList(result);
    }

    private static Map<String, String> stringMap(Object value) {
        Map<String, String> result = new LinkedHashMap<>();
        if (value instanceof Map) {
            for (Map.Entry<?, ?> entry : ((Map<?, ?>) value).entrySet()) {
                result.put(String.valueOf(entry.getKey()), scalarText(entry.getValue()));
            }
        }
        return result;
    }

    // -----------------------------------------------------------------
    // Minimal JSON reader (objects, arrays, strings, numbers, literals)
    // -----------------------------------------------------------------

    private static final class JsonReader {
        private final String text;
        private int index;

        JsonReader(String text) {
            this.text = text;
        }

        Object readValue() {
            skipWhitespace();
            if (index >= text.length()) {
                throw new IllegalStateException("unexpected end of JSON");
            }
            char c = text.charAt(index);
            switch (c) {
                case '{':
                    return readObject();
                case '[':
                    return readArray();
                case '"':
                    return readString();
                case 't':
                    expect("true");
                    return Boolean.TRUE;
                case 'f':
                    expect("false");
                    return Boolean.FALSE;
                case 'n':
                    expect("null");
                    return null;
                default:
                    return readNumber();
            }
        }

        private Map<String, Object> readObject() {
            Map<String, Object> map = new LinkedHashMap<>();
            index++; // '{'
            skipWhitespace();
            if (peek() == '}') {
                index++;
                return map;
            }
            while (true) {
                skipWhitespace();
                String key = readString();
                skipWhitespace();
                if (peek() != ':') {
                    throw new IllegalStateException("expected ':' at " + index);
                }
                index++;
                map.put(key, readValue());
                skipWhitespace();
                char c = peek();
                index++;
                if (c == '}') {
                    return map;
                }
                if (c != ',') {
                    throw new IllegalStateException("expected ',' or '}' at " + index);
                }
            }
        }

        private List<Object> readArray() {
            List<Object> list = new ArrayList<>();
            index++; // '['
            skipWhitespace();
            if (peek() == ']') {
                index++;
                return list;
            }
            while (true) {
                list.add(readValue());
                skipWhitespace();
                char c = peek();
                index++;
                if (c == ']') {
                    return list;
                }
                if (c != ',') {
                    throw new IllegalStateException("expected ',' or ']' at " + index);
                }
            }
        }

        private String readString() {
            if (peek() != '"') {
                throw new IllegalStateException("expected string at " + index);
            }
            index++;
            StringBuilder out = new StringBuilder();
            while (true) {
                char c = text.charAt(index++);
                if (c == '"') {
                    return out.toString();
                }
                if (c != '\\') {
                    out.append(c);
                    continue;
                }
                char escape = text.charAt(index++);
                switch (escape) {
                    case 'n': out.append('\n'); break;
                    case 't': out.append('\t'); break;
                    case 'r': out.append('\r'); break;
                    case 'b': out.append('\b'); break;
                    case 'f': out.append('\f'); break;
                    case 'u':
                        out.append((char) Integer.parseInt(text.substring(index, index + 4), 16));
                        index += 4;
                        break;
                    default: out.append(escape); break;
                }
            }
        }

        private Double readNumber() {
            int start = index;
            while (index < text.length() && "+-.eE0123456789".indexOf(text.charAt(index)) >= 0) {
                index++;
            }
            return Double.valueOf(text.substring(start, index));
        }

        private void expect(String literal) {
            if (!text.startsWith(literal, index)) {
                throw new IllegalStateException("expected " + literal + " at " + index);
            }
            index += literal.length();
        }

        private char peek() {
            return text.charAt(index);
        }

        private void skipWhitespace() {
            while (index < text.length() && Character.isWhitespace(text.charAt(index))) {
                index++;
            }
        }
    }
}
