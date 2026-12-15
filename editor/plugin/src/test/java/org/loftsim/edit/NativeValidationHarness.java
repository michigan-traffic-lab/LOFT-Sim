package org.loftsim.edit;

import java.io.File;
import java.io.IOException;
import java.io.PrintWriter;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.function.Supplier;

import org.openstreetmap.josm.actions.ExpertToggleAction;
import org.openstreetmap.josm.command.Command;
import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.Relation;
import org.openstreetmap.josm.data.osm.Way;
import org.openstreetmap.josm.data.validation.OsmValidator;
import org.openstreetmap.josm.data.validation.Severity;
import org.openstreetmap.josm.data.validation.Test;
import org.openstreetmap.josm.data.validation.TestError;
import org.openstreetmap.josm.gui.IconToggleButton;
import org.openstreetmap.josm.gui.MainApplication;
import org.openstreetmap.josm.gui.layer.Layer;
import org.openstreetmap.josm.gui.layer.MainLayerManager;
import org.openstreetmap.josm.gui.layer.OsmDataLayer;
import org.openstreetmap.josm.gui.progress.NullProgressMonitor;
import org.openstreetmap.josm.spi.preferences.Config;
import org.openstreetmap.josm.spi.preferences.IBaseDirectories;

import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.demand.DemandEntry;
import org.loftsim.edit.demand.DemandMirrorLayer;
import org.loftsim.edit.demand.DemandMirrorService;
import org.loftsim.edit.menu.Menus;
import org.loftsim.edit.menu.SidebarButtons;
import org.loftsim.edit.menu.actions.RunValidationAction;
import org.loftsim.edit.panels.SchemaView;
import org.loftsim.edit.schema.AirspaceSchema;
import org.loftsim.edit.schema.SemanticIds;
import org.loftsim.edit.schema.TagSynchronizers;
import org.loftsim.edit.validation.FindingFixes;
import org.loftsim.edit.validation.LoftValidationTest;
import org.loftsim.edit.validation.MessageEntry;
import org.loftsim.edit.validation.ValidatorDialogIntegration;

/** Runtime proof that LOFT findings can be shown in JOSM's validator UI. Prints PASS/FAIL lines. */
public final class NativeValidationHarness {

    /**
     * The route relation's gate value, read from the generated schema rather
     * than typed here. The harness runs with the repo root as its working
     * directory; see {@link HarnessPaths#schemaFile()}.
     */
    static final String ROUTE_RELATION_TYPE =
            AirspaceSchema.load(HarnessPaths.schemaFile()).routeRelationType();

    private static int failures;

    private static void check(String what, boolean ok) {
        System.out.println((ok ? "PASS " : "FAIL ") + what);
        if (!ok) {
            failures++;
        }
    }

    public static void main(String[] args) {
        try {
            run();
        } catch (Exception | Error ex) {
            check("the harness itself ran to the end: " + ex, false);
            ex.printStackTrace(System.out);
        }
        System.out.println(failures == 0 ? "ALL PASS" : (failures + " FAILURES"));
        // Explicit: the AWT event thread this harness starts is not a daemon, so
        // returning from main would hang instead of reporting.
        System.exit(failures == 0 ? 0 : 1);
    }

    private static void run() throws Exception {
        Config.setPreferencesInstance(
                new org.openstreetmap.josm.spi.preferences.MemoryPreferences());
        HarnessPaths.configurePreferences();
        Config.setUrlsProvider(org.openstreetmap.josm.data.preferences.JosmUrls.getInstance());
        org.openstreetmap.josm.tools.HttpClient.setFactory(
                (url, method) -> new org.openstreetmap.josm.tools.Http1Client(url, method));
        // 1. Native registration through the documented plugin API.
        OsmValidator.addTest(LoftValidationTest.class);
        Test registered = OsmValidator.getTest(LoftValidationTest.class);
        check("OsmValidator.addTest registered LoftValidationTest", registered instanceof LoftValidationTest);
        check("registered test is enabled by default", registered != null && registered.enabled);
        check("registered test is in getEnabledTests", OsmValidator.getEnabledTests(false).contains(registered));
        check("test has a name for the preferences list",
                registered != null && registered.getName() != null && !registered.getName().isEmpty());

        // 2. Severity mapping.
        check("error -> ERROR", LoftValidationTest.severityOf("error") == Severity.ERROR);
        check("warning -> WARNING", LoftValidationTest.severityOf("warning") == Severity.WARNING);
        check("info -> OTHER", LoftValidationTest.severityOf("info") == Severity.OTHER);
        check("unknown -> OTHER", LoftValidationTest.severityOf("banana") == Severity.OTHER);

        // 2b. The soft-family guard. A LOFT-V-S* finding is a judgement, and
        //     Severity.ERROR in this window means "this will not work". Even if
        //     a soft check were ever emitted at level error, it must not say
        //     that. The controls: a hard check at error still IS an error, and
        //     the guard does not touch warning or info.
        check("a hard check at error stays ERROR",
                LoftValidationTest.severityOf("error", "LOFT-V-H32") == Severity.ERROR);
        check("a SOFT check at error is clamped to WARNING",
                LoftValidationTest.severityOf("error", "LOFT-V-S08") == Severity.WARNING);
        check("...lowercase soft family too",
                LoftValidationTest.severityOf("error", "LOFT-V-s08") == Severity.WARNING);
        check("the guard leaves warning alone",
                LoftValidationTest.severityOf("warning", "LOFT-V-S08") == Severity.WARNING);
        check("the guard leaves info alone",
                LoftValidationTest.severityOf("info", "LOFT-V-S33") == Severity.OTHER);
        check("an unparsable id is treated as hard, so nothing is downgraded blind",
                LoftValidationTest.severityOf("error", "") == Severity.ERROR);

        // 3. Check-id parsing and stable codes.
        String[] split = LoftValidationTest.splitCheckId("LOFT-V-H01 required attribute missing");
        check("check id split", "LOFT-V-H01".equals(split[0]) && "required attribute missing".equals(split[1]));
        check("code is stable per check", LoftValidationTest.codeOf("LOFT-V-H01") == 3801);
        check("soft checks get their own band", LoftValidationTest.codeOf("LOFT-V-S12") == 3912);
        check("unparsable check id falls back",
                LoftValidationTest.codeOf("") == LoftValidationTest.CODE_UNCLASSIFIED);

        // 3b. The route gate's named fallback (used when the schema JSON cannot
        //     be read) is the generated schema's discriminator. Read raw, not
        //     through routeRelationType(), which would return the fallback itself
        //     on an empty schema and so vouch for it.
        String generatedRouteType = AirspaceSchema.load(HarnessPaths.schemaFile())
                .routeDiscriminator().get("type");
        check("DEFAULT_ROUTE_RELATION_TYPE equals the generated schema's route discriminator: "
                        + generatedRouteType,
                AirspaceSchema.DEFAULT_ROUTE_RELATION_TYPE.equals(generatedRouteType));

        // 4. A layer with an id-less corridor: mint_ids resolves to a real
        //    command over real primitives, and JOSM can fix it.
        DataSet ds = new DataSet();
        Node a = new Node(new LatLon(42.0, -83.0));
        Node b = new Node(new LatLon(42.001, -83.001));
        ds.addPrimitive(a);
        ds.addPrimitive(b);
        Way way = new Way();
        way.addNode(a);
        way.addNode(b);
        way.put("way_type", "corridor");
        ds.addPrimitive(way);
        Relation route = new Relation();
        route.put("type", ROUTE_RELATION_TYPE);
        ds.addPrimitive(route);

        List<OsmPrimitive> targets = new ArrayList<>();
        MessageEntry missing = new MessageEntry(
                "error", "network", "LOFT-V-H01 required attributes missing", "mint_ids");
        check("mint_ids finding is marked fixable by the parser", missing.hasFix());
        Supplier<Command> fix = FindingFixes.findingFix(ds, missing, targets);
        check("mint_ids yields a fix supplier", fix != null);
        check("mint_ids reports its targets so the error can carry primitives", !targets.isEmpty());
        Command command = fix == null ? null : fix.get();
        check("mint_ids supplier produces a Command", command != null);
        if (command != null) {
            command.executeCommand();
        }
        check("corridor_id minted", way.get("corridor_id") != null && !way.get("corridor_id").isEmpty());
        check("node_id minted", a.get("node_id") != null && !a.get("node_id").isEmpty());
        check("route_id minted", route.get("route_id") != null && !route.get("route_id").isEmpty());

        Relation presetRoute = new Relation();
        presetRoute.put("type", ROUTE_RELATION_TYPE);
        ds.addPrimitive(presetRoute);
        List<Command> routeIdCommands = TagSynchronizers.routeIdCommands(presetRoute);
        check("Route preset relation produces a route_id command", routeIdCommands.size() == 1);
        routeIdCommands.get(0).executeCommand();
        check("Route preset relation receives route_id",
                presetRoute.get("route_id") != null && presetRoute.get("route_id").startsWith("r"));
        Relation duplicateAutoRoute = new Relation();
        duplicateAutoRoute.put("type", ROUTE_RELATION_TYPE);
        duplicateAutoRoute.put("route_id", route.get("route_id"));
        ds.addPrimitive(duplicateAutoRoute);
        List<Command> routeNormalizationCommands =
                TagSynchronizers.routeIdNormalizationCommands(ds);
        check("duplicate auto route_id produces one normalization command",
                routeNormalizationCommands.size() == 1);
        routeNormalizationCommands.get(0).executeCommand();
        check("duplicate auto route_id is moved to a unique id",
                !route.get("route_id").equals(duplicateAutoRoute.get("route_id"))
                        && duplicateAutoRoute.get("route_id").startsWith("r"));

        // Ids are global across kinds: an auto route_id equal to a corridor_id is
        // a duplicate too, and the demand editor refuses to open on one, so the
        // normalization must move the route rather than keep it.
        DataSet crossKind = new DataSet();
        Node crossA = new Node(new LatLon(42.0, -83.0));
        Node crossB = new Node(new LatLon(42.001, -83.001));
        crossKind.addPrimitive(crossA);
        crossKind.addPrimitive(crossB);
        Way crossCorridor = new Way();
        crossCorridor.addNode(crossA);
        crossCorridor.addNode(crossB);
        crossCorridor.put("way_type", "corridor");
        crossCorridor.put("corridor_id", "r3");
        crossKind.addPrimitive(crossCorridor);
        Relation crossRoute = new Relation();
        crossRoute.put("type", ROUTE_RELATION_TYPE);
        crossRoute.put("route_id", "r3");
        crossKind.addPrimitive(crossRoute);
        List<Command> crossKindCommands = TagSynchronizers.routeIdNormalizationCommands(crossKind);
        check("auto route_id colliding with a corridor_id produces one normalization command",
                crossKindCommands.size() == 1);
        if (crossKindCommands.size() == 1) {
            crossKindCommands.get(0).executeCommand();
        }
        String movedRouteId = crossRoute.get("route_id");
        check("...the route moves to a free id and the corridor keeps r3",
                "r3".equals(crossCorridor.get("corridor_id"))
                        && movedRouteId != null && movedRouteId.startsWith("r")
                        && SemanticIds.semanticIdMatches(crossKind, null, movedRouteId).size() == 1);

        // 5. remove_tag on a named object.
        way.put("corridor_id", "c1");
        way.put("nominal_speed", "15");
        MessageEntry restated = new MessageEntry(
                "info", "corridor_id:c1", "LOFT-V-H09 restates a simulator default",
                "remove_tag:nominal_speed");
        List<OsmPrimitive> found = FindingFixes.findingPrimitives(ds, restated);
        check("remove_tag finding resolves its object", found.size() == 1 && found.contains(way));
        Supplier<Command> removeFix = FindingFixes.findingFix(ds, restated, new ArrayList<>());
        check("remove_tag yields a fix supplier", removeFix != null);
        Command removeCommand = removeFix == null ? null : removeFix.get();
        check("remove_tag supplier produces a Command", removeCommand != null);
        if (removeCommand != null) {
            removeCommand.executeCommand();
        }
        check("restated default removed", way.get("nominal_speed") == null);

        // 5a. A finding about a PAIR names both objects, comma-separated:
        //     LOFT-V-H34 reports two corridors whose buffers overlap as
        //     "corridor_id:a,corridor_id:b". The single-token parser returns null
        //     for a list, so such a row used to resolve to no object at all:
        //     clicking it selected nothing and zoomed nowhere.
        DataSet pairs = new DataSet();
        Way pairFirst = corridorWay(pairs, "cA", 42.0);
        Way pairSecond = corridorWay(pairs, "cB", 42.01);
        MessageEntry pair = new MessageEntry("warning", "corridor_id:cA,corridor_id:cB",
                "LOFT-V-H34 corridor geofencing buffers overlap at insufficient vertical separation");
        check("a pair finding resolves BOTH corridors, in the validator's order",
                FindingFixes.findingPrimitives(pairs, pair).equals(List.of(pairFirst, pairSecond)));
        check("...and its single-object fields stay empty, as they always were for a list",
                pair.idTag == null && pair.semanticId == null && pair.references.size() == 2);
        MessageEntry single = new MessageEntry("warning", "corridor_id:cB",
                "LOFT-V-H13 nominal_speed must be positive");
        check("a single-object finding resolves exactly as before",
                "corridor_id".equals(single.idTag) && "cB".equals(single.semanticId)
                        && FindingFixes.findingPrimitives(pairs, single).equals(List.of(pairSecond)));
        MessageEntry halfPlaceholder = new MessageEntry("warning",
                "corridor_id:cA,corridor_id:<missing-corridor-id-4>", "LOFT-V-H34 ...");
        check("a pair with a placeholder half resolves the one corridor that has an id",
                FindingFixes.findingPrimitives(pairs, halfPlaceholder).equals(List.of(pairFirst)));
        MessageEntry commaInId = new MessageEntry("warning", "corridor_id:cA,cB", "LOFT-V-H13 ...");
        check("an id that merely contains a comma is not split into two objects",
                FindingFixes.findingPrimitives(pairs, commaInId).isEmpty());
        check("...nor is a whole-network finding given an object",
                FindingFixes.findingPrimitives(pairs,
                        new MessageEntry("info", "network", "LOFT-V-H27 ...")).isEmpty());

        // 6. A finding nothing can be applied to is NOT fixable, and JOSM's Fix
        //    button therefore stays dark - the honest form of the old bug.
        LoftValidationTest test = new LoftValidationTest();
        TestError withoutPrimitives = TestError.builder(test, Severity.ERROR, 3899)
                .messageWithManuallyTranslatedDescription("LOFT-Sim network check", "network: detail",
                        "network: detail")
                .primitives(List.of())
                .fix(() -> null)
                .build();
        check("no primitives -> not fixable", !withoutPrimitives.isFixable());
        check("no primitives -> no fix handed to JOSM", withoutPrimitives.getFix() == null);
        check("primitiveless error still reports its text",
                "network: detail".equals(withoutPrimitives.getDescription()));
        TestError withPrimitives = TestError.builder(test, Severity.WARNING, 3898)
                .messageWithManuallyTranslatedDescription("LOFT-Sim LOFT-V-H09", "corridor_id:c1: detail",
                        "corridor_id:c1: detail")
                .primitives(List.of(way))
                .fix(() -> new org.openstreetmap.josm.command.ChangePropertyCommand(
                        List.of(way), "nominal_speed", null))
                .build();
        check("primitives + fix -> fixable", withPrimitives.isFixable());
        check("fixable error hands JOSM a Command", withPrimitives.getFix() != null);
        check("group message survives", "LOFT-Sim LOFT-V-H09".equals(withPrimitives.getMessage()));
        check("leaf description survives", "corridor_id:c1: detail".equals(withPrimitives.getDescription()));
        check("error carries its object", withPrimitives.getPrimitives().contains(way));

        // 7. A finding without a fix spec is not fixable at all.
        MessageEntry plain = new MessageEntry(
                "error", "network", "LOFT-V-H27 simulator loader rejected the network", "");
        check("no fix spec -> no fix supplier",
                FindingFixes.findingFix(ds, plain, new ArrayList<>()) == null);
        check("no fix spec -> hasFix() false", !plain.hasFix());

        // 8. The native window's own grouping pipeline accepts both shapes,
        //    including the primitive-less whole-network finding.
        List<TestError> errors = List.of(withPrimitives, withoutPrimitives);
        check("JOSM groups the errors by severity/message/description",
                OsmValidator.getErrorsBySeverityMessageDescription(errors, e -> true).size() == 2);
        check("both severities present in the grouping",
                OsmValidator.getErrorsBySeverityMessageDescription(errors, e -> true)
                        .keySet().containsAll(List.of(Severity.ERROR, Severity.WARNING)));

        // 9. The two REAL LOFTMSG lines the sample_demo validation run emits,
        //    parsed exactly as PythonBridge.runOne parses them.
        String[] realLines = {
            "LOFTMSG\tinfo\tnetwork\tLOFT-V-H12 optional corridor attributes left unset, so the "
                    + "simulator default applies: nominal_speed on 2 corridor(s)",
            "LOFTMSG\tinfo\tnetwork\tLOFT-V-H27 simulator loader: Loaded 60 nodes and 18 corridors.",
        };
        for (String line : realLines) {
            String[] parts = line.split("\t", 5);
            check("real LOFTMSG line splits into 4 columns", parts.length == 4);
            MessageEntry real = new MessageEntry(
                    parts[1], parts[2], parts[3], parts.length == 5 ? parts[4] : "");
            check("real line -> Severity.OTHER (needs validator.other=true to be shown)",
                    LoftValidationTest.severityOf(real.level) == Severity.OTHER);
            check("real line has no fix", !real.hasFix());
            check("real line resolves no primitives (object is \"network\")",
                    FindingFixes.findingPrimitives(ds, real).isEmpty());
            String[] realSplit = LoftValidationTest.splitCheckId(real.message);
            check("real line's check id parsed: " + realSplit[0],
                    realSplit[0].startsWith("LOFT-V-H"));
            check("real line gets a stable code",
                    LoftValidationTest.codeOf(realSplit[0]) != LoftValidationTest.CODE_UNCLASSIFIED);
        }

        // 10. Hard checks belong in this window, soft checks in the HTML
        //     report. Owner ruling; see LoftValidationTest.isHardCheck.
        check("hard family -> native window", LoftValidationTest.isHardCheck("LOFT-V-H01"));
        check("soft family -> report only", !LoftValidationTest.isHardCheck("LOFT-V-S08"));
        check("lowercase soft family too", !LoftValidationTest.isHardCheck("LOFT-V-s08"));
        check("unparsable id is shown rather than dropped",
                LoftValidationTest.isHardCheck("") && LoftValidationTest.isHardCheck(null)
                        && LoftValidationTest.isHardCheck("LOFT-V-"));
        check("the tree group node is the bare check id, with no product name",
                "LOFT-V-H01".equals(LoftValidationTest.groupTitle("LOFT-V-H01")));

        // 11. THE core bug: validation must resolve the AIRSPACE NETWORK layer
        //     even while the demand mirror is the active layer, because
        //     selecting a flow activates the mirror.
        Config.setBaseDirectoriesProvider(new IBaseDirectories() {
            @Override
            public File getPreferencesDirectory(boolean c) {
                return harnessDir();
            }

            @Override
            public File getUserDataDirectory(boolean c) {
                return harnessDir();
            }

            @Override
            public File getCacheDirectory(boolean c) {
                return harnessDir();
            }
        });
        MainLayerManager layers = MainApplication.getLayerManager();
        OsmDataLayer network = new OsmDataLayer(ds, "airspace_network.osm",
                new File(harnessDir(), "network/airspace_network.osm"));
        layers.addLayer(network);
        layers.setActiveLayer(network);
        check("with the network active, the network layer resolves",
                NetworkLayers.networkDataSet() == ds);

        DemandMirrorLayer mirror = new DemandMirrorLayer();
        layers.addLayer(mirror);
        layers.setActiveLayer(mirror);
        check("selecting a flow really does make the mirror the ACTIVE data set",
                layers.getActiveDataSet() == mirror.getDataSet());
        check("...and JOSM would hand its primitives to every test",
                layers.getActiveLayer() == mirror);
        // The regression the owner hit: this used to be null, so none of the
        // airspace checks ran and Validate Airspace Network did nothing.
        check("BUT validation still resolves the NETWORK layer's data set",
                NetworkLayers.networkDataSet() == ds);
        check("the mirror's own data set is never what validation resolves",
                NetworkLayers.networkDataSet() != mirror.getDataSet());
        check("a finding therefore still resolves its object in the network layer",
                FindingFixes.findingPrimitives(
                        NetworkLayers.networkDataSet(), restated).contains(way));

        // 12. And the demand file is found from the network layer's own file,
        //     with no chooser and no dialog: this is what the project-open load
        //     does.
        File scenario = NetworkLayers.scenarioRoot(
                network.getAssociatedFile());
        check("the scenario folder resolves from the network file",
                scenario != null && scenario.equals(harnessDir()));
        check("asking which file the layer came from never opens a chooser",
                NetworkLayers.currentLayerFile() != null);
        File demand = new File(new File(scenario, "config"), "demand_config.xml");
        writeSampleDemand(demand);
        List<DemandEntry> flows =
                DemandEntry.readDemand(demand);
        check("the project's demand file reads its flows: " + flows.size(),
                flows.size() == 2);
        check("a scenario with no demand file reads as empty, not as an error",
                DemandEntry.readDemand(
                        new File(scenario, "config/absent.xml")).isEmpty());

        // 13. THE FOURTH-BATCH CRASH. JOSM's own Validate button over the REAL
        //     sample_demo layers, with the demand mirror active and a flow
        //     selected, and nothing may escape into JOSM's validator thread:
        //     PleaseWaitRunnable.doRealRun hands whatever escapes to
        //     BugReportExceptionHandler, which IS the "You have encountered a
        //     bug in JOSM" dialog the owner saw.
        //
        //     The mechanism, measured against this jar before the fix:
        //     DataSet.clear() sets every one of its primitives' data set to
        //     null, ValidateAction snapshots getActiveDataSet().getAllSelected()
        //     BEFORE submitting the task, and validation then rebuilt the mirror
        //     mid-run - so JOSM was left iterating an orphan and
        //     Addresses.initAddressMap did orphan.getDataSet()
        //     .allNonDeletedPrimitives(). Hence every check below is about
        //     ORPHANS, not about findings.
        Config.getPref().putBoolean("validator.other", true);
        // JOSM's geometry tests project every coordinate, and a running JOSM
        // always has a projection. Headless does not set one up, so without this
        // several CORE tests fail for a reason that has nothing to do with the
        // plugin, and the "nothing escapes" check below would be measuring the
        // harness instead of the code.
        org.openstreetmap.josm.data.projection.ProjectionRegistry.setProjection(
                org.openstreetmap.josm.data.projection.Projections
                        .getProjectionByCode("EPSG:3857"));
        for (Layer open : new ArrayList<>(layers.getLayers())) {
            layers.removeLayer(open);
        }
        // A COPY of sample_demo, never the tracked one. Every element in that
        // file carries action="modify", so JOSM's reader marks the layer
        // modified, and the validator then writes its own snapshot over the
        // layer's file - which would leave the maintained sample rewritten in
        // JOSM's serialization every time the suite ran.
        File repo = HarnessPaths.repoRoot();
        File networkFile = copiedScenario(HarnessPaths.sampleDemo());
        check("the real sample_demo network is where the harness expects it",
                networkFile.isFile());
        OsmDataLayer real = realLayer(networkFile);
        layers.addLayer(real);
        layers.setActiveLayer(real);
        check("the real network layer resolves as the airspace network",
                NetworkLayers.networkDataSet() == real.getDataSet());

        // The mirror, built exactly as selecting a flow builds it - ON THE EDT,
        // because that is the only thread allowed to mutate a DataSet, and the
        // rebuild now refuses to run anywhere else.
        DemandMirrorLayer[] mirrorBox = new DemandMirrorLayer[1];
        onEdt(() -> mirrorBox[0] = DemandMirrorService.requireDemandMirror());
        DemandMirrorLayer realMirror = mirrorBox[0];
        List<OsmPrimitive> flowObjects = DemandMirrorService.demandMirrorFlowObjects();
        check("the project's flows are mirrored: " + flowObjects.size(),
                flowObjects.size() == 6);
        check("every flow object is IN the mirror's data set",
                allInDataSet(flowObjects, realMirror.getDataSet()));
        // The rebuild is a DataSet mutation, so asking for it off the EDT must
        // not perform it there. This is the invariant the crash broke: the
        // validator test runs on JOSM's worker.
        List<OsmPrimitive> beforeOffEdtCall = DemandMirrorService.demandMirrorFlowObjects();
        DemandMirrorService.refreshDemandMirror();
        check("asking for a rebuild off the EDT does not mutate the data set there",
                beforeOffEdtCall.equals(DemandMirrorService.demandMirrorFlowObjects()));
        onEdt(() -> realMirror.getDataSet().setSelected(flowObjects.get(0)));
        layers.setActiveLayer(realMirror);
        check("with a flow selected the mirror IS the active data set",
                layers.getActiveDataSet() == realMirror.getDataSet());

        // What ValidateAction snapshots the moment the button is pressed.
        List<OsmPrimitive> validated = new ArrayList<>(layers.getActiveDataSet().getAllSelected());
        check("ValidateAction would validate the selected flow object",
                validated.size() == 1 && validated.contains(flowObjects.get(0)));

        List<String> escaped = new ArrayList<>();
        OsmValidator.initializeTests();
        Test loft = OsmValidator.getTest(LoftValidationTest.class);
        List<Test> everyTest = new ArrayList<>(OsmValidator.getEnabledTests(false));
        check("the LOFT test is part of the run JOSM's button starts",
                everyTest.contains(loft));
        runEveryTest(everyTest, validated, escaped);
        check("nothing escapes the validation run with a flow selected: " + escaped,
                escaped.isEmpty());
        check("the validated flow object is STILL in the mirror's data set",
                allInDataSet(validated, realMirror.getDataSet()));
        check("no flow object was orphaned by the validation run",
                allInDataSet(DemandMirrorService.demandMirrorFlowObjects(),
                        realMirror.getDataSet()));
        check("the validation run left the flow selected",
                realMirror.getDataSet().getAllSelected().size() == 1);

        // Does our test actually CONTRIBUTE to that run? Being in the list is
        // not the same as producing findings, and the check that used to sit
        // here - "!loft.getErrors().isEmpty() || loftFindingCount(loft) >= 0" -
        // was a TAUTOLOGY: the right-hand side is always true, and runEveryTest
        // clears every test in its finally block anyway. It would have passed
        // with our test contributing nothing at all, which is precisely the gap
        // that let four rounds of "the plumbing is verified" coexist with an
        // owner seeing no LOFT findings from JOSM's own button. So: run it on
        // its own, exactly as ValidateAction runs it, and COUNT.
        check("our test is in the set ValidateAction runs, with the mirror active",
                OsmValidator.getEnabledTests(false).contains(loft));
        check("getEnabledTests filters on an OPT-OUT list, and we are not on it",
                !Config.getPref().getList("validator.skip")
                        .contains(LoftValidationTest.class.getName()));
        check("it has a name for Preferences > Validator: "
                        + (loft == null ? "?" : loft.getName()),
                loft != null && loft.getName() != null && !loft.getName().isBlank());
        loft.initialize();
        loft.startTest(NullProgressMonitor.INSTANCE);
        loft.visit(validated);
        loft.endTest();
        check("the LOFT test CONTRIBUTES findings on the path JOSM's own button"
                        + " takes, mirror active and a flow selected: "
                        + loftFindingCount(loft),
                !loft.getErrors().isEmpty());
        for (TestError finding : loft.getErrors()) {
            System.out.println("      LOFT finding [" + finding.getSeverity() + "] code="
                    + finding.getCode() + " " + finding.getMessage()
                    + " | " + finding.getDescription());
        }
        loft.clear();

        // The same run with the NETWORK layer active, which is the other way
        // the button is pressed.
        layers.setActiveLayer(real);
        escaped.clear();
        runEveryTest(new ArrayList<>(OsmValidator.getEnabledTests(false)),
                new ArrayList<>(real.getDataSet().allNonDeletedPrimitives()), escaped);
        check("nothing escapes the validation run with the network active: " + escaped,
                escaped.isEmpty());
        check("the network layer still resolves afterwards",
                NetworkLayers.networkDataSet() == real.getDataSet());
        check("and no flow object was orphaned by that run either",
                allInDataSet(DemandMirrorService.demandMirrorFlowObjects(),
                        realMirror.getDataSet()));

        // 14. The mirror's object lifecycle. An UNCHANGED demand file must
        //     rebuild nothing at all - that is what makes an unrelated refresh
        //     harmless - and a real rebuild must leave no orphan behind and no
        //     stale selection.
        List<OsmPrimitive> before = DemandMirrorService.demandMirrorFlowObjects();
        onEdt(() -> realMirror.getDataSet().setSelected(before.get(2)));
        onEdt(DemandMirrorService::refreshDemandMirror);
        List<OsmPrimitive> after = DemandMirrorService.demandMirrorFlowObjects();
        check("an unchanged demand file reuses the very same flow objects",
                before.equals(after));
        check("...so nothing the mirror ever handed out is orphaned",
                allInDataSet(before, realMirror.getDataSet()));
        check("...and the selected flow is still selected",
                realMirror.getDataSet().getAllSelected().contains(before.get(2)));

        // A forced rebuild, which is what a real demand edit causes.
        onEdt(() -> realMirror.getDataSet().setSelected(after.get(1)));
        String selectedFlowId = after.get(1).get("flow_id");
        onEdt(() -> forceMirrorRebuild(realMirror));
        List<OsmPrimitive> rebuilt = DemandMirrorService.demandMirrorFlowObjects();
        check("a forced rebuild re-mirrors every flow: " + rebuilt.size(),
                rebuilt.size() == before.size());
        check("every rebuilt flow object is in the data set",
                allInDataSet(rebuilt, realMirror.getDataSet()));
        check("a rebuild keeps the SAME flow selected, not nothing",
                realMirror.getDataSet().getAllSelected().size() == 1);
        check("...and the selected flow is the same flow it was",
                realMirror.getDataSet().getAllSelected().iterator().next()
                        .get("flow_id").equals(selectedFlowId));
        check("no orphan survives in the mirror's selection",
                allInDataSet(new ArrayList<>(realMirror.getDataSet().getAllSelected()),
                        realMirror.getDataSet()));
        // JOSM's own integrity check accepts every one of them: referrers()
        // routes through OsmPrimitive.checkDataset, which is what threw
        // DataIntegrityProblemException on the owner's orphan.
        check("JOSM's own integrity check accepts every flow object",
                josmAcceptsAll(rebuilt));

        // 15. THE SIDEBAR BUTTON SET (owner's fourth-batch item 2). Both of the
        //     editor's dockables must have a VISIBLE sidebar button, the way
        //     Schema does, and that is decided by the boolean handed to
        //     MapFrame.addToggleDialog: it becomes IconToggleButton.isExpert,
        //     and applyButtonHiddenPreferences hides an expert button outright
        //     while expert mode is off. The Demand panel was registered expert,
        //     so its button was not there at all.
        //
        //     Constructing a MapFrame needs a display, so this measures the JOSM
        //     behaviour the boolean selects and reads which boolean is passed.
        check("expert mode is off by default, which is the case that bit",
                !ExpertToggleAction.isExpert());
        IconToggleButton expertButton = new IconToggleButton(new NamedAction("expert"), true);
        expertButton.applyButtonHiddenPreferences();
        check("an EXPERT sidebar button is hidden while expert mode is off",
                !expertButton.isVisible());
        IconToggleButton plainButton = new IconToggleButton(new NamedAction("plain"), false);
        plainButton.applyButtonHiddenPreferences();
        check("a NON-expert sidebar button is visible, which is what a panel needs",
                plainButton.isVisible());
        String pluginSource = readPluginSource();
        check("the Demand panel is registered NON-expert, so its button shows",
                pluginSource.contains("frame.addToggleDialog(PluginState.panel, false);"));
        check("the Schema panel still is too",
                pluginSource.contains("frame.addToggleDialog(PluginState.schemaPanel, false);"));
        check("and the Configuration menu no longer offers to show a panel",
                !pluginSource.contains("Show Demand Panel")
                        && !pluginSource.contains("DemandPanelAction"));

        // 16. THE SCHEMA PANEL'S CONTENT MODEL (owner's fourth-batch item 4).
        //     Two findings, and both are about what the panel DECIDES to show.
        //     A flow's mirror object is a Node carrying no node_type, so it used
        //     to fall through to "a node with no node_type is a waypoint" and
        //     the panel rendered a waypoint table whose every row was blank -
        //     which from the owner's seat looked like the panel had frozen on
        //     the previous object. It must render the DEMAND FLOW record, and a
        //     selection it has no record for must render an explicit idle state
        //     rather than the table the last selection left behind.
        //
        //     What is measured is the CONTENT MODEL, not the pixels: a
        //     ToggleDialog needs a display. SchemaView is the
        //     value the panel renders and the panel has exactly one render step,
        //     so a view with no rows cannot leave a table on screen. Whether it
        //     READS well is the owner's call, in JOSM.
        List<OsmPrimitive> mirrored = DemandMirrorService.demandMirrorFlowObjects();
        OsmPrimitive flowObject = mirrored.get(0);
        onEdt(() -> realMirror.getDataSet().setSelected(flowObject));
        SchemaView flowView =
                SchemaView.schemaViewForSelection(realMirror.getDataSet());
        check("a selected flow resolves to the FLOW record, not to a waypoint: "
                        + flowView.elementClass(),
                "flow".equals(flowView.elementClass()));
        check("...so the panel has a real table to show, not an idle message",
                !flowView.isIdle() && !flowView.rowKeys().isEmpty());
        check("no row of the waypoint table leaks in",
                flowView.sourceOf("node_type") == null
                        && flowView.sourceOf("node_id") == null);
        check("the flow's identity is a required row",
                "required".equals(flowView.sourceOf("flow_id")));
        check("...carrying the flow's real id: " + flowView.valueOf("flow_id"),
                flowObject.get("flow_id").equals(flowView.valueOf("flow_id")));

        // The path one-of group. Every sample_demo flow is a ROUTE flow, so
        // `route` - the reference to the route relation, whose own identity tag
        // is still route_id - is listed as authored and the OD alternative is
        // not listed at all: it has no value and no simulator default, and the
        // hint line names it instead.
        check("the path choice the flow TOOK reads set by you",
                "set by you".equals(flowView.sourceOf("route")));
        check("the path choice it did NOT take is absent, not shown with a default",
                flowView.sourceOf("origin") == null
                        && flowView.sourceOf("destination") == null);
        // The arrival one-of group: exactly one of five parameters.
        check("the authored arrival parameter is listed",
                "set by you".equals(flowView.sourceOf("arrival_rate_per_hour")));
        check("the four arrival parameters it did not author are absent",
                flowView.sourceOf("arrival_rate") == null
                        && flowView.sourceOf("period") == null
                        && flowView.sourceOf("probability") == null
                        && flowView.sourceOf("count") == null);
        check("...and both one-of groups are still NAMED, so nothing is hidden",
                flowView.hint().contains("path: choose one of")
                        && flowView.hint().contains("arrival: choose one of"));
        // The authored / simulator-default split, which is the grey-italic
        // treatment every other class gets. The attribute is whichever OPTIONAL
        // key of the flow record this sample flow actually authors (the sample
        // used to author service_class; it no longer does, and the measurement
        // is about the authored/default split, not about one key).
        String authoredOptional = null;
        for (String key : AirspaceSchema.load(HarnessPaths.schemaFile()).flowOptional()) {
            if (flowObject.get(key) != null) {
                authoredOptional = key;
                break;
            }
        }
        check("the sample flow authors at least one optional attribute: " + authoredOptional,
                authoredOptional != null);
        check("an optional attribute the flow authored reads set by you",
                authoredOptional != null
                        && "set by you".equals(flowView.sourceOf(authoredOptional)));
        check("an optional attribute it left unset reads simulator default"
                        + " (the grey-italic rows)",
                "simulator default".equals(flowView.sourceOf("end")));
        check("the hint still explains what grey italic means",
                flowView.hint().contains("Grey italic"));

        // The control: the SAME tags on a node the mirror does not own ARE a
        // waypoint. So the flow branch is doing the work, not the tags.
        DataSet notMirrored = new DataSet();
        Node lookalike = new Node(new LatLon(42.3, -83.7));
        flowObject.getKeys().forEach(lookalike::put);
        notMirrored.addPrimitive(lookalike);
        notMirrored.setSelected(lookalike);
        check("control: the same tags on a node the mirror does NOT own read as a waypoint",
                "node:waypoint".equals(SchemaView.schemaViewForSelection(notMirrored).elementClass()));
        check("identity is the mirror's map, not a marker tag",
                DemandMirrorService.isDemandFlowObject(flowObject)
                        && !DemandMirrorService.isDemandFlowObject(lookalike));
        check("and the mirror can name the flow behind its object",
                DemandMirrorService.demandFlowOf(flowObject) != null
                        && DemandMirrorService.demandFlowOf(lookalike) == null);

        // The ROUTE record, which was generated at the same time as the flow
        // record and is rendered by the same panel.
        Relation routeRelation = null;
        for (Relation candidate : real.getDataSet().getRelations()) {
            if (ROUTE_RELATION_TYPE.equals(candidate.get("type"))) {
                routeRelation = candidate;
                break;
            }
        }
        check("the real network has a type=" + ROUTE_RELATION_TYPE
                        + " relation to select",
                routeRelation != null);
        final Relation selectedRoute = routeRelation;
        onEdt(() -> real.getDataSet().setSelected(selectedRoute));
        SchemaView routeView =
                SchemaView.schemaViewForSelection(real.getDataSet());
        check("a selected route relation resolves to the ROUTE record: "
                        + routeView.elementClass(),
                ("relation:" + ROUTE_RELATION_TYPE).equals(routeView.elementClass()));
        check("the route table lists the relation gate and the route id",
                routeView.rowKeys().containsAll(List.of("type", "route_id")));
        check("both route rows are required, which is the whole record",
                "required".equals(routeView.sourceOf("type"))
                        && "required".equals(routeView.sourceOf("route_id")));
        check("the rendered route id is the relation's own: "
                        + routeView.valueOf("route_id"),
                selectedRoute.get("route_id").equals(routeView.valueOf("route_id")));

        // THE STALE-PANEL FINDING. An unrecognised selection must produce an
        // idle view - no class, no rows, and a reason - in the SAME data set
        // that just produced the route table. That is the shape of the owner's
        // complaint: the panel went on displaying the last object's table.
        Relation notARoute = new Relation();
        notARoute.put("name", "not an airspace object");
        onEdt(() -> {
            real.getDataSet().addPrimitive(notARoute);
            real.getDataSet().setSelected(notARoute);
        });
        SchemaView idleView =
                SchemaView.schemaViewForSelection(real.getDataSet());
        check("an unrecognised selection yields the IDLE state", idleView.isIdle());
        check("...with no element class at all", idleView.elementClass() == null);
        check("...and NO rows, so no table can survive into it",
                idleView.rowKeys().isEmpty());
        check("...specifically not the route table it rendered a moment ago",
                !routeView.rowKeys().isEmpty()
                        && !idleView.rowKeys().contains("route_id"));
        check("...and it says why: " + idleView.idleMessage(),
                idleView.idleMessage() != null && !idleView.idleMessage().isBlank());
        // The other two idle cases go through the same value, so they cannot
        // diverge from it.
        onEdt(() -> real.getDataSet().clearSelection());
        check("an empty selection is idle too",
                SchemaView.schemaViewForSelection(real.getDataSet()).isIdle());
        check("and no editable layer at all is idle rather than blank",
                SchemaView.schemaViewForSelection(null).isIdle());
        // A mixed selection - a flow and an airspace node - has no shared
        // record either, and must not fall back to one of the two.
        onEdt(() -> real.getDataSet().setSelected(selectedRoute, notARoute));
        SchemaView mixedView =
                SchemaView.schemaViewForSelection(real.getDataSet());
        check("a mixed selection is idle, not one of the two tables",
                mixedView.isIdle() && mixedView.rowKeys().isEmpty());

        // 17. LAYER ORDER MUST NOT DECIDE WHETHER THE CHECKS RUN. The owner's
        //     root cause: infrastructure.osm is downloaded LAST, so it is the
        //     ACTIVE layer the moment a project opens, and networkDataLayer()
        //     handed it back merely because it was not the demand mirror.
        //     networkDataSet() then rejected it - correctly, a CNS layer holds
        //     no corridors - so every LOFT check silently found nothing until
        //     the owner switched layers by hand.
        for (Layer open : new ArrayList<>(layers.getLayers())) {
            layers.removeLayer(open);
        }
        OsmDataLayer networkLayer = realLayer(networkFile);
        File infraFile = new File(networkFile.getParentFile(), "infrastructure.osm");
        check("the real sample_demo ships a CNS infrastructure layer to test with",
                infraFile.isFile());
        OsmDataLayer infraLayer = realLayer(infraFile);
        layers.addLayer(networkLayer);
        layers.addLayer(infraLayer);

        // First: WHICH layer does JOSM activate? Measured, not assumed - the
        // launcher's --download order is chosen from this answer.
        layers.setActiveLayer(infraLayer);
        check("the CNS layer really is recognised as infrastructure by CONTENT",
                NetworkLayers.looksLikeInfrastructureLayer(infraLayer.getDataSet()));
        check("...and it holds no airspace network, which is why it was rejected",
                !NetworkLayers.containsAirspaceNetwork(infraLayer.getDataSet()));
        check("the network layer does hold one",
                NetworkLayers.containsAirspaceNetwork(networkLayer.getDataSet()));

        // THE FIX: with the CNS layer ACTIVE, the network still resolves.
        check("with infrastructure.osm ACTIVE, the network layer still resolves",
                NetworkLayers.networkDataSet() == networkLayer.getDataSet());
        check("...so the validator finds a file to run on rather than bailing out",
                NetworkLayers.currentLayerFile() != null
                        && NetworkLayers.currentLayerFile()
                                .getName().equals(networkFile.getName()));
        check("...and it is NOT the CNS layer's own file",
                NetworkLayers.networkDataSet() != infraLayer.getDataSet());
        // The same must hold for the background extract, which is real OSM data
        // with real ways - none of them airspace corridors.
        OsmDataLayer backgroundLayer = new OsmDataLayer(new DataSet(), "background", null);
        Node bgA = new Node(new LatLon(42.36, -71.09));
        Node bgB = new Node(new LatLon(42.361, -71.091));
        backgroundLayer.getDataSet().addPrimitive(bgA);
        backgroundLayer.getDataSet().addPrimitive(bgB);
        Way road = new Way();
        road.addNode(bgA);
        road.addNode(bgB);
        road.put("highway", "residential");
        backgroundLayer.getDataSet().addPrimitive(road);
        layers.addLayer(backgroundLayer);
        layers.setActiveLayer(backgroundLayer);
        check("a background extract's ways are not airspace corridors",
                !NetworkLayers.containsAirspaceNetwork(backgroundLayer.getDataSet()));
        check("with the BACKGROUND active, the network layer still resolves",
                NetworkLayers.networkDataSet() == networkLayer.getDataSet());
        // And with the network active, nothing changed.
        layers.setActiveLayer(networkLayer);
        check("with the network active it resolves, as it always did",
                NetworkLayers.networkDataSet() == networkLayer.getDataSet());

        // WHICH position does JOSM activate? The launcher (loft_edit.launcher.josm)
        // orders its --download arguments from this answer, so it is measured
        // here rather than assumed - and if a JOSM upgrade ever changes it, this
        // is where it surfaces instead of in the owner's validation window.
        for (Layer open : new ArrayList<>(layers.getLayers())) {
            layers.removeLayer(open);
        }
        OsmDataLayer loadedFirst = new OsmDataLayer(new DataSet(), "loaded-first", null);
        OsmDataLayer loadedSecond = new OsmDataLayer(new DataSet(), "loaded-second", null);
        OsmDataLayer loadedLast = new OsmDataLayer(new DataSet(), "loaded-last", null);
        layers.addLayer(loadedFirst);
        layers.addLayer(loadedSecond);
        layers.addLayer(loadedLast);
        Layer activated = layers.getActiveLayer();
        check("JOSM activates the LAST data layer opened (measured: "
                        + (activated == null ? "none" : activated.getName())
                        + "), so the launcher must pass the network LAST",
                activated == loadedLast);

        // 18. THE SEVERITY CONSEQUENCE (owner's item 1). The complaint was
        //      that every finding sat under "Other (91)", so nothing said which
        //      of them mattered - and Severity.OTHER is exactly the band
        //      ValidationTask.finish() DELETES when validator.other is off
        //      (verified in the jar: it removeIf's getSeverity() == OTHER). So
        //      with a network that has real defects, the findings that matter
        //      must reach the window WHATEVER that preference is set to.
        //
        //      Measured on tests/fixtures/broken_airspace_network.osm, whose entire job
        //      is carrying defects, with validator.other deliberately OFF.
        Config.getPref().putBoolean("validator.other", false);
        for (Layer open : new ArrayList<>(layers.getLayers())) {
            layers.removeLayer(open);
        }
        File brokenFile = copiedFile(
                HarnessPaths.fixture("broken_airspace_network.osm"));
        check("the broken sample is where the harness expects it", brokenFile.isFile());
        OsmDataLayer broken = realLayer(brokenFile);
        layers.addLayer(broken);
        layers.setActiveLayer(broken);
        Test severityRun = OsmValidator.getTest(LoftValidationTest.class);
        severityRun.initialize();
        severityRun.startTest(NullProgressMonitor.INSTANCE);
        severityRun.visit(new ArrayList<>(broken.getDataSet().allNonDeletedPrimitives()));
        severityRun.endTest();
        int errorCount = 0;
        int warningCount = 0;
        int otherCount = 0;
        for (TestError finding : severityRun.getErrors()) {
            if (finding.getSeverity() == Severity.ERROR) {
                errorCount++;
            } else if (finding.getSeverity() == Severity.WARNING) {
                warningCount++;
            } else {
                otherCount++;
            }
        }
        System.out.println("      broken sample: " + errorCount + " error(s), "
                + warningCount + " warning(s), " + otherCount + " other");
        check("a defective network produces real ERRORS: " + errorCount, errorCount > 0);
        check("...and real WARNINGS: " + warningCount, warningCount > 0);
        // JOSM's own rule, replicated from ValidationTask.finish().
        List<TestError> surviving = new ArrayList<>(severityRun.getErrors());
        surviving.removeIf(finding -> finding.getSeverity() == Severity.OTHER);
        check("with validator.other OFF, the errors and warnings still reach the "
                        + "window: " + surviving.size(),
                surviving.size() == errorCount + warningCount && !surviving.isEmpty());
        check("...so being visible at all no longer depends on validator.other",
                surviving.stream().anyMatch(e -> e.getSeverity() == Severity.ERROR)
                        && surviving.stream().anyMatch(
                                e -> e.getSeverity() == Severity.WARNING));
        // 18a. THE RUN THE VALIDATE BUTTON SUBMITS (reported: LOFT-V-H27 printed
        //      by the CLI, absent from the window). Everything above calls
        //      startTest/visit/endTest directly, which skips
        //      ValidationTask.realRun - where a PARTIAL validation drops every
        //      error with no primitive in the validated set. A finding about the
        //      whole network, or about an object named only by a placeholder id,
        //      has none. So this runs the task both Validate entry points submit.
        List<TestError> submitted = new ArrayList<>();
        RunValidationAction.validationTask(broken.getDataSet(), submitted::addAll).run();
        check("the submitted run delivers every error and warning the test produced: "
                        + submitted.size() + " of " + surviving.size(),
                submitted.size() == surviving.size());
        check("...including the loader's rejection, which names no object (LOFT-V-H27)",
                submitted.stream().anyMatch(e -> e.getSeverity() == Severity.ERROR
                        && "LOFT-V-H27".equals(e.getMessage())
                        && !e.getPrimitives().iterator().hasNext()));
        // The CONTROL: the informational rows really are the ones that preference
        // governs, so the claim above is about severity and not about the filter
        // being inert.
        check("the informational findings ARE the ones it drops: " + otherCount,
                otherCount > 0 && surviving.size() < severityRun.getErrors().size());
        // And no soft diagnostic ever reached this window as an ERROR.
        for (TestError finding : severityRun.getErrors()) {
            check("no soft check renders as ERROR: " + finding.getMessage(),
                    finding.getSeverity() != Severity.ERROR
                            || LoftValidationTest.isHardCheck(finding.getMessage()));
        }
        // 19. THE SOFT-REPORT POINTER (owner: "the soft checks are unreachable").
        //     Splitting hard checks into this window and soft ones into the HTML
        //     report left nothing in the window saying the report exists, so a
        //     user who ran Validate and read what appeared had silently skipped
        //     every LOFT-V-S* check. One informational row now says how many are
        //     in the report and how to open it.
        //
        //     The ROW'S SHAPE is measured on the real thing, built by the real
        //     test instance; the runs below then measure that the row APPEARS on
        //     real networks, stating the count the report bears out. It never
        //     did: the validator's --lines output used to carry the hard findings
        //     only, so the count the row is gated on was always zero, and the
        //     "pointer row iff soft findings" checks below compared 0 with 0.
        LoftValidationTest pointerTest =
                (LoftValidationTest) OsmValidator.getTest(LoftValidationTest.class);
        TestError pointer = pointerTest.softReportPointer(7);
        // Informational, always. It is not a claim about the network, so an ERROR
        // or a WARNING here would be telling the owner something is wrong when
        // nothing is - the same rule the soft family itself is held to.
        check("the pointer row is informational, never an error or a warning",
                pointer.getSeverity() == Severity.OTHER);
        check("...it names the count of soft diagnostics it is pointing at",
                pointer.getDescription() != null && pointer.getDescription().contains("7"));
        check("...and both doors to them: " + pointer.getDescription(),
                pointer.getDescription() != null
                        && pointer.getDescription().contains("Open Report")
                        && pointer.getDescription().contains("Open Validation Report"));
        check("...its group title is a sentence about the report, NOT a check id: "
                        + pointer.getMessage(),
                pointer.getMessage() != null
                        && !pointer.getMessage().startsWith(LoftValidationTest.CHECK_ID_PREFIX));
        // No object and no fix: the honest shape of a pointer. JOSM's Fix button
        // stays visibly dark and clicking the row zooms nowhere.
        check("...it names no object, so nothing false is highlighted",
                pointer.getPrimitives().iterator().hasNext() == false);
        check("...and offers no fix, so the Fix button stays dark",
                !pointer.isFixable());
        // Its code is outside BOTH check families (hard 3800-3899, soft
        // 3900-3999), so it can never collide with a real check in the ignore
        // list, and it is stable so a user can ignore the row itself.
        check("...its code is outside the hard and soft check ranges: "
                        + pointer.getCode(),
                pointer.getCode() < LoftValidationTest.CODE_BASE
                        && pointer.getCode() == LoftValidationTest.CODE_SOFT_REPORT_POINTER);
        // JOSM's OWN filter has to let it through, or the pointer is invisible for
        // the same reason the soft checks were. It is OTHER, so it rides on
        // validator.other - which the launcher seeds ON; this states the coupling
        // rather than leaving it implied.
        List<TestError> withPointer = new ArrayList<>(List.of(pointer));
        withPointer.removeIf(e -> e.getSeverity() == Severity.OTHER);
        check("...and it is governed by validator.other, like every other "
                        + "informational row (the launcher seeds that ON)",
                withPointer.isEmpty());

        // The IF-AND-ONLY-IF, on both committed samples, and the COUNT. The row
        // exists to say "there is more elsewhere"; saying it when there is not
        // would be exactly the fake finding this was careful not to be, and a
        // number the report does not bear out would be no better. So the number
        // is checked against the report the row points at, counted there. (The
        // other branch, no soft findings and no row, is measured in 20b.)
        int brokenSoft = softFindingCount();
        int brokenReportSoft = softRowsInLastReport();
        int brokenPointers = pointerRowCount(severityRun.getErrors());
        System.out.println("      broken sample: " + brokenSoft + " soft finding(s), "
                + brokenReportSoft + " LOFT-V-S* row(s) in its report, "
                + brokenPointers + " pointer row(s)");
        check("the broken sample: pointer row iff soft findings",
                brokenPointers == (brokenSoft > 0 ? 1 : 0));
        check("...and it HAS soft findings, so that is not 0 == 0: " + brokenSoft,
                brokenSoft > 0);
        check("...every LOFT-V-S* row of its HTML report reaches the plugin: "
                        + brokenSoft + " of " + brokenReportSoft,
                brokenSoft == brokenReportSoft);
        check("...the pointer row states that number: "
                        + pointerStatedCount(severityRun.getErrors()),
                pointerStatedCount(severityRun.getErrors()) == brokenReportSoft);
        check("...and no soft finding became a row of its own",
                softRowsInWindow(severityRun.getErrors()) == 0);
        severityRun.clear();
        Config.getPref().putBoolean("validator.other", true);

        for (Layer open : new ArrayList<>(layers.getLayers())) {
            layers.removeLayer(open);
        }
        OsmDataLayer cleanLayer = realLayer(networkFile);
        layers.addLayer(cleanLayer);
        layers.setActiveLayer(cleanLayer);
        Test cleanRun = OsmValidator.getTest(LoftValidationTest.class);
        cleanRun.initialize();
        cleanRun.startTest(NullProgressMonitor.INSTANCE);
        cleanRun.visit(new ArrayList<>(cleanLayer.getDataSet().allNonDeletedPrimitives()));
        cleanRun.endTest();
        int cleanSoft = softFindingCount();
        int cleanReportSoft = softRowsInLastReport();
        int cleanPointers = pointerRowCount(cleanRun.getErrors());
        System.out.println("      sample_demo: " + cleanSoft + " soft finding(s), "
                + cleanReportSoft + " LOFT-V-S* row(s) in its report, "
                + cleanPointers + " pointer row(s)");
        check("sample_demo: pointer row iff soft findings",
                cleanPointers == (cleanSoft > 0 ? 1 : 0));
        check("...and it HAS soft findings too: " + cleanSoft, cleanSoft > 0);
        check("...the pointer row states its report's count: "
                        + pointerStatedCount(cleanRun.getErrors()) + " of " + cleanReportSoft,
                cleanSoft == cleanReportSoft
                        && pointerStatedCount(cleanRun.getErrors()) == cleanReportSoft);
        // 19a. ...and on sample_demo, which has no error or warning, the
        //      submitted run still delivers its informational whole-network rows
        //      (the loader summary among them) with validator.other ON, as the
        //      launcher seeds it. A partial run dropped them all: an empty window.
        int cleanRows = cleanRun.getErrors().size();
        List<TestError> cleanSubmitted = new ArrayList<>();
        RunValidationAction.validationTask(cleanLayer.getDataSet(), cleanSubmitted::addAll).run();
        check("sample_demo: the submitted run delivers every row the test produced: "
                        + cleanSubmitted.size() + " of " + cleanRows,
                cleanRows > 0 && cleanSubmitted.size() == cleanRows);
        check("...including rows that name no object",
                cleanSubmitted.stream().anyMatch(e -> !e.getPrimitives().iterator().hasNext()));
        check("...the pointer row among them, exactly once",
                pointerRowCount(cleanSubmitted) == 1);
        cleanRun.clear();

        // 19b. A PAIR FINDING LOCATES BOTH OF ITS OBJECTS, on a real run. The
        //      committed valid fixture has corridors whose geofencing buffers
        //      overlap (LOFT-V-H34, object "corridor_id:a,corridor_id:b"), and
        //      LOFT-V-S33 rows that the report lists in its HARD table while the
        //      window, keyed on the check family, keeps them out with the rest of
        //      the soft family: the pointer's count covers those too.
        for (Layer open : new ArrayList<>(layers.getLayers())) {
            layers.removeLayer(open);
        }
        OsmDataLayer validLayer = realLayer(
                copiedFile(HarnessPaths.fixture("valid_airspace_network.osm")));
        layers.addLayer(validLayer);
        layers.setActiveLayer(validLayer);
        List<TestError> validRows = new ArrayList<>();
        RunValidationAction.validationTask(validLayer.getDataSet(), validRows::addAll).run();
        List<TestError> pairRows = new ArrayList<>();
        for (TestError row : validRows) {
            if ("LOFT-V-H34".equals(row.getMessage())) {
                pairRows.add(row);
            }
        }
        check("the valid fixture raises pair findings (LOFT-V-H34): " + pairRows.size(),
                !pairRows.isEmpty());
        // The pair is read from the finding's TEXT ("a vs b"), not its object
        // field, so this does not grade the parser with its own answer.
        java.util.regex.Pattern pairText =
                java.util.regex.Pattern.compile("; (\\S+) vs (\\S+): horizontal distance");
        int located = 0;
        String firstMiss = "";
        for (TestError row : pairRows) {
            java.util.regex.Matcher named = pairText.matcher(String.valueOf(row.getDescription()));
            List<String> carried = new ArrayList<>();
            for (OsmPrimitive primitive : row.getPrimitives()) {
                carried.add(primitive instanceof Way ? primitive.get("corridor_id") : primitive.toString());
            }
            if (named.find() && carried.equals(List.of(named.group(1), named.group(2)))) {
                located++;
            } else if (firstMiss.isEmpty()) {
                firstMiss = "; first miss: " + row.getDescription() + " -> " + carried;
            }
        }
        check("every H34 row carries BOTH corridors it names, so clicking it selects "
                        + "and zooms to the pair: " + located + " of " + pairRows.size() + firstMiss,
                !pairRows.isEmpty() && located == pairRows.size());
        int validSoft = softFindingCount();
        int validReportSoft = softRowsInLastReport();
        check("the valid fixture: ONE pointer row, stating the "
                        + validReportSoft + " LOFT-V-S* row(s) its report lists: "
                        + pointerRowCount(validRows) + " row(s) stating "
                        + pointerStatedCount(validRows),
                pointerRowCount(validRows) == 1 && validSoft == validReportSoft
                        && pointerStatedCount(validRows) == validReportSoft);
        check("...and no soft finding became a row of its own",
                softRowsInWindow(validRows) == 0);
        // Back to sample_demo, which the checks below run against.
        for (Layer open : new ArrayList<>(layers.getLayers())) {
            layers.removeLayer(open);
        }
        OsmDataLayer restoredLayer = realLayer(networkFile);
        layers.addLayer(restoredLayer);
        layers.setActiveLayer(restoredLayer);

        // 20b. A VALIDATOR THAT DID NOT RUN IS NOT AN ALL-CLEAR. validate exits 1
        //      for "hard errors found", but so does an interpreter without the
        //      loft_edit package ("No module named loft_edit"). The stand-in
        //      interpreter is this JVM's own java launcher: "java -m loft_edit"
        //      fails the same way (module not found, exit code 1, no LOFTMSG
        //      line, no report line), on every platform the harness runs on.
        check("a completed validator run is not marked as failed",
                !PythonBridge.lastValidationFailed());
        String harnessPython = Config.getPref().get(PythonBridge.PREF_PYTHON, "");
        File javaLauncher = new File(new File(System.getProperty("java.home"), "bin"),
                System.getProperty("os.name", "").toLowerCase(java.util.Locale.ROOT)
                        .startsWith("windows") ? "java.exe" : "java");
        List<MessageEntry> notRunFindings;
        int notRunCode;
        int otherCommandCode;
        List<TestError> notRunRows;
        try {
            Config.getPref().put(PythonBridge.PREF_PYTHON, javaLauncher.getAbsolutePath());
            notRunFindings = PythonBridge.collectValidatorFindings();
            notRunCode = PythonBridge.runOne(
                    List.of("validate", networkFile.getAbsolutePath(), "--lines"),
                    new ArrayList<>());
            otherCommandCode = PythonBridge.runOne(List.of("write-demand"));
            // The pointer's OTHER branch: every network the validator reads has
            // at least one soft finding (LOFT-V-S16 says which geometry the soft
            // checks ran on), so a run with none is a run that produced nothing.
            Test notRunTest = OsmValidator.getTest(LoftValidationTest.class);
            notRunTest.initialize();
            notRunTest.startTest(NullProgressMonitor.INSTANCE);
            notRunTest.endTest();
            notRunRows = new ArrayList<>(notRunTest.getErrors());
            notRunTest.clear();
        } finally {
            Config.getPref().put(PythonBridge.PREF_PYTHON, harnessPython);
        }
        check("a run with no soft findings adds no pointer row (nor any other): "
                        + notRunRows.size() + " row(s)",
                notRunRows.isEmpty() && pointerRowCount(notRunRows) == 0);
        check("the stand-in interpreter exists: " + javaLauncher, javaLauncher.isFile());
        check("validate exiting 1 with no report and no finding is DID_NOT_RUN, not "
                        + "'hard errors found': " + notRunCode,
                notRunCode == PythonBridge.VALIDATOR_DID_NOT_RUN);
        check("...so collectValidatorFindings marks the run as failed, not clean",
                notRunFindings.isEmpty() && PythonBridge.lastValidationFailed());
        check("...and other subcommands keep their raw exit code: " + otherCommandCode,
                otherCommandCode == 1);
        softFindingCount();
        check("...and the next real run clears the failure mark",
                !PythonBridge.lastValidationFailed());

        // 21. THE TWO DOORS TO THE REPORT (owner's report: the panel's button row
        //     read Select | Lookup | Validation | Fix | Ignore | Manage Ignore and
        //     there was no route to the report at all).
        //
        //     Door one, the MENU entry. A real MainMenu needs a booted JOSM, but
        //     MainMenu.add(JMenu, JosmAction) does not, so the plugin's menu
        //     population is handed an empty JMenu and read back.
        javax.swing.JMenu validationMenu = new javax.swing.JMenu("Validation");
        Menus.populateValidationMenu(validationMenu);
        List<javax.swing.Action> menuActions = new ArrayList<>();
        for (int i = 0; i < validationMenu.getItemCount(); i++) {
            javax.swing.JMenuItem item = validationMenu.getItem(i);
            if (item != null) {
                menuActions.add(item.getAction());
            }
        }
        check("the Validation menu carries the report action: "
                        + menuActions.size() + " entr(ies)",
                menuActions.contains(Menus.validationReportAction()));
        check("...and it is the menu's SECOND entry, after the LOFT-only Validate action",
                menuActions.size() == 2
                        && menuActions.get(1) == Menus.validationReportAction());
        javax.swing.Action reportAction = Menus.validationReportAction();
        check("...whose label says what it opens: "
                        + reportAction.getValue(javax.swing.Action.NAME),
                "Open Validation Report".equals(
                        reportAction.getValue(javax.swing.Action.NAME)));
        check("...and whose tooltip names the soft diagnostics, the reason it exists",
                String.valueOf(reportAction.getValue(javax.swing.Action.SHORT_DESCRIPTION))
                        .contains("LOFT-V-S*"));
        check("the action is a SINGLETON, so both doors cannot drift apart",
                Menus.validationReportAction() == reportAction);

        // Door two, the BUTTON in the Validation Results row. A real
        // ValidatorDialog cannot be built here and it is not for want of trying:
        // ToggleDialog's constructor calls MainApplication.redirectToMainContentPane,
        // which dereferences the package-private static contentPanePrivate, and that
        // field is assigned in exactly one place - MainApplication.mainJOSM, from
        // createMainFrame().getContentPane(). So NO ToggleDialog of any kind exists
        // outside a booted JOSM window, and reflection is not on the table.
        //
        // What is measured instead is the part that can be wrong: the container
        // search. The tree below is the shape ToggleDialog.createLayout builds,
        // read out of the jar - an outer buttonsPanel with GridLayout(rows, 1),
        // an inner row panel per button collection, real SideButtons in the row -
        // plus a decoy panel of ordinary JButtons, because "a panel with buttons
        // in it" is the wrong rule and this proves the code does not use it.
        // Whether the button then APPEARS in JOSM is the owner's to confirm.
        // The plugin's glyph, put where ImageProvider will find it. In the running
        // editor it comes out of the plugin jar at images/dialogs/<name>.svg, found
        // because PluginHandler registers the plugin class loader with
        // ResourceProvider; here the equivalent is <prefDir>/images/dialogs/, and
        // the base directories are already this harness's own (see harnessDir).
        // Without it there is no icon, and SideButton refuses to exist without one.
        File glyphDir = new File(new File(harnessDir(), "images"), "dialogs");
        glyphDir.mkdirs();
        java.nio.file.Files.copy(
                new File(repo, "josm/icons/"
                        + ValidatorDialogIntegration.VALIDATION_REPORT_ICON + ".svg").toPath(),
                new File(glyphDir, ValidatorDialogIntegration.VALIDATION_REPORT_ICON + ".svg").toPath(),
                java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        check("the report glyph is committed where the build stages it from",
                new File(glyphDir, ValidatorDialogIntegration.VALIDATION_REPORT_ICON + ".svg").isFile());

        javax.swing.JPanel fakeDialog = new javax.swing.JPanel(new java.awt.BorderLayout());
        fakeDialog.add(new javax.swing.JScrollPane(new javax.swing.JTree()),
                java.awt.BorderLayout.CENTER);
        javax.swing.JPanel decoy = new javax.swing.JPanel();
        decoy.add(new javax.swing.JButton("plain button, not a SideButton"));
        fakeDialog.add(decoy, java.awt.BorderLayout.NORTH);
        javax.swing.JPanel buttonsPanel = new javax.swing.JPanel(new java.awt.GridLayout(1, 1));
        javax.swing.JPanel buttonRow = new javax.swing.JPanel(new java.awt.GridLayout(1, 6));
        org.openstreetmap.josm.gui.SideButton selectButton =
                sideButton("Select");
        buttonRow.add(selectButton);
        buttonRow.add(sideButton("Lookup"));
        org.openstreetmap.josm.gui.SideButton validationButton =
                sideButton("Validation");
        buttonRow.add(validationButton);
        org.openstreetmap.josm.gui.SideButton fixButton = sideButton("Fix");
        buttonRow.add(fixButton);
        buttonRow.add(sideButton("Ignore"));
        buttonRow.add(sideButton("Manage Ignore"));
        buttonsPanel.add(buttonRow);
        fakeDialog.add(buttonsPanel, java.awt.BorderLayout.SOUTH);

        javax.swing.JPanel reportRow = SidebarButtons.sideButtonRow(fakeDialog);
        // THE CONTROL: the container found is the one holding Select and Fix,
        // which is what "peer to JOSM's own buttons" means.
        check("the row found is the container holding Select and Fix",
                reportRow == buttonRow
                        && reportRow == selectButton.getParent()
                        && reportRow == fixButton.getParent());
        check("...not the outer buttonsPanel that merely wraps it",
                reportRow != buttonsPanel);
        check("...and not the decoy panel of ordinary JButtons",
                reportRow != decoy);
        check("a tree with no SideButton anywhere yields no row, rather than a guess",
                SidebarButtons.sideButtonRow(decoy) == null);

        int beforeLoftValidate = buttonRow.getComponentCount();
        javax.swing.JButton loftValidateButton =
                ValidatorDialogIntegration.installLoftValidationButtonInto(reportRow);
        check("the native Validation Results Validate button is rewired",
                loftValidateButton == validationButton);
        check("...without adding a new validate button",
                buttonRow.getComponentCount() == beforeLoftValidate);
        check("...and now runs the LOFT-only action",
                loftValidateButton != null
                        && loftValidateButton.getAction().getClass().getName()
                                .contains("RunValidationAction"));
        check("...while keeping a row-sized label",
                loftValidateButton != null && "Validate".equals(loftValidateButton.getText()));
        javax.swing.JButton loftValidateAgain =
                ValidatorDialogIntegration.installLoftValidationButtonInto(reportRow);
        check("rewiring the validate button is idempotent",
                loftValidateAgain == loftValidateButton
                        && buttonRow.getComponentCount() == beforeLoftValidate);

        int rowSize = buttonRow.getComponentCount();
        javax.swing.JButton reportButton =
                ValidatorDialogIntegration.installValidationReportButtonInto(reportRow);
        check("the report button was added", reportButton != null);
        check("...into the SAME container as Select and Fix",
                reportButton != null && reportButton.getParent() == buttonRow);
        check("...as a SideButton, JOSM's own widget for this row, so it does not "
                        + "read as a foreign control",
                reportButton instanceof org.openstreetmap.josm.gui.SideButton);
        check("...carrying the ONE shared action, not a second copy",
                reportButton != null && reportButton.getAction() == reportAction);
        check("...labelled for the row's width: " + (reportButton == null ? "null"
                        : reportButton.getText()),
                reportButton != null && "Open Report".equals(reportButton.getText()));
        check("...with the full name still available as its tooltip",
                reportButton != null && reportButton.getToolTipText() != null
                        && !reportButton.getToolTipText().isBlank());
        check("...and the row grew by exactly one: " + rowSize + " -> "
                        + buttonRow.getComponentCount(),
                buttonRow.getComponentCount() == rowSize + 1);
        // IDEMPOTENT. installValidationReportButton runs on every map frame, and
        // a dockable that is closed and reopened is the same dockable.
        javax.swing.JButton again =
                ValidatorDialogIntegration.installValidationReportButtonInto(reportRow);
        check("a second install returns the SAME button rather than adding another",
                again == reportButton
                        && buttonRow.getComponentCount() == rowSize + 1);
        // Hiding and re-showing the row is setVisible in JOSM, not a rebuild
        // (measured off ToggleDialog.setContentVisible / refreshHidingButtons),
        // so the button has to still be there afterwards.
        buttonRow.setVisible(false);
        buttonRow.setVisible(true);
        check("hiding and re-showing the row keeps the button in it",
                reportButton.getParent() == buttonRow
                        && buttonRow.getComponentCount() == rowSize + 1);
        // Undocking moves the whole dialog component into a detached window; the
        // row travels inside it with its children.
        javax.swing.JPanel detached = new javax.swing.JPanel(new java.awt.BorderLayout());
        detached.add(fakeDialog, java.awt.BorderLayout.CENTER);
        check("re-parenting the dialog (undock) carries the button along",
                reportButton.getParent() == buttonRow
                        && SidebarButtons.sideButtonRow(detached) == buttonRow);
        // A NEW dockable - which is what a new MapFrame builds - gets its OWN
        // button. The guard that used to be keyed on the action being non-null
        // made this a one-shot per JVM, so the second project opened in a session
        // had no button at all.
        javax.swing.JPanel secondRow = new javax.swing.JPanel(new java.awt.GridLayout(1, 2));
        secondRow.add(sideButton("Select"));
        secondRow.add(sideButton("Fix"));
        javax.swing.JButton secondButton =
                ValidatorDialogIntegration.installValidationReportButtonInto(secondRow);
        check("a SECOND dockable gets its own button, not nothing",
                secondButton != null && secondButton.getParent() == secondRow);
        check("...driven by the same one action",
                secondButton != null && secondButton.getAction() == reportAction);
        check("...and the first dockable's button is untouched",
                reportButton.getParent() == buttonRow);

        // 22. THE POPUP ROUTE IS GONE, and this is why. ValidatorDialog's
        //     right-click menu is launched by ValidatorDialog$MouseEventHandler,
        //     whose launch(MouseEvent) - read out of the jar - returns without
        //     showing anything unless the click landed on a tree row AND that
        //     row's user object is a TestError. Group rows and empty space open
        //     nothing, so the entry the plugin used to register there was
        //     unreachable in every state the owner was in.
        //
        //     The decisive case is measurable, and it is the worst one: when a
        //     network has soft findings but no hard ones, the tree holds no
        //     TestError leaf at all except the pointer row, so the popup could
        //     never be opened on a finding - exactly when the report is the only
        //     thing left to read. That is why the report needed a BUTTON.
        // The CALL, not the word: the javadoc above installValidationReportButton
        // names getPopupMenuHandler deliberately, because the reason it is gone is
        // worth more than the silence.
        check("the plugin no longer registers anything on that popup menu",
                !readPluginSource().contains("getPopupMenuHandler().add"));
        check("...and reaches the button row instead",
                readPluginSource().contains("sideButtonRow(")
                        && readPluginSource().contains("new SideButton("));

        // 23. THE PANELS' HELP BUTTONS (owner: clicking Open help for this panel on
        //     Object Schema produced "Help content for the help topic
        //     Dialog/LoftEditPlugin$Schem is not available yet").
        //
        //     ToggleDialog.helpTopic() derives the topic from the class name, and
        //     every topic resolves against JOSM's OWN wiki
        //     (HelpBrowser.setUrlForHelpTopic -> HelpUtil.getHelpTopicUrl), which we
        //     cannot write to. So the BUTTON'S ACTION is replaced instead, and the
        //     button is found by the tooltip TitleBar.addButton gives it.
        //
        //     Same wall as the button row: no ToggleDialog can be constructed here,
        //     so what is measured is the search and the replacement against a title
        //     bar of the shape ToggleDialog builds - a child panel of the dialog,
        //     holding several icon buttons that differ only by tooltip. Whether the
        //     page reads well in a browser is the owner's call.
        String helpTip = org.openstreetmap.josm.tools.I18n.tr("Open help for this panel");
        javax.swing.JPanel fakePanel = new javax.swing.JPanel(new java.awt.BorderLayout());
        javax.swing.JPanel fakeTitleBar = new javax.swing.JPanel();
        javax.swing.JButton hideButton = tooltipButton(
                org.openstreetmap.josm.tools.I18n.tr("Toggle dynamic buttons"));
        javax.swing.JButton helpButton = tooltipButton(helpTip);
        javax.swing.JButton closeButton = tooltipButton(
                org.openstreetmap.josm.tools.I18n.tr("Undock the panel"));
        fakeTitleBar.add(hideButton);
        fakeTitleBar.add(helpButton);
        fakeTitleBar.add(closeButton);
        fakePanel.add(fakeTitleBar, java.awt.BorderLayout.NORTH);
        fakePanel.add(new javax.swing.JScrollPane(new javax.swing.JTree()),
                java.awt.BorderLayout.CENTER);
        // JOSM attaches exactly one listener, the one that opens its help browser.
        java.awt.event.ActionListener josmsOwn = e -> { };
        helpButton.addActionListener(josmsOwn);

        check("the help button is found by JOSM's own tooltip, not by position",
                HelpLinks.titleBarHelpButton(fakePanel) == helpButton);
        check("...and the neighbouring title-bar buttons are not mistaken for it",
                HelpLinks.titleBarHelpButton(fakeTitleBar) == helpButton
                        && helpButton != hideButton && helpButton != closeButton);
        check("a title bar with no help button yields null, not a wrong button",
                HelpLinks.titleBarHelpButton(closeButton.getParent() == null
                        ? null : new javax.swing.JPanel()) == null);

        javax.swing.JButton redirected =
                HelpLinks.redirectHelpButton(fakePanel,
                        HelpLinks.SCHEMA_PANEL_DOC_URL);
        check("the help button was redirected", redirected == helpButton);
        // JOSM's listener is REMOVED, not left beside ours: one click must not open
        // the missing-content error dialog AND our page.
        check("JOSM's own help listener is gone",
                java.util.Arrays.stream(helpButton.getActionListeners())
                        .noneMatch(l -> l == josmsOwn));
        check("...and exactly one listener is attached in its place: "
                        + helpButton.getActionListeners().length,
                helpButton.getActionListeners().length == 1);
        // The tooltip has to stop promising JOSM's help, because it no longer
        // delivers it - it opens a page on the website, which matters offline.
        check("the tooltip no longer says it opens JOSM's help: "
                        + helpButton.getToolTipText(),
                helpButton.getToolTipText() != null
                        && !helpTip.equals(helpButton.getToolTipText())
                        && helpButton.getToolTipText().contains("documentation"));
        // Idempotence: a second call must not stack listeners.
        HelpLinks.redirectHelpButton(fakePanel,
                HelpLinks.SCHEMA_PANEL_DOC_URL);
        check("a second redirect still leaves exactly one listener",
                helpButton.getActionListeners().length == 1);
        // Both pages are on the published site, and neither URL is a bare host.
        for (String url : List.of(HelpLinks.SCHEMA_PANEL_DOC_URL,
                HelpLinks.DEMAND_PANEL_DOC_URL)) {
            check("the documentation URL is absolute and anchored: " + url,
                    url.startsWith(HelpLinks.DOC_SITE_URL)
                            && url.contains("#")
                            && new java.net.URI(url).getHost() != null);
        }
        // The Locate Object panel has a page of its own, so no anchor - but it is
        // a page on the site, not the site's root.
        check("the Locate panel's documentation URL is a page on the site: "
                        + HelpLinks.LOCATE_PANEL_DOC_URL,
                HelpLinks.LOCATE_PANEL_DOC_URL.startsWith(HelpLinks.DOC_SITE_URL)
                        && HelpLinks.LOCATE_PANEL_DOC_URL.length() > HelpLinks.DOC_SITE_URL.length()
                        && new java.net.URI(HelpLinks.LOCATE_PANEL_DOC_URL).getHost() != null);
        // And no user-visible help topic carries an inner-class name.
        check("no help topic override leaks a $ inner-class name",
                !readPluginSource().contains("return \"LoftEditPlugin$"));
        check("...and every panel overrides helpTopic",
                readPluginSource().contains("return \"AirspaceDemandPanel\";")
                        && readPluginSource().contains("return \"AirspaceObjectSchemaPanel\";")
                        && readPluginSource().contains("return \"AirspaceLocateObjectPanel\";"));
        check("...and every panel redirects its help button to its own page",
                readPluginSource().contains("redirectHelpButton(this, HelpLinks.DEMAND_PANEL_DOC_URL)")
                        && readPluginSource().contains("redirectHelpButton(this, HelpLinks.SCHEMA_PANEL_DOC_URL)")
                        && readPluginSource().contains("redirectHelpButton(this, HelpLinks.LOCATE_PANEL_DOC_URL)"));
    }

    /** An icon-less title-bar button identified only by its tooltip, as JOSM's are. */
    private static javax.swing.JButton tooltipButton(String tooltip) {
        javax.swing.JButton button = new javax.swing.JButton();
        button.setToolTipText(tooltip);
        return button;
    }

    /** How many of the current run's findings are soft diagnostics. */
    private static int softFindingCount() {
        int soft = 0;
        for (MessageEntry finding
                : PythonBridge.collectValidatorFindings()) {
            if (!LoftValidationTest.isHardCheck(
                    LoftValidationTest.splitCheckId(finding.message)[0])) {
                soft++;
            }
        }
        return soft;
    }

    /** How many soft-report pointer rows one run produced. */
    private static int pointerRowCount(List<TestError> rows) {
        int pointers = 0;
        for (TestError finding : rows) {
            if (finding.getCode() == LoftValidationTest.CODE_SOFT_REPORT_POINTER) {
                pointers++;
            }
        }
        return pointers;
    }

    /** The count the run's pointer row states (its leading number), or -1 without one. */
    private static int pointerStatedCount(List<TestError> rows) {
        for (TestError finding : rows) {
            if (finding.getCode() == LoftValidationTest.CODE_SOFT_REPORT_POINTER) {
                String text = String.valueOf(finding.getDescription());
                int space = text.indexOf(' ');
                try {
                    return Integer.parseInt(space < 0 ? text : text.substring(0, space));
                } catch (NumberFormatException ex) {
                    return -1;
                }
            }
        }
        return -1;
    }

    /** How many rows of one run are soft (LOFT-V-S*) findings, which belong in the report. */
    private static int softRowsInWindow(List<TestError> rows) {
        int soft = 0;
        for (TestError finding : rows) {
            String group = finding.getMessage();
            if (group != null && group.startsWith(LoftValidationTest.CHECK_ID_PREFIX)
                    && !LoftValidationTest.isHardCheck(group)) {
                soft++;
            }
        }
        return soft;
    }

    /**
     * How many LOFT-V-S* findings the last run's HTML report lists, counted in
     * the report itself rather than in the stream the plugin parses: the pointer
     * row's number is a claim about that page. Each finding is one table row
     * whose check cell reads {@code <td><code>LOFT-V-S..}, in either the hard or
     * the soft table ({@code _html_messages_table} in
     * {@code loft_edit/validation/report.py}).
     */
    private static int softRowsInLastReport() throws IOException {
        File report = PluginState.lastValidationReport;
        if (report == null || !report.isFile()) {
            return -1;
        }
        String html = java.nio.file.Files.readString(report.toPath(), StandardCharsets.UTF_8);
        String marker = "<td><code>" + LoftValidationTest.CHECK_ID_PREFIX + "S";
        int rows = 0;
        for (int at = html.indexOf(marker); at >= 0; at = html.indexOf(marker, at + 1)) {
            rows++;
        }
        return rows;
    }

    /** A two-node corridor way carrying {@code corridor_id}, added to the data set. */
    private static Way corridorWay(DataSet ds, String corridorId, double lat) {
        Node from = new Node(new LatLon(lat, -83.0));
        Node to = new Node(new LatLon(lat, -83.001));
        ds.addPrimitive(from);
        ds.addPrimitive(to);
        Way way = new Way();
        way.addNode(from);
        way.addNode(to);
        way.put("way_type", "corridor");
        way.put("corridor_id", corridorId);
        ds.addPrimitive(way);
        return way;
    }

    /**
     * A real JOSM SideButton with a name, standing in for one of JOSM's own.
     *
     * <p>An icon has to be ATTACHED to the action rather than named: JOSM's
     * {@code SideButton(Action)} throws {@code "No icon provided"} without one,
     * and the {@code SideButton(Action, imagename)} constructor takes the
     * non-optional {@code ImageProvider.get} path that throws
     * {@code JosmRuntimeException} on a miss - which is why the plugin resolves
     * its glyph optionally too. JOSM's own {@code validator} glyph is used here
     * because these buttons stand in for JOSM's, and it always resolves out of the
     * jar; the plugin's own glyph is not on this JVM's image search path.
     */
    private static org.openstreetmap.josm.gui.SideButton sideButton(String name) {
        NamedAction action = new NamedAction(name);
        org.openstreetmap.josm.tools.ImageResource glyph =
                new org.openstreetmap.josm.tools.ImageProvider("dialogs", "validator")
                        .setOptional(true)
                        .getResource();
        if (glyph != null) {
            glyph.attachImageIcon(action, true);
        }
        return new org.openstreetmap.josm.gui.SideButton(action);
    }

    /** A minimal Action with a name, for the sidebar-button measurement. */
    private static final class NamedAction extends javax.swing.AbstractAction {
        private static final long serialVersionUID = 1L;

        NamedAction(String name) {
            super(name);
        }

        @Override
        public void actionPerformed(java.awt.event.ActionEvent e) {
            // Never invoked: this Action exists to give the button a name.
        }
    }

    private static String pluginSourceCache;

    /** Every plugin source file, concatenated; see {@link HarnessPaths#pluginSources()}. */
    private static String readPluginSource() throws IOException {
        if (pluginSourceCache == null) {
            pluginSourceCache = HarnessPaths.pluginSources();
        }
        return pluginSourceCache;
    }

    /** Run something on the EDT and wait, the way a JOSM UI action would. */
    private static void onEdt(Runnable body) throws Exception {
        java.awt.EventQueue.invokeAndWait(body);
    }

    /** Run one whole validation pass, recording anything that escapes. */
    private static void runEveryTest(List<Test> tests, List<OsmPrimitive> primitives,
            List<String> escaped) {
        for (Test test : tests) {
            try {
                test.initialize();
            } catch (Exception ex) {
                // ApiCapabilitiesTest wants the network; irrelevant offline.
                continue;
            }
            try {
                test.startTest(NullProgressMonitor.INSTANCE);
                test.visit(primitives);
                test.endTest();
                for (TestError error : test.getErrors()) {
                    // Everything JOSM's Validation Results window then asks of
                    // an error, including the primitive-less whole-network ones.
                    error.getMessage();
                    error.getDescription();
                    error.getIgnoreGroup();
                    error.getIgnoreSubGroup();
                    error.getIgnoreState();
                    error.isFixable();
                }
            } catch (Exception | Error ex) {
                escaped.add(test.getClass().getSimpleName() + ": " + ex);
            } finally {
                try {
                    test.clear();
                } catch (Exception | Error ex) {
                    escaped.add(test.getClass().getSimpleName() + ".clear: " + ex);
                }
            }
        }
    }

    private static int loftFindingCount(Test loft) {
        return loft == null ? -1 : loft.getErrors().size();
    }

    /** Whether every primitive belongs to this data set - no orphans. */
    private static boolean allInDataSet(List<OsmPrimitive> primitives, DataSet ds) {
        for (OsmPrimitive primitive : primitives) {
            if (primitive.getDataSet() != ds || ds.getPrimitiveById(primitive) != primitive) {
                return false;
            }
        }
        return true;
    }

    /** JOSM's own dataset-membership assertion, per primitive. */
    private static boolean josmAcceptsAll(List<OsmPrimitive> primitives) {
        for (OsmPrimitive primitive : primitives) {
            try {
                // OsmPrimitive.referrers -> checkDataset, the exact call that
                // threw DataIntegrityProblemException on the owner's orphan.
                ((Node) primitive).getParentWays();
            } catch (Exception | Error ex) {
                return false;
            }
        }
        return true;
    }

    /**
     * Force the mirror to rebuild, the way a demand edit does.
     *
     * <p>The mirror rebuilds when what it holds no longer matches the file, so
     * this puts one flow object out of step with it - which is exactly the state
     * a write-demand call leaves, from the matcher's point of view - and then
     * asks for the refresh. The selection is deliberately left alone: the point
     * of the checks around this is that the REBUILD carries it across.
     */
    private static void forceMirrorRebuild(DemandMirrorLayer mirror) {
        List<OsmPrimitive> flows = DemandMirrorService.demandMirrorFlowObjects();
        flows.get(0).put("loft_harness_out_of_step", "true");
        DemandMirrorService.refreshDemandMirror();
    }

    /**
     * Copy sample_demo's network and config into a temp scenario folder.
     *
     * @return the copied {@code network/airspace_network.osm}
     */
    private static File copiedScenario(File source) throws IOException {
        File scenario = new File(System.getProperty("java.io.tmpdir"),
                "loft-validation-harness-scenario");
        for (String folder : new String[]{"network", "config"}) {
            File from = new File(source, folder);
            File to = new File(scenario, folder);
            to.mkdirs();
            File[] files = from.listFiles();
            if (files == null) {
                continue;
            }
            for (File file : files) {
                if (file.isFile()) {
                    java.nio.file.Files.copy(file.toPath(), new File(to, file.getName()).toPath(),
                            java.nio.file.StandardCopyOption.REPLACE_EXISTING);
                }
            }
        }
        return new File(new File(scenario, "network"), "airspace_network.osm");
    }

    /**
     * Copy one .osm into a scenario-shaped temp folder and return the copy.
     *
     * <p>A COPY, for the same reason copiedScenario makes one: the validator
     * writes the layer's snapshot over the layer's own file, so running the
     * harness against a tracked sample would leave it rewritten in JOSM's
     * serialization every time the suite ran.
     */
    private static File copiedFile(File source) throws IOException {
        File scenario = new File(System.getProperty("java.io.tmpdir"),
                "loft-validation-harness-severity");
        File network = new File(scenario, "network");
        network.mkdirs();
        File target = new File(network, source.getName());
        java.nio.file.Files.copy(source.toPath(), target.toPath(),
                java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        return target;
    }

    /** The real sample_demo network, read with JOSM's own reader. */
    private static OsmDataLayer realLayer(File file) throws Exception {
        try (java.io.FileInputStream in = new java.io.FileInputStream(file)) {
            return new OsmDataLayer(
                    org.openstreetmap.josm.io.OsmReader.parseDataSet(in, null),
                    file.getName(), file);
        }
    }

    /** A scenario-shaped temp folder: <dir>/network/airspace_network.osm. */
    private static File harnessDir() {
        File dir = new File(System.getProperty("java.io.tmpdir"), "loft-validation-harness");
        new File(dir, "network").mkdirs();
        new File(dir, "config").mkdirs();
        return dir;
    }

    private static void writeSampleDemand(File demand) {
        try (PrintWriter out = new PrintWriter(demand, StandardCharsets.UTF_8)) {
            out.println("<?xml version='1.0' encoding='utf-8'?>");
            out.println("<demand_config>");
            out.println("  <flows>");
            out.println("    <flow flow_id='f1' route='r1' arrival_model='poisson'"
                    + " arrival_rate_per_hour='24'/>");
            out.println("    <flow flow_id='f2' route='r2' arrival_model='uniform'"
                    + " arrival_rate_per_hour='8'/>");
            out.println("  </flows>");
            out.println("</demand_config>");
        } catch (IOException ex) {
            check("could write the harness demand file: " + ex, false);
        }
    }
}
