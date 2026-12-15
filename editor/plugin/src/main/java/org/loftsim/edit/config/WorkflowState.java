package org.loftsim.edit.config;

import java.io.File;

import javax.xml.parsers.DocumentBuilderFactory;

import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.tools.Logging;

import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import org.loftsim.edit.bridge.LayerSnapshots;
import org.loftsim.edit.menu.actions.AutoSplitCorridorsAction;
import org.loftsim.edit.schema.CnsSiteTagSchema;
import org.loftsim.edit.schema.SemanticIds;

public class WorkflowState {
    public final File current;
    public final File scenario;
    public final int vertiports;
    public final int corridors;
    public final int routes;
    public final int taggedAirspace;
    public final int missingIds;
    public final int missingTypes;
    public final int complexCorridors;
    public final boolean hasOdDemand;
    public final boolean hasRouteDemand;
    public final boolean hasPreviewOrSmoothedNetwork;
    public final boolean simulationConfigExists;
    public final boolean simulationConfigReferencesDemand;
    public final boolean simulationConfigReady;
    public final File validationReport;
    public final boolean validationReportExists;
    public final File packageManifest;
    public final boolean packageManifestExists;

    private WorkflowState(
            File current,
            File scenario,
            int vertiports,
            int corridors,
            int routes,
            int taggedAirspace,
            int missingIds,
            int missingTypes,
            int complexCorridors,
            boolean hasOdDemand,
            boolean hasRouteDemand,
            boolean hasPreviewOrSmoothedNetwork,
            boolean simulationConfigExists,
            boolean simulationConfigReferencesDemand,
            boolean simulationConfigReady,
            File validationReport,
            boolean validationReportExists,
            File packageManifest,
            boolean packageManifestExists) {
        this.current = current;
        this.scenario = scenario;
        this.vertiports = vertiports;
        this.corridors = corridors;
        this.routes = routes;
        this.taggedAirspace = taggedAirspace;
        this.missingIds = missingIds;
        this.missingTypes = missingTypes;
        this.complexCorridors = complexCorridors;
        this.hasOdDemand = hasOdDemand;
        this.hasRouteDemand = hasRouteDemand;
        this.hasPreviewOrSmoothedNetwork = hasPreviewOrSmoothedNetwork;
        this.simulationConfigExists = simulationConfigExists;
        this.simulationConfigReferencesDemand = simulationConfigReferencesDemand;
        this.simulationConfigReady = simulationConfigReady;
        this.validationReport = validationReport;
        this.validationReportExists = validationReportExists;
        this.packageManifest = packageManifest;
        this.packageManifestExists = packageManifestExists;
    }

    public static WorkflowState from(File current, File scenario) {
        int vertiports = 0;
        int corridors = 0;
        int routes = 0;
        int taggedAirspace = 0;
        int missingIds = 0;
        int missingTypes = 0;
        int complexCorridors = 0;
        Layer layer = MainApplication.getLayerManager().getActiveLayer();
        if (layer instanceof OsmDataLayer osmLayer) {
            DataSet ds = osmLayer.getDataSet();
            try {
                for (Node node : ds.getNodes()) {
                    if (node.isDeleted()) {
                        continue;
                    }
                    boolean infrastructure = CnsSiteTagSchema.isInfrastructureCandidate(node);
                    boolean airspace = !infrastructure
                            && ("yes".equals(node.get("airspace")) || node.get("node_type") != null);
                    if (!airspace) {
                        continue;
                    }
                    taggedAirspace++;
                    if ("vertiport".equals(node.get("node_type"))) {
                        vertiports++;
                    }
                    if (isBlank(node.get("node_id"))) {
                        missingIds++;
                    }
                    if (isBlank(node.get("node_type"))) {
                        missingTypes++;
                    }
                }
            } catch (RuntimeException | AssertionError ex) {
                Logging.warn("Workflow checklist could not scan nodes: " + ex);
            }
            try {
                for (Way way : ds.getWays()) {
                    if (way.isDeleted()) {
                        continue;
                    }
                    boolean airspaceWay = SemanticIds.isAirspaceWay(way);
                    boolean airspace = "yes".equals(way.get("airspace")) || airspaceWay;
                    if (!airspace) {
                        continue;
                    }
                    taggedAirspace++;
                    if (airspaceWay) {
                        corridors++;
                    }
                    if (isBlank(way.get("corridor_id"))) {
                        missingIds++;
                    }
                }
            } catch (RuntimeException | AssertionError ex) {
                Logging.warn("Workflow checklist could not scan corridors: " + ex);
            }
            try {
                for (Relation relation : ds.getRelations()) {
                    if (relation.isDeleted()) {
                        continue;
                    }
                    boolean route = SemanticIds.isRouteRelation(relation);
                    if (route) {
                        routes++;
                        taggedAirspace++;
                        if (isBlank(relation.get("route_id"))) {
                            missingIds++;
                        }
                    }
                }
            } catch (RuntimeException | AssertionError ex) {
                Logging.warn("Workflow checklist could not scan routes: " + ex);
            }
            try {
                complexCorridors = AutoSplitCorridorsAction.countWaysRequiringSplit(ds);
            } catch (RuntimeException | AssertionError ex) {
                Logging.warn("Workflow checklist could not scan corridor topology: " + ex);
                complexCorridors = -1;
            }
        }
        boolean hasOdDemand = false;
        boolean hasRouteDemand = false;
        if (scenario != null) {
            File demand = new File(new File(scenario, "config"), "demand_config.xml");
            DemandState demandState = readDemandState(demand);
            hasOdDemand = demandState.hasOdDemand;
            hasRouteDemand = demandState.hasRouteDemand;
        }
        boolean hasPreviewOrSmoothedNetwork = false;
        boolean simulationConfigExists = false;
        boolean simulationConfigReferencesDemand = false;
        boolean simulationConfigReady = false;
        if (scenario != null) {
            hasPreviewOrSmoothedNetwork =
                    new File(new File(new File(scenario, "export"), "smoothing"), "smoothing_preview.osm").isFile()
                    || new File(new File(scenario, "network"), "airspace_network_smoothed.osm").isFile();
            File simConfig = new File(new File(scenario, "config"), "simulation_config.xml");
            simulationConfigExists = simConfig.isFile();
            simulationConfigReferencesDemand = simulationConfigExists && simulationConfigReferencesDemand(simConfig);
            simulationConfigReady =
                    simulationConfigExists
                    && simulationConfigReferencesDemand
                    && (hasOdDemand || hasRouteDemand);
        }
        File validationReport = current == null ? null : LayerSnapshots.validationReportPath(current);
        File packageManifest = scenario == null ? null : LayerSnapshots.latestPackageManifest(scenario);
        return new WorkflowState(
                current,
                scenario,
                vertiports,
                corridors,
                routes,
                taggedAirspace,
                missingIds,
                missingTypes,
                complexCorridors,
                hasOdDemand,
                hasRouteDemand,
                hasPreviewOrSmoothedNetwork,
                simulationConfigExists,
                simulationConfigReferencesDemand,
                simulationConfigReady,
                validationReport,
                validationReport != null && validationReport.isFile(),
                packageManifest,
                packageManifest != null && packageManifest.isFile());
    }

    public String summary() {
        if (current == null) {
            return "Workflow: open a project layer to begin.";
        }
        String project = scenario == null ? "(no project)" : scenario.getName();
        return "Workflow: " + project + " | vertiports=" + vertiports
                + ", corridors=" + corridors + ", routes=" + routes
                + ", demand=" + (hasOdDemand || hasRouteDemand);
    }

    public String simulationConfigMessage() {
        if (!(hasOdDemand || hasRouteDemand)) {
            return "Add demand flows first; demand_config.xml has no flows yet.";
        }
        if (!simulationConfigExists) {
            return "Write Simulation Config after demand is ready.";
        }
        if (!simulationConfigReferencesDemand) {
            return "simulation_config.xml exists, but does not reference demand_config.xml.";
        }
        return "Refresh after writing simulation_config.xml.";
    }

    public static boolean hasDemandStreams(File demand) {
        DemandState state = readDemandState(demand);
        return state.hasOdDemand || state.hasRouteDemand;
    }

    private static DemandState readDemandState(File demand) {
        if (demand == null || !demand.isFile()) {
            return new DemandState(false, false);
        }
        try {
            DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
            factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            Document document = factory.newDocumentBuilder().parse(demand);
            document.getDocumentElement().normalize();
            // Demand is ONE <flows> list; a flow is an OD flow when it
            // carries origin/destination and a route flow when it
            // REFERENCES a route by route_id. Older files used route=, so
            // the panel still accepts that spelling while new writes use
            // route_id.
            NodeList flows = document.getElementsByTagName("flow");
            boolean od = false;
            boolean route = false;
            for (int i = 0; i < flows.getLength(); i++) {
                if (!(flows.item(i) instanceof Element flow)) {
                    continue;
                }
                String routeRef = flow.getAttribute("route_id");
                if (routeRef == null || routeRef.isBlank()) {
                    routeRef = flow.getAttribute("route");
                }
                if (routeRef != null && !routeRef.isBlank()) {
                    route = true;
                } else if (!flow.getAttribute("origin").isBlank()) {
                    od = true;
                }
            }
            return new DemandState(od, route);
        } catch (Exception ex) {
            Logging.debug(ex);
            return new DemandState(false, false);
        }
    }

    /**
     * Whether simulation_config.xml points {@code input.demand_file} at a
     * demand config.
     *
     * <p>This read was broken from the day it was written: it took
     * {@code <demand_file>}'s element TEXT, and simulation_config.xml has
     * never carried the value there. It is the one OPTION-style document in
     * the workspace - LOFT-Sim's {@code .sumocfg} - so the value is in a
     * {@code value} attribute: {@code <input><demand_file
     * value="demand_config.xml"/></input>}. The consequence was silent, which
     * is why it survived: the panel simply always reported "does not
     * reference demand_config.xml", and that reads like a scenario the user
     * has not finished wiring up rather than like a bug.
     *
     * <p>The attribute-on-{@code <input>} shape is also accepted, because
     * an unmigrated workspace should get a truthful answer too.
     */
    private static boolean simulationConfigReferencesDemand(File simConfig) {
        try {
            DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
            factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
            Document document = factory.newDocumentBuilder().parse(simConfig);
            document.getDocumentElement().normalize();
            return referencesDemandConfig(simulationInputValue(document, "demand_file"));
        } catch (Exception ex) {
            Logging.debug(ex);
            return false;
        }
    }

    private static boolean referencesDemandConfig(String value) {
        return value != null && value.trim().endsWith("demand_config.xml");
    }

    /** One {@code input} option of a simulation config, in either shape. */
    private static String simulationInputValue(Document document, String key) {
        NodeList inputs = document.getElementsByTagName("input");
        for (int i = 0; i < inputs.getLength(); i++) {
            if (!(inputs.item(i) instanceof Element input)) {
                continue;
            }
            NodeList options = input.getElementsByTagName(key);
            for (int j = 0; j < options.getLength(); j++) {
                if (options.item(j) instanceof Element option) {
                    String value = option.getAttribute("value");
                    if (!value.isBlank()) {
                        return value;
                    }
                }
            }
            String attribute = input.getAttribute(key);
            if (!attribute.isBlank()) {
                return attribute;
            }
        }
        return "";
    }

    public static class DemandState {
        final boolean hasOdDemand;
        final boolean hasRouteDemand;

        DemandState(boolean hasOdDemand, boolean hasRouteDemand) {
            this.hasOdDemand = hasOdDemand;
            this.hasRouteDemand = hasRouteDemand;
        }
    }

    public String ok(boolean value) {
        return value ? "\u2713" : "\u25CB";
    }

    public String info(boolean value) {
        return value ? "\u2713" : "-";
    }

    public boolean fileExists(String relative) {
        return scenario != null && file(relative).isFile();
    }

    public String pathText(String relative) {
        if (scenario == null) {
            return "No project folder detected.";
        }
        File file = file(relative);
        return (file.isFile() ? "Found: " : "Missing: ") + file.getAbsolutePath();
    }

    private File file(String relative) {
        return new File(scenario, relative.replace("/", File.separator));
    }

    private static boolean isBlank(String value) {
        return value == null || value.isBlank();
    }
}
