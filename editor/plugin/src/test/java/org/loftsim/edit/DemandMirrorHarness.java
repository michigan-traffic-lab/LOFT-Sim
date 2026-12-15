package org.loftsim.edit;

import java.io.File;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.RelationMember;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.data.osm.visitor.BoundingXYVisitor;
import org.openstreetmap.josm.data.projection.ProjectionRegistry;
import org.openstreetmap.josm.data.projection.Projections;
import org.openstreetmap.josm.data.validation.OsmValidator;
import org.openstreetmap.josm.data.validation.Test;
import org.openstreetmap.josm.data.validation.TestError;
import org.openstreetmap.josm.data.validation.tests.RelationChecker;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPreset;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresetReader;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresets;
import org.openstreetmap.josm.spi.preferences.Config;
import org.openstreetmap.josm.spi.preferences.MemoryPreferences;

import org.loftsim.edit.demand.DemandMirrorLayer;
import org.loftsim.edit.schema.AirspaceSchema;
import org.loftsim.edit.validation.LoftValidationTest;

/** Runtime proof that the demand mirror layer can never be persisted. */
public final class DemandMirrorHarness {

    private static int failures;

    private static void check(String what, boolean ok) {
        System.out.println((ok ? "PASS " : "FAIL ") + what);
        if (!ok) {
            failures++;
        }
    }

    public static void main(String[] args) throws Exception {
        Config.setPreferencesInstance(new MemoryPreferences());
        HarnessPaths.configurePreferences();
        File tmp = new File(System.getProperty("java.io.tmpdir"), "loft-mirror-harness");
        tmp.mkdirs();
        Config.setBaseDirectoriesProvider(new org.openstreetmap.josm.spi.preferences.IBaseDirectories() {
            @Override
            public File getPreferencesDirectory(boolean createIfMissing) {
                return tmp;
            }

            @Override
            public File getUserDataDirectory(boolean createIfMissing) {
                return tmp;
            }

            @Override
            public File getCacheDirectory(boolean createIfMissing) {
                return tmp;
            }
        });

        // Several core validator tests read Config.getUrls() while
        // initializing; without it they abort and would not be measured below.
        Config.setUrlsProvider(org.openstreetmap.josm.data.preferences.JosmUrls.getInstance());

        DemandMirrorLayer mirror = new DemandMirrorLayer();

        // Every save/upload gate is closed.
        check("not savable (also keeps it out of AutosaveTask.layerAdded)", !mirror.isSavable());
        check("does not require saving to file", !mirror.requiresSaveToFile());
        check("does not require uploading", !mirror.requiresUploadToServer());
        check("not uploadable", !mirror.isUploadable());
        check("not downloadable", !mirror.isDownloadable());
        check("upload discouraged", mirror.isUploadDiscouraged());
        check("autosave is a no-op", !mirror.autosave(new File("should-never-be-written.osm")));

        // It cannot be merged into the network layer, which is the other way
        // flow tags could reach airspace_network.osm.
        OsmDataLayer network = new OsmDataLayer(new DataSet(), "network", new File("airspace_network.osm"));
        // JOSM's getPossibleMergeTargets requires MUTUAL mergability
        // (target.isMergable(source) && source.isMergable(target)), so one
        // false side is enough to keep the mirror out of the merge UI in both
        // directions.
        check("not mergable into the network layer", !mirror.isMergable(network));
        check("mutual gate closed: mirror can never be a merge source",
                !(network.isMergable(mirror) && mirror.isMergable(network)));
        check("mutual gate closed: mirror can never be a merge target",
                !(mirror.isMergable(network) && network.isMergable(mirror)));

        // And it refuses to be bound to a file at all, so no exporter has a
        // target - not even if something calls setAssociatedFile.
        check("no associated file", mirror.getAssociatedFile() == null);
        mirror.setAssociatedFile(new File("airspace_network.osm"));
        check("setAssociatedFile is refused", mirror.getAssociatedFile() == null);

        // Sanity: the control layer DOES allow all of this, so the checks above
        // are testing the overrides and not a JOSM default.
        check("control: a normal OsmDataLayer IS savable", network.isSavable());
        check("control: a normal OsmDataLayer accepts a file",
                network.getAssociatedFile() != null);

        // Flow objects: nodes carrying the flow's attributes as tags.
        DataSet ds = mirror.getDataSet();
        Node flow = flowNode(SAMPLE_DEMO_FLOW);
        ds.addPrimitive(flow);
        check("mirror holds the flow", ds.getNodes().size() == 1);
        check("its tags ARE the flow attributes",
                flow.getKeys().keySet().equals(SAMPLE_DEMO_FLOW.keySet()));
        check("no marker tag pollutes the Tags panel", flow.get("type") == null);
        check("no ways and no relations, so nothing has geometry to draw",
                ds.getWays().isEmpty() && ds.getRelations().isEmpty());
        check("selection works, which is what drives Tags/Memberships",
                selectAndCheck(ds, flow));
        // getSelected() - not getAllSelected() - is what the Tags panel reads
        // through OsmDataManager.getInProgressSelection, and it filters by
        // isSelectable(). This is why the "hide it from the validator" flags
        // (deleted, incomplete, disabled) are all unusable here.
        check("the flow is SELECTABLE, which getSelected() requires",
                flow.isSelectable() && ds.getSelected().size() == 1);
        check("the layer draws nothing anyway: no bounding box to zoom to",
                emptyBoundingBox(mirror));

        // The point of the node shape: JOSM's OWN tests have nothing STRUCTURAL
        // to say about it. That was literally "no findings at all" until the
        // simulator renamed a flow's path reference from route_id to route,
        // which collides with OSM's PUBLIC `route` key - MapCSS rule 3000 says
        // route belongs on a relation.
        //
        // MEASURED, not asserted away. This harness exists because how much
        // JOSM's own tests have to say about the mirror is a measurement, so
        // the measurement is updated and its cause named: the one finding the
        // node shape now draws comes from that key and nothing else. The
        // sibling collision it used to be grouped with - the "Relation type is
        // unknown" findings on the route RELATION - has since been decided and
        // fixed, and is measured by checkRouteRelationIsRecognised() below.
        //
        // The findings are NAMED in the message, the way the relation control
        // below already names them: a bare "draws no findings" failure said
        // nothing about which tag JOSM objected to.
        OsmValidator.initializeTests();
        List<String> nodeNoise = coreFindings(ds);
        check("a NODE mirror draws no STRUCTURAL findings from JOSM's own tests "
                        + nodeNoise,
                nodeNoise.stream().allMatch(finding -> finding.contains("route=")));
        check("...and the only finding it does draw is the public-route-key "
                        + "collision, which is owner-pending " + nodeNoise,
                nodeNoise.size() == 1 && nodeNoise.get(0).contains("Should be used in a relation"));
        // The control: the relation shape this replaced does draw findings, so
        // the check above is measuring the shape and not an empty test list.
        DataSet asRelation = new DataSet();
        Relation relationFlow = new Relation();
        SAMPLE_DEMO_FLOW.forEach(relationFlow::put);
        asRelation.addPrimitive(relationFlow);
        List<String> relationNoise = coreFindings(asRelation);
        check("control: a RELATION mirror does draw findings (" + relationNoise + ")",
                !relationNoise.isEmpty());

        checkRouteRelationIsRecognised();

        System.out.println(failures == 0 ? "ALL PASS" : (failures + " FAILURES"));
        System.exit(failures == 0 ? 0 : 1);
    }

    /**
     * THE OWNER'S "Relation type is unknown (6)" FINDING, measured.
     *
     * <p>The owner's screenshot showed six of them, one per route relation.
     * Two different JOSM rules were involved and only one of them was about the
     * gate's spelling:
     *
     * <ul>
     * <li>{@code data/validator/relation.mapcss}, selector
     *     {@code relation[type=route][!route]}, group "missing tag". This one
     *     went away when the simulator renamed the gate to
     *     {@code type=air_route}, because the selector names the dead value.</li>
     * <li>{@code RelationChecker}'s {@code RELATION_UNKNOWN}. This one did NOT.
     *     {@code initializePresets()} keeps only presets whose data contains a
     *     {@code Roles} item, {@code buildAllRoles()} matches those presets'
     *     keyed items against the relation's tags, and an empty role map IS the
     *     finding. It never inspects the {@code type} value, so no spelling of
     *     the discriminator could have silenced it - and the repo had no
     *     {@code <roles>} block anywhere, so the map was always empty.</li>
     * </ul>
     *
     * <p>So the Route preset now carries a {@code <roles>} block, and this is
     * where that is PROVEN rather than assumed. Note the negative control: the
     * same relation measured before the preset is registered still draws the
     * finding, which is what makes the "after" reading attributable to the
     * preset and not to a headless validator with nothing to say.
     *
     * <p>Presets are empty in a headless JOSM (measured: zero), so ours is the
     * only one loaded here. That is the point - the finding cannot be silenced
     * by some unrelated upstream preset happening to match.
     */
    private static void checkRouteRelationIsRecognised() throws Exception {
        DataSet ds = new DataSet();
        Node a = new Node(new LatLon(42.30, -83.70));
        Node b = new Node(new LatLon(42.31, -83.71));
        ds.addPrimitive(a);
        ds.addPrimitive(b);
        Way corridor = new Way();
        corridor.addNode(a);
        corridor.addNode(b);
        corridor.put("way_type", "corridor");
        corridor.put("corridor_id", "c001");
        ds.addPrimitive(corridor);
        Relation route = new Relation();
        // The gate value comes from the generated schema, not from a literal:
        // the harness runs with the repo root as its working directory, and
        // HarnessPaths.configurePreferences pointed the plugin at the schema.
        File ideRoot = HarnessPaths.repoRoot();
        route.put("type", AirspaceSchema.load().routeRelationType());
        route.put("route_id", "r001");
        // Exactly how CreateRouteAction adds them: no role. This is why the
        // preset's role key must be empty.
        route.addMember(new RelationMember("", corridor));
        ds.addPrimitive(route);

        // CrossingWays and friends project node coordinates, so the validator
        // needs a projection before a data set with WAYS can be visited. The
        // flow mirror above got away without one because it holds only a node.
        ProjectionRegistry.setProjection(Projections.getProjectionByCode("EPSG:3857"));

        check("control: no preset is registered in a headless JOSM, so the "
                        + "reading below is ours alone (" + TaggingPresets
                        .getTaggingPresets().size() + ")",
                TaggingPresets.getTaggingPresets().isEmpty());

        RelationChecker.initializePresets();
        List<String> before = coreFindings(ds);
        check("NEGATIVE CONTROL: without our preset the route relation DOES "
                        + "draw RELATION_UNKNOWN, whatever the type value is "
                        + before,
                before.stream().anyMatch(
                        finding -> finding.contains("/" + RelationChecker.RELATION_UNKNOWN + " ")));

        Collection<TaggingPreset> ours = TaggingPresetReader.readAll(
                new File(ideRoot, "josm/presets/loft_airspace_presets.xml").toString(),
                false);
        check("the shipped preset file parses (" + ours.size() + " presets)",
                !ours.isEmpty());
        TaggingPresets.addTaggingPresets(ours);
        RelationChecker.initializePresets();

        // getRawName() is group-qualified ("Demand/Route"), so this matches the
        // leaf rather than pinning the menu group it happens to sit under.
        check("our Route preset MATCHES the route relation, which is what "
                        + "buildAllRoles() needs",
                TaggingPresets.getMatchingPresets(route).stream().anyMatch(
                        preset -> preset.getRawName() != null
                                && preset.getRawName().endsWith("Route")));

        List<String> after = coreFindings(ds);
        check("THE OWNER'S FINDING IS GONE: RELATION_UNKNOWN no longer fires "
                        + "on a route relation " + after,
                after.stream().noneMatch(
                        finding -> finding.contains("/" + RelationChecker.RELATION_UNKNOWN + " ")));
        // The <roles> block buys the fix, and an empty role key is what keeps
        // it from costing a ROLE_EMPTY finding per member instead. Measured
        // with a named role, the same relation draws ROLE_EMPTY and a role
        // count finding, so this assertion is load-bearing, not belt-and-braces.
        check("...and it costs no ROLE_EMPTY in exchange, because the role key "
                        + "is empty like the members " + after,
                after.stream().noneMatch(
                        finding -> finding.contains("/" + RelationChecker.ROLE_EMPTY + " ")));
        check("so a route relation draws NO findings from JOSM's own tests "
                        + after,
                after.isEmpty());
    }

    /** One real sample_demo flow, tag for tag. */
    private static final Map<String, String> SAMPLE_DEMO_FLOW = new LinkedHashMap<>();

    static {
        // Identity leads the row, and the path is a REFERENCE to the route.
        SAMPLE_DEMO_FLOW.put("flow_id", "medical_outbound");
        SAMPLE_DEMO_FLOW.put("route", "route_medical_um_to_ncrc");
        SAMPLE_DEMO_FLOW.put("arrival_model", "poisson");
        SAMPLE_DEMO_FLOW.put("arrival_rate_per_hour", "24");
        SAMPLE_DEMO_FLOW.put("begin", "0");
        SAMPLE_DEMO_FLOW.put("vehicle_type", "hybrid");
        SAMPLE_DEMO_FLOW.put("priority_class", "medical");
        SAMPLE_DEMO_FLOW.put("priority_rank", "10");
        SAMPLE_DEMO_FLOW.put("service_class", "medical_delivery");
    }

    private static Node flowNode(Map<String, String> flow) {
        Node node = new Node(new LatLon(42.3, -83.7));
        flow.forEach(node::put);
        return node;
    }

    /** Every finding JOSM's OWN enabled tests raise about a data set. */
    private static List<String> coreFindings(DataSet ds) {
        List<String> found = new ArrayList<>();
        Collection<OsmPrimitive> all = ds.allNonDeletedPrimitives();
        for (Test test : OsmValidator.getEnabledTests(false)) {
            if (test instanceof LoftValidationTest) {
                continue;
            }
            try {
                test.initialize();
            } catch (Exception ex) {
                // ApiCapabilitiesTest wants the network; irrelevant offline.
                continue;
            }
            test.startTest(null);
            test.visit(all);
            test.endTest();
            for (TestError error : test.getErrors()) {
                found.add(test.getClass().getSimpleName() + "/" + error.getCode()
                        + " " + error.getMessage());
            }
            test.clear();
        }
        return found;
    }

    private static boolean emptyBoundingBox(DemandMirrorLayer mirror) {
        BoundingXYVisitor visitor = new BoundingXYVisitor();
        mirror.visitBoundingBox(visitor);
        return visitor.getBounds() == null;
    }

    private static boolean selectAndCheck(DataSet ds, Node flow) {
        ds.setSelected(flow);
        return ds.getAllSelected().equals(List.of(flow).stream().collect(
                java.util.stream.Collectors.toSet()));
    }
}
