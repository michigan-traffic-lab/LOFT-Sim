package org.loftsim.edit.demand;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import javax.xml.parsers.DocumentBuilderFactory;

import org.openstreetmap.josm.tools.Logging;

import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import org.loftsim.edit.schema.AirspaceSchema;

/**
 * The write-demand entry grammar: the flow vocabulary from the generated schema, and the
 * readers that turn config/demand_config.xml back into {@code --od=} / {@code --route=} entries.
 */
public final class DemandWriter {
    private DemandWriter() {
    }

    public static final String[] DEMAND_VEHICLE_TYPE_OPTIONS = {"", "quadrotor", "fixed_wing", "hybrid"};

    /** The four arrival PROCESS models. There is no model named "period":
     *  period is a parameter key, and no word in the demand vocabulary does
     *  double duty. Evenly spaced arrivals are "uniform". */
    private static final String[] DEMAND_ARRIVAL_MODEL_OPTIONS =
            {"poisson", "uniform", "probability", "count"};

    /** The COMPLETE set of arrival-process parameters. Exactly one is
     *  authored per flow, and there are no synonym spellings. */
    private static final String[] DEMAND_ARRIVAL_SOURCE_OPTIONS = {
            "arrival_rate_per_hour",
            "arrival_rate",
            "period",
            "probability",
            "count"
    };

    /** Fallback flow vocabulary, used only when the generated airspace_schema.json
     *  cannot be read. The LIVE vocabulary is
     *  {@link #demandFlowVocabulary()}, which reads the generated flow record;
     *  keys carry no unit suffix, SI base units are implicit. */
    private static final String[] DEMAND_FLOW_OPTION_KEYS = {
            "flow_id",
            "arrival_model",
            "arrival_rate",
            "arrival_rate_per_hour",
            "period",
            "probability",
            "count",
            "begin",
            "end",
            "routing_mode",
            "route",
            "routes",
            "route_distribution",
            "vehicle_type",
            "priority_class",
            "priority_rank",
            "service_class"
    };

    public static final String[] DEMAND_PRIORITY_CLASS_OPTIONS = {"regular", "medical", "priority", "emergency"};

    private static final String[] DEMAND_ROUTING_MODE_OPTIONS = {"shortest_path", "route", "route_distribution"};

    /**
     * The complete {@code <flow>} attribute vocabulary, from the generated flow
     * record.
     *
     * <p>Every consumer of "what may a flow carry?" reads this: the demand
     * mirror's write-back, which rejects anything outside it, and the
     * write-demand entry builders. The record is emitted by generate_schema.py
     * from the simulator loader's own flow key sets, in the schema's order -
     * required, then the path one-of group's attributes, then the arrival one-of
     * group's parameters, then the optional attributes - so a simulator-side
     * vocabulary change propagates by regenerating the schema instead of by
     * editing a Java array.
     */
    public static List<String> demandFlowVocabulary() {
        AirspaceSchema schema = AirspaceSchema.load();
        List<String> keys = new ArrayList<>();
        for (List<String> table : List.of(
                schema.flowRequired(),
                schema.flowPathAttributes(),
                schema.arrivalParameters(),
                schema.flowOptional())) {
            for (String key : table) {
                if (!keys.contains(key)) {
                    keys.add(key);
                }
            }
        }
        return keys.isEmpty() ? List.of(DEMAND_FLOW_OPTION_KEYS) : keys;
    }

    /** Arrival models from the generated flow record, falling back to the
     *  local list when the schema is unreadable: the dialog must keep
     *  working, but the record is the source of truth. */
    public static String[] demandArrivalModelOptions() {
        List<String> values = AirspaceSchema.load().arrivalModels();
        return values.isEmpty() ? DEMAND_ARRIVAL_MODEL_OPTIONS : values.toArray(new String[0]);
    }

    /** Arrival parameters in the order of the record's arrival one-of group. */
    public static String[] demandArrivalSourceOptions() {
        AirspaceSchema schema = AirspaceSchema.load();
        List<String> keys = new ArrayList<>();
        for (List<String> choice : schema.flowOneOfChoices("arrival")) {
            keys.addAll(choice);
        }
        return keys.isEmpty() ? DEMAND_ARRIVAL_SOURCE_OPTIONS : keys.toArray(new String[0]);
    }

    /** routing_mode values from the flow record (an OD-flow refinement). */
    public static String[] demandRoutingModeOptions() {
        List<String> values =
                AirspaceSchema.load().flowAttribute("routing_mode").values;
        return values.isEmpty() ? DEMAND_ROUTING_MODE_OPTIONS : values.toArray(new String[0]);
    }

    /** One-line "choose one" banner for the flow dialogs, rendered from the
     *  record's machine-readable one-of groups. */
    public static String flowOneOfBanner() {
        AirspaceSchema schema = AirspaceSchema.load();
        StringBuilder text = new StringBuilder();
        for (String group : schema.flowOneOfGroups()) {
            List<String> rendered = new ArrayList<>();
            for (List<String> choice : schema.flowOneOfChoices(group)) {
                rendered.add(String.join(" + ", choice));
            }
            if (rendered.isEmpty()) {
                continue;
            }
            if (text.length() > 0) {
                text.append("      ");
            }
            text.append(group).append(": choose one of ")
                    .append(String.join("  /  ", rendered));
        }
        return text.toString();
    }

    /** Route flows as write-demand ``--route=`` entry strings, in flow
     *  order. ``excludeFlowIndex`` (a position in the document's flow
     *  list, or -1) is how Delete drops one flow while rewriting. */
    public static List<String> routeDemandEntries(File demand, int excludeFlowIndex) {
        List<String> entries = new ArrayList<>();
        if (demand == null || !demand.isFile()) {
            return entries;
        }
        try {
            DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
            factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            Document document = factory.newDocumentBuilder().parse(demand);
            document.getDocumentElement().normalize();
            NodeList flows = document.getElementsByTagName("flow");
            for (int i = 0; i < flows.getLength(); i++) {
                if (i == excludeFlowIndex || !(flows.item(i) instanceof Element flow)) {
                    continue;
                }
                String routeId = demandText(flow, "route");
                String rate = demandArrivalValue(flow);
                if (routeId.isBlank() || rate.isBlank()) {
                    continue;
                }
                List<String> pieces = demandOptions(flow, "route");
                entries.add(routeId + ":" + rate + (pieces.isEmpty() ? "" : "|" + String.join("|", pieces)));
            }
        } catch (Exception ex) {
            Logging.debug(ex);
        }
        return entries;
    }

    /** One flow's attribute map as a write-demand entry string, or null
     *  when no arrival parameter survives (a flow must keep exactly one).
     *  Only the canonical flow attributes are emitted: the writer's
     *  vocabulary is fixed, and this is the same round-trip rule the
     *  table dialogs apply. */
    public static String entryFromAttributes(Map<String, String> attributes) {
        String routeId = attributes.getOrDefault("route", "").trim();
        String origin = attributes.getOrDefault("origin", "").trim();
        String destination = attributes.getOrDefault("destination", "").trim();
        if (routeId.isBlank() && (origin.isBlank() || destination.isBlank())) {
            return null;
        }
        String rate = "";
        for (String source : demandArrivalSourceOptions()) {
            String value = attributes.getOrDefault(source, "").trim();
            if (!value.isBlank()) {
                rate = value;
                break;
            }
        }
        if (rate.isBlank()) {
            return null;
        }
        String base = routeId.isBlank()
                ? origin + "->" + destination + ":" + rate
                : routeId + ":" + rate;
        List<String> pieces = new ArrayList<>();
        for (String key : demandFlowVocabulary()) {
            if ("route".equals(key) && !routeId.isBlank()) {
                continue;  // already in the base
            }
            String value = attributes.getOrDefault(key, "").trim();
            if (!value.isBlank()) {
                pieces.add(key + "=" + value);
            }
        }
        return base + (pieces.isEmpty() ? "" : "|" + String.join("|", pieces));
    }

    /** OD flows as write-demand ``--od=`` entry strings; see
     *  {@link #routeDemandEntries(File, int)}. */
    public static List<String> odDemandEntries(File demand, int excludeFlowIndex) {
        List<String> entries = new ArrayList<>();
        if (demand == null || !demand.isFile()) {
            return entries;
        }
        try {
            DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
            factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            Document document = factory.newDocumentBuilder().parse(demand);
            document.getDocumentElement().normalize();
            NodeList flows = document.getElementsByTagName("flow");
            for (int i = 0; i < flows.getLength(); i++) {
                if (i == excludeFlowIndex || !(flows.item(i) instanceof Element flow)) {
                    continue;
                }
                if (!demandText(flow, "route").isBlank()) {
                    continue;  // a route flow, preserved by the other reader
                }
                String origin = demandText(flow, "origin");
                String destination = demandText(flow, "destination");
                String rate = demandArrivalValue(flow);
                if (origin.isBlank() || destination.isBlank() || rate.isBlank()) {
                    continue;
                }
                List<String> pieces = demandOptions(flow);
                entries.add(origin + "->" + destination + ":" + rate
                        + (pieces.isEmpty() ? "" : "|" + String.join("|", pieces)));
            }
        } catch (Exception ex) {
            Logging.debug(ex);
        }
        return entries;
    }

    private static String demandArrivalValue(Element parent) {
        for (String source : demandArrivalSourceOptions()) {
            String value = demandText(parent, source);
            if (!value.isBlank()) {
                return value;
            }
        }
        return "";
    }

    /** Re-emit every canonical flow attribute except the ones the entry
     *  grammar already carries, so a round-trip through the dialog never
     *  loses an authored value (this is what dropped service_class). */
    private static List<String> demandOptions(Element parent, String... skip) {
        Set<String> skipped = new HashSet<>(Arrays.asList(skip));
        skipped.add("origin");
        skipped.add("destination");
        List<String> pieces = new ArrayList<>();
        for (String key : demandFlowVocabulary()) {
            if (skipped.contains(key)) {
                continue;
            }
            String value = demandText(parent, key);
            if (!value.isBlank()) {
                pieces.add(key + "=" + value);
            }
        }
        return pieces;
    }

    /** One flow value: attribute first, legacy child text second, so an
     *  un-migrated workspace still opens. */
    private static String demandText(Element parent, String key) {
        return demandText(parent, key, "");
    }

    private static String demandText(Element parent, String key, String fallback) {
        String attribute = parent.getAttribute(key);
        if (attribute != null && !attribute.isBlank()) {
            return attribute.trim();
        }
        NodeList matches = parent.getElementsByTagName(key);
        if (matches.getLength() == 0) {
            return fallback == null ? "" : fallback;
        }
        String text = matches.item(0).getTextContent();
        return text == null || text.isBlank() ? (fallback == null ? "" : fallback) : text.trim();
    }
}
