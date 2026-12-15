package org.loftsim.edit.demand;

import java.io.File;
import java.util.AbstractMap;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

import javax.xml.parsers.DocumentBuilderFactory;

import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.tools.Logging;

import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

public class DemandEntry {
    public final String kind;
    public final String routeId;
    public final String origin;
    public final String destination;
    public final String streamId;
    public final String arrivalModel;
    public final String arrivalSource;
    public final String arrivalValue;
    public final String beginS;
    public final String endS;
    public final String vehicleType;
    public final String priorityClass;
    public final List<Map.Entry<String, String>> fields;
    /** Position of this flow among the document's {@code <flow>} rows;
     *  what Delete passes to the entry re-writers as the exclusion. */
    public final int flowIndex;

    public DemandEntry(String kind, String routeId, String origin, String destination,
            String streamId, String arrivalModel, String arrivalSource,
            String arrivalValue, String beginS, String endS, String vehicleType, String priorityClass,
            List<Map.Entry<String, String>> fields, int flowIndex) {
        this.kind = firstNonBlank(kind, "route");
        this.routeId = routeId;
        this.origin = origin;
        this.destination = destination;
        this.streamId = streamId;
        this.arrivalModel = arrivalModel;
        this.arrivalSource = arrivalSource;
        this.arrivalValue = arrivalValue;
        this.beginS = beginS;
        this.endS = endS;
        this.vehicleType = vehicleType;
        this.priorityClass = priorityClass;
        this.fields = List.copyOf(fields);
        this.flowIndex = flowIndex;
    }

    public static List<DemandEntry> readDemand(File demandFile) {
        List<DemandEntry> entries = new ArrayList<>();
        entries.addAll(readOdDemand(demandFile));
        entries.addAll(readRouteDemand(demandFile));
        return entries;
    }

    public static List<DemandEntry> readOdDemand(File demandFile) {
        List<DemandEntry> entries = new ArrayList<>();
        for (DemandEntry entry : readFlows(demandFile)) {
            if (!entry.isRouteDemand()) {
                entries.add(entry);
            }
        }
        return entries;
    }

    public static List<DemandEntry> readRouteDemand(File demandFile) {
        List<DemandEntry> entries = new ArrayList<>();
        for (DemandEntry entry : readFlows(demandFile)) {
            if (entry.isRouteDemand()) {
                entries.add(entry);
            }
        }
        return entries;
    }

    /** Read the single attribute-style {@code <flows>} list. A flow is a
     *  route flow when it references a route as {@code route=} and an OD
     *  flow when it carries origin + destination; it never carries both. */
    private static List<DemandEntry> readFlows(File demandFile) {
        List<DemandEntry> entries = new ArrayList<>();
        if (demandFile == null || !demandFile.isFile()) {
            return entries;
        }
        try {
            DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
            factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            Document document = factory.newDocumentBuilder().parse(demandFile);
            document.getDocumentElement().normalize();
            NodeList flows = document.getElementsByTagName("flow");
            for (int i = 0; i < flows.getLength(); i++) {
                if (!(flows.item(i) instanceof Element flow)) {
                    continue;
                }
                String routeId = firstNonBlank(attribute(flow, "route_id"), attribute(flow, "route"));
                String origin = attribute(flow, "origin");
                String destination = attribute(flow, "destination");
                if (routeId.isBlank() && (origin.isBlank() || destination.isBlank())) {
                    continue;
                }
                String[] demandValue = firstDemandValue(flow);
                entries.add(new DemandEntry(
                        routeId.isBlank() ? "od" : "route",
                        routeId,
                        origin,
                        destination,
                        attribute(flow, "flow_id"),
                        attribute(flow, "arrival_model"),
                        demandValue[0],
                        demandValue[1],
                        attribute(flow, "begin"),
                        attribute(flow, "end"),
                        attribute(flow, "vehicle_type"),
                        attribute(flow, "priority_class"),
                        readFields(flow),
                        i));
            }
        } catch (Exception ex) {
            Logging.warn("Could not read demand file " + demandFile + ": " + ex.getMessage());
        }
        return entries;
    }

    private static List<Map.Entry<String, String>> readFields(Element flow) {
        List<Map.Entry<String, String>> fields = new ArrayList<>();
        org.w3c.dom.NamedNodeMap attributes = flow.getAttributes();
        for (int i = 0; i < attributes.getLength(); i++) {
            org.w3c.dom.Node item = attributes.item(i);
            fields.add(new AbstractMap.SimpleImmutableEntry<>(
                    item.getNodeName(),
                    item.getNodeValue() == null ? "" : item.getNodeValue().trim()));
        }
        return fields;
    }

    private static String[] firstDemandValue(Element flow) {
        for (String key : DemandWriter.demandArrivalSourceOptions()) {
            String value = attribute(flow, key);
            if (!value.isBlank()) {
                return new String[] {key, value};
            }
        }
        return new String[] {"", ""};
    }

    private static String attribute(Element element, String key) {
        String value = element.getAttribute(key);
        return value == null ? "" : value.trim();
    }

    private static String firstNonBlank(String... values) {
        for (String value : values) {
            if (value != null && !value.isBlank()) {
                return value.trim();
            }
        }
        return "";
    }

    @Override
    public String toString() {
        // Design decision: the list entry is the flow IDENTITY and nothing
        // else - "(flow) <flow_id>". A route can host many flows, so
        // leading with the route it references was wrong, and the arrival/vehicle
        // attributes belong in the details view, not the list.
        return "(flow) " + (streamId.isBlank() ? "<unnamed>" : streamId);
    }

    public boolean isRouteDemand() {
        return "route".equalsIgnoreCase(kind) && !routeId.isBlank();
    }

    public String selectionKey() {
        if (!streamId.isBlank()) {
            return "flow:" + streamId;
        }
        return "od:" + origin + "->" + destination + ":" + streamId + ":" + arrivalSource + ":" + arrivalValue;
    }
}
