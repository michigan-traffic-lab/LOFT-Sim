package org.loftsim.edit;

import java.io.File;
import java.io.StringReader;
import java.lang.reflect.Field;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;

import org.openstreetmap.josm.data.coor.LatLon;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.validation.TestError;
import org.openstreetmap.josm.data.validation.tests.TagChecker;
import org.openstreetmap.josm.gui.progress.NullProgressMonitor;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPreset;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresetMenu;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresetReader;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresetSeparator;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresetType;
import org.openstreetmap.josm.gui.tagging.presets.TaggingPresets;
import org.openstreetmap.josm.spi.preferences.Config;
import org.openstreetmap.josm.spi.preferences.IBaseDirectories;
import org.openstreetmap.josm.spi.preferences.MemoryPreferences;

/**
 * MEASURES why JOSM reports "Presets do not contain property value", and proves
 * the fix on the real editor preset over the real sample_demo network.
 *
 * <h2>Why a probe and not a reading of the source</h2>
 * Two rounds of explanation for the owner's 59 {@code Presets do not contain
 * property value} findings were wrong, and both were wrong in the same way: they
 * reasoned about which file declares a value list instead of measuring what JOSM
 * does with a declaration. Nobody declares a value list for {@code altitude} -
 * not our preset, not JOSM's {@code data/defaultpresets.xml} - and the findings
 * appeared anyway. So this asks the jar.
 *
 * <h2>What the jar actually does (verified below, and in the bytecode)</h2>
 * <ol>
 *   <li>{@code TaggingPresets.cachePresetItem} does
 *       {@code PRESET_TAG_CACHE.putAll(item.key, item.getValues())} for every
 *       {@code KeyedItem}, and {@code MultiMap.putAll} goes through
 *       {@code computeIfAbsent}, so the KEY entry is created even when the value
 *       collection is empty.</li>
 *   <li>{@code TaggingPresets.isKeyInPresets(key)} is
 *       {@code PRESET_TAG_CACHE.get(key) != null}. Declaring a key therefore
 *       makes it "in presets" whatever its value list is.</li>
 *   <li>{@code items.Text.getValues()} returns
 *       {@code Collections.singleton(default_)} when the item carries a
 *       {@code default} attribute, and {@code Collections.emptyList()} when it
 *       does not. THIS is the mechanism: a free-text key with
 *       {@code default="0"} declares exactly ONE legal value, {@code "0"}, so
 *       every other authored altitude is "not in presets".</li>
 *   <li>{@code TagChecker.isTagIgnored} returns true when the preset value set
 *       exists and is EMPTY - so a {@code <text>} with no {@code default} opts
 *       the key out of value checking altogether. The owner's hypothesis (an
 *       empty collection registers the key and then every value trips) is right
 *       about the registration and wrong about the consequence: empty is the
 *       SAFE state, and {@code default=} is what breaks it.</li>
 *   <li>{@code ComboMultiSelect.getValues()} returns the individual list
 *       entries, and {@code TagChecker} compares the RAW tag value against them
 *       with no delimiter awareness. A {@code <multiselect>} key can therefore
 *       never carry a legal combination, which is the
 *       {@code vehicle_access=hybrid,quadrotor} row of the owner's screenshot.
 *       No preset attribute opts out of this - {@code values_searchable} exists
 *       but only feeds the preset search index, measured below.</li>
 *   <li>{@code TagChecker.initializeData} reads its ignore files from
 *       {@code Config.getPref().getList(PREF_SOURCES, DEFAULT_SOURCES)}, and an
 *       {@code E:<key>} line makes {@code isKeyIgnored} true. That is the one
 *       lever that works for a delimited key while keeping its picker.</li>
 * </ol>
 *
 * <p>The probe prints a truth table over controlled preset variants, then
 * measures the REAL preset and the REAL generated ignore file against the REAL
 * sample_demo network and asserts ZERO such findings - with a CONTROL that
 * drops the ignore file from the same run and must produce them again (62, as
 * it happens), so the zero cannot be an artefact of the harness measuring
 * nothing.
 */
public final class PresetValueProbe {

    /** JOSM's error code for "Presets do not contain property value". */
    private static final int INVALID_VALUE = 1202;
    /** JOSM's error code for "Presets do not contain property key". */
    private static final int INVALID_KEY = 1201;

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
            check("the probe itself ran to the end: " + ex, false);
            ex.printStackTrace(System.out);
        }
        System.out.println(failures == 0 ? "ALL PASS" : (failures + " FAILURES"));
        System.exit(failures == 0 ? 0 : 1);
    }

    private static File repoRoot() {
        return HarnessPaths.repoRoot();
    }

    private static File probeDir() {
        File dir = new File(System.getProperty("java.io.tmpdir"), "loft-preset-value-probe");
        dir.mkdirs();
        return dir;
    }

    private static void run() throws Exception {
        Config.setPreferencesInstance(new MemoryPreferences());
        HarnessPaths.configurePreferences();
        // TaggingPresetReader resolves its XML schema through Config.getUrls(),
        // which a running JOSM installs and a bare JVM does not.
        Config.setUrlsProvider(
                org.openstreetmap.josm.data.preferences.JosmUrls.getInstance());
        Config.setBaseDirectoriesProvider(new IBaseDirectories() {
            @Override
            public File getPreferencesDirectory(boolean c) {
                return probeDir();
            }

            @Override
            public File getUserDataDirectory(boolean c) {
                return probeDir();
            }

            @Override
            public File getCacheDirectory(boolean c) {
                return probeDir();
            }
        });
        // JOSM discards Severity.OTHER findings unless this is on, and
        // "Presets do not contain property value" IS Severity.OTHER. The
        // launcher seeds it, so the probe must too or it would measure zero for
        // the wrong reason.
        Config.getPref().putBoolean("validator.other", true);
        // A running JOSM always has a projection; a bare JVM does not, and
        // Territories projects its boundary geometry.
        org.openstreetmap.josm.data.projection.ProjectionRegistry.setProjection(
                org.openstreetmap.josm.data.projection.Projections
                        .getProjectionByCode("EPSG:3857"));
        // No icons. The probe measures keys and values, and JOSM's default
        // presets reference several hundred icons whose loading is pure cost
        // here - and any filesystem work a suite run does near the repo is work
        // that can be mistaken for a source change.
        TaggingPresetReader.setLoadIcons(false);
        // JOSM's own defaultpresets.xml carries region-scoped items, and
        // RegionSpecific.setRegions asks Territories for the known ISO codes.
        // Internal data only: no network.
        org.openstreetmap.josm.tools.Territories.initializeInternalData();

        // The preference key TagChecker reads its ignore sources from, MEASURED
        // rather than typed: the launcher writes this key, so a JOSM rename must
        // surface here and not in the owner's window.
        System.out.println("      TagChecker ignore-source preference key: "
                + TagChecker.PREF_SOURCES);
        check("the ignore-source preference key is a validator.TagChecker.* list",
                TagChecker.PREF_SOURCES.startsWith("validator.TagChecker."));
        check("JOSM's own ignore file is the documented resource URL",
                "resource://data/validator/ignoretags.cfg".equals(TagChecker.IGNORE_FILE));

        // ---- Part A: the truth table over controlled preset variants --------
        //
        // One key, one authored value, one declaration form per row. Every row
        // prints what the jar answers, so the mechanism is readable and not
        // inferred.
        System.out.println();
        System.out.println("      variant                              "
                + "keyInPresets values                 tagInPresets ignored findings");

        Variant absent = measure("key not declared at all",
                presetXml(""), "altitude", "30", null);
        Variant textWithDefault = measure("<text default=\"0\">",
                presetXml("<text key=\"altitude\" text=\"Altitude (m)\" default=\"0\"/>"),
                "altitude", "30", null);
        Variant textNoDefault = measure("<text> with no default",
                presetXml("<text key=\"altitude\" text=\"Altitude (m)\"/>"),
                "altitude", "30", null);
        Variant comboListing = measure("<combo> listing the value",
                presetXml("<combo key=\"altitude\" values=\"0,30\"/>"),
                "altitude", "30", null);
        Variant comboNotListing = measure("<combo> not listing the value",
                presetXml("<combo key=\"altitude\" values=\"0,10\"/>"),
                "altitude", "30", null);
        Variant comboUnsearchable = measure("<combo values_searchable=\"false\">",
                presetXml("<combo key=\"altitude\" values=\"0,10\""
                        + " values_searchable=\"false\"/>"),
                "altitude", "30", null);
        Variant textDefaultIgnored = measure("<text default=\"0\"> + E:altitude",
                presetXml("<text key=\"altitude\" text=\"Altitude (m)\" default=\"0\"/>"),
                "altitude", "30", ignoreFile("E:altitude"));
        Variant multiCombined = measure("<multiselect>, combined value",
                presetXml("<multiselect key=\"vehicle_access\""
                        + " values=\"all,quadrotor,fixed_wing,hybrid\" delimiter=\",\"/>"),
                "vehicle_access", "hybrid,quadrotor", null);
        Variant multiSingle = measure("<multiselect>, single listed value",
                presetXml("<multiselect key=\"vehicle_access\""
                        + " values=\"all,quadrotor,fixed_wing,hybrid\" delimiter=\",\"/>"),
                "vehicle_access", "quadrotor", null);
        Variant multiIgnored = measure("<multiselect> + E:vehicle_access",
                presetXml("<multiselect key=\"vehicle_access\""
                        + " values=\"all,quadrotor,fixed_wing,hybrid\" delimiter=\",\"/>"),
                "vehicle_access", "hybrid,quadrotor", ignoreFile("E:vehicle_access"));
        // ---- the CLASS DISCRIMINATOR rows ----------------------------------
        //
        // A <key key="node_type" value="vertiport"/> is what an object-palette
        // item uses to stamp its class, and it registers that ONE value. So the
        // set of legal node_type values is the set of values the palette's items
        // declare - which is why deleting the Waypoint item made all 54
        // waypoint nodes of sample_demo "not in presets" at a stroke (measured:
        // 0 -> 54). node_type must NOT be exempted wholesale with "E:node_type":
        // there the closed list is doing real work, and it is what catches a
        // mistyped "Waypoint". The lever that fits is a TAG-scoped ignore line,
        // and which prefix carries a key=value payload is MEASURED here. It is
        // not "E:": that one is key-scoped, and "E:node_type=waypoint" leaves
        // the finding in place (row below). JOSM's own
        // data/validator/ignoretags.cfg header documents "K:" as the tag-scoped
        // form, and the rows below are what confirm it on this jar.
        Variant keyValueUndeclared = measure("<key> not declaring the value",
                presetXml("<key key=\"node_type\" value=\"vertiport\"/>"),
                "node_type", "waypoint", null);
        Variant keyValueEIgnored = measure("...+ E:node_type=waypoint (wrong prefix)",
                presetXml("<key key=\"node_type\" value=\"vertiport\"/>"),
                "node_type", "waypoint", ignoreFile("E:node_type=waypoint"));
        Variant keyValueIgnored = measure("...+ K:node_type=waypoint",
                presetXml("<key key=\"node_type\" value=\"vertiport\"/>"),
                "node_type", "waypoint", ignoreFile("K:node_type=waypoint"));
        Variant keyValueStillChecked = measure("...same file, a MISTYPED value",
                presetXml("<key key=\"node_type\" value=\"vertiport\"/>"),
                "node_type", "Waypoint", ignoreFile("K:node_type=waypoint"));

        System.out.println();
        // The rows that establish the mechanism. Each is an assertion, so a JOSM
        // upgrade that changes any of them fails the suite instead of quietly
        // changing what the owner sees.
        check("an UNDECLARED key is not in presets, and draws a KEY finding, not a value one",
                !absent.keyInPresets && absent.invalidValue == 0 && absent.invalidKey == 1);
        check("THE MECHANISM: <text default=\"0\"> declares exactly the one value \"0\"",
                textWithDefault.keyInPresets
                        && textWithDefault.values.equals(Set.of("0")));
        check("...so every other authored value draws \"not in presets\"",
                textWithDefault.invalidValue == 1 && !textWithDefault.tagInPresets);
        check("a <text> with NO default declares an EMPTY value set",
                textNoDefault.keyInPresets && textNoDefault.values.isEmpty());
        check("...and an empty set means the key is IGNORED, so zero findings",
                textNoDefault.ignored && textNoDefault.invalidValue == 0);
        check("a <combo> that lists the value is clean, but the list is closed",
                comboListing.invalidValue == 0 && comboListing.values.contains("30"));
        check("a <combo> that does not list it draws the finding",
                comboNotListing.invalidValue == 1);
        check("values_searchable=\"false\" changes NOTHING: it feeds the preset search only",
                comboUnsearchable.invalidValue == comboNotListing.invalidValue
                        && comboUnsearchable.values.equals(comboNotListing.values));
        check("an E: ignore-file line silences the value check and keeps the default",
                textDefaultIgnored.values.equals(Set.of("0"))
                        && textDefaultIgnored.ignored
                        && textDefaultIgnored.invalidValue == 0);
        check("a <multiselect> COMBINATION is never in presets - no delimiter awareness",
                multiCombined.keyInPresets && !multiCombined.tagInPresets
                        && multiCombined.invalidValue == 1);
        check("...while a single listed token is clean, which is why it looked random",
                multiSingle.invalidValue == 0);
        check("...and only an E: line can fix the combination case",
                multiIgnored.invalidValue == 0);
        check("a <key> registers exactly its own value, so any other is 'not in presets'",
                keyValueUndeclared.keyInPresets
                        && keyValueUndeclared.values.equals(Set.of("vertiport"))
                        && keyValueUndeclared.invalidValue == 1);
        check("E: is KEY-scoped, so E:<key>=<value> does nothing at all",
                !keyValueEIgnored.ignored && keyValueEIgnored.invalidValue == 1);
        check("THE TAG-SCOPED LEVER: K:<key>=<value> silences that one tag",
                keyValueIgnored.ignored && keyValueIgnored.invalidValue == 0);
        // ...and ONLY that tag. The mistyped spelling is NOT ignored, and it
        // still draws a finding - but through the spell-check path rather than
        // INVALID_VALUE, which is the whole point of "K:" also seeding the
        // dictionary: JOSM offers the correct spelling instead of just saying
        // the value is unknown. Measured, because "still reported as 1202" was
        // the guess and it was wrong.
        check("...and ONLY that tag: a mistyped value is not ignored",
                !keyValueStillChecked.ignored);
        check("...and it still draws a finding, via the spell-check path: "
                        + keyValueStillChecked.total + " finding(s)",
                keyValueStillChecked.total >= 1);

        // ---- Part B: the real preset over the real network -------------------
        //
        // THE ACCEPTANCE MEASUREMENT. The editor preset as committed, plus
        // JOSM's own default presets (which is what the launcher loads), plus
        // the ignore file the launcher derives from the preset, over every
        // primitive of the real sample_demo network and its CNS layer.
        System.out.println();
        File preset = new File(repoRoot(), "josm/presets/loft_airspace_presets.xml");
        check("the editor preset is where the probe expects it", preset.isFile());
        String presetText = Files.readString(preset.toPath());
        // The file the LAUNCHER registers, not a copy this probe made up:
        // dev-tools/generate_schema.py writes it beside the preset it derives it
        // from, and the launcher (loft_edit.launcher.josm) points
        // validator.TagChecker.source at it.
        File ignoreCfg = new File(repoRoot(),
                "josm/validator/loft_airspace.ignoretags.cfg");
        check("the generated ignore file is where the launcher points",
                ignoreCfg.isFile());
        check("...and carries the header parseSource switches mode on",
                Files.readString(ignoreCfg.toPath()).startsWith("# JOSM IgnoreTags"));

        List<OsmPrimitive> scenario = new ArrayList<>();
        for (String name : new String[]{"airspace_network.osm", "infrastructure.osm"}) {
            File osm = new File(new File(HarnessPaths.sampleDemo(), "network"), name);
            check("sample_demo ships " + name, osm.isFile());
            try (java.io.FileInputStream in = new java.io.FileInputStream(osm)) {
                scenario.addAll(org.openstreetmap.josm.io.OsmReader.parseDataSet(in, null)
                        .allNonDeletedPrimitives());
            }
        }
        check("the probe has real objects to measure: " + scenario.size(),
                scenario.size() > 50);

        Measurement real = measureFindings(
                List.of("resource://data/defaultpresets.xml", preset.toURI().toString()),
                ignoreCfg, scenario);
        System.out.println("      real preset + derived ignore file: "
                + real.invalidValue + " value finding(s), "
                + real.invalidKey + " key finding(s)");
        for (String detail : real.details) {
            System.out.println("        " + detail);
        }
        check("ACCEPTANCE: zero \"Presets do not contain property value\" on sample_demo: "
                        + real.invalidValue,
                real.invalidValue == 0);
        check("...and zero \"Presets do not contain property key\" either: "
                        + real.invalidKey,
                real.invalidKey == 0);

        // THE CONTROL. Without the ignore file the very same run must produce
        // them again - otherwise this measurement proves nothing and a
        // regression would pass silently.
        Measurement control = measureFindings(
                List.of("resource://data/defaultpresets.xml", preset.toURI().toString()),
                null, scenario);
        System.out.println("      CONTROL, no ignore file: "
                + control.invalidValue + " value finding(s)");
        check("CONTROL: without the ignore file the findings come back: "
                        + control.invalidValue,
                control.invalidValue > 0);
        check("...so the zero above is the ignore file's doing, not an empty run",
                control.invalidValue > real.invalidValue);

        // And the second control: the shipped ignore file must be DERIVED from
        // the preset, i.e. it must name every free-value and delimited key the
        // preset declares. A hand-maintained list would drift the moment a key
        // was added, and the owner would see the findings come back one key at a
        // time. This is an INDEPENDENT reading of the preset - a cross-check of
        // the generator's claim, not a second producer of the file.
        Set<String> derived = new TreeSet<>();
        for (String line : Files.readString(ignoreCfg.toPath()).split("\n")) {
            if (line.startsWith("E:")) {
                derived.add(line.substring(2).trim());
            }
        }
        System.out.println("      derived ignore keys: " + derived);
        check("the derived ignore file covers the free-numeric key the owner hit",
                derived.contains("altitude"));
        check("...and the delimited key the owner hit",
                derived.contains("vehicle_access"));
        // containsAll, not equals: the file has a SECOND block since the owner's
        // UI-simplification round deleted the Demand preset category. The
        // demand flow keys used to be declared by a reference-only preset item;
        // now nothing declares them, so they are ignored BY KEY instead
        // (generate_schema.demand_flow_ignore_keys). The cross-check that
        // matters is unchanged - no free-value preset key may be missing - and
        // the zero-key-findings acceptance above is what proves the second
        // block does its job.
        check("...and it is derived, not a fixed list: every <text>/<multiselect> key is in it",
                derived.containsAll(freeValueKeys(presetText)));

        // ---- Part C: the route-authoring hint names a real preset ------------
        //
        // HelpLinks.ROUTE_AUTHORING_HINT is the one sentence every dialog uses
        // to say where routes are authored. Read the shipped preset with JOSM's
        // own reader and require a RELATION item named ROUTE_PRESET_ITEM under
        // the group ROUTE_PRESET_GROUP, so renaming either one in
        // generate_schema.py fails here instead of stranding a reader. Compared
        // on the plain `name` field: getRawName() is the whole slash-joined
        // path ("LOFT-Edit Objects/Route/Route").
        System.out.println();
        System.out.println("      route-authoring hint: " + HelpLinks.ROUTE_AUTHORING_HINT);
        TaggingPreset routeItem = null;
        for (TaggingPreset item : TaggingPresetReader.readAll(preset.toURI().toString(), false)) {
            if (item instanceof TaggingPresetMenu || item instanceof TaggingPresetSeparator
                    || !HelpLinks.ROUTE_PRESET_ITEM.equals(item.name)
                    || item.types == null || !item.types.contains(TaggingPresetType.RELATION)) {
                continue;
            }
            for (TaggingPresetMenu group = item.group; group != null; group = group.group) {
                if (HelpLinks.ROUTE_PRESET_GROUP.equals(group.name)) {
                    routeItem = item;
                }
            }
        }
        check("the route hint names a real relation item inside its group: "
                        + HelpLinks.ROUTE_PRESET_PATH,
                routeItem != null);
        // ...and the WHOLE menu path, not just the outer group: the item sits in
        // a Route sub-group, and a path that stops at that sub-group (as the hint
        // once did) leaves the reader one click short.
        String menuPath = routeItem == null ? null
                : "Presets > " + routeItem.getRawName().replace("/", " > ");
        check("the route hint's preset path is the item's full menu path: " + menuPath,
                HelpLinks.ROUTE_PRESET_PATH.equals(menuPath));
    }

    /** One row of the truth table. */
    private static final class Variant {
        boolean keyInPresets;
        Set<String> values = Set.of();
        boolean tagInPresets;
        boolean ignored;
        int invalidValue;
        int invalidKey;
        int total;
    }

    /** The finding counts of one TagChecker run. */
    private static final class Measurement {
        int invalidValue;
        int invalidKey;
        /** Every TestError, whatever its code. */
        int total;
        List<String> details = new ArrayList<>();
    }

    /** A single-item probe preset carrying {@code item} plus a control key. */
    private static String presetXml(String item) {
        return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
                + "<presets xmlns=\"http://josm.openstreetmap.de/tagging-preset-1.0\">\n"
                + "  <item name=\"Probe\" type=\"node\">\n"
                + "    <key key=\"probe\" value=\"yes\"/>\n"
                + "    " + item + "\n"
                + "  </item>\n"
                + "</presets>\n";
    }

    /** An ignore file holding exactly these lines, as a source URL. */
    private static File ignoreFile(String... lines) throws Exception {
        File file = new File(probeDir(), "probe-ignore-"
                + Integer.toHexString(String.join("\n", lines).hashCode()) + ".cfg");
        // The header is LOAD-BEARING, and measured: TagChecker.parseSource
        // switches parsing mode on it, and an ignore file that does not start
        // with "# JOSM IgnoreTags" is fed to the SPELLCHECKER instead - which is
        // exactly what this probe measured on its first run, one "Invalid
        // spellcheck line: E:altitude" per entry and the findings still there.
        StringBuilder text = new StringBuilder("# JOSM IgnoreTags\n; probe\n");
        for (String line : lines) {
            text.append(line).append('\n');
        }
        Files.write(file.toPath(), text.toString().getBytes(StandardCharsets.UTF_8));
        return file;
    }

    /** Every {@code <text>} / {@code <multiselect>} key the preset declares. */
    private static Set<String> freeValueKeys(String presetText) {
        Set<String> keys = new TreeSet<>();
        java.util.regex.Matcher matcher = java.util.regex.Pattern
                .compile("<(text|multiselect)\\s[^>]*?key=\"([^\"]+)\"")
                .matcher(presetText);
        while (matcher.find()) {
            keys.add(matcher.group(2));
        }
        return keys;
    }

    /** Measure one preset variant against one tag. */
    private static Variant measure(String label, String presetText, String key,
            String value, File ignore) throws Exception {
        File file = new File(probeDir(),
                "probe-" + label.replaceAll("[^A-Za-z0-9]", "") + ".xml");
        Files.write(file.toPath(), presetText.getBytes(StandardCharsets.UTF_8));

        Node node = new Node(new LatLon(42.3, -83.7));
        node.put("probe", "yes");
        node.put(key, value);
        DataSet ds = new DataSet();
        ds.addPrimitive(node);

        Measurement counts = measureFindings(List.of(file.toURI().toString()), ignore,
                List.of(node));
        Variant variant = new Variant();
        variant.keyInPresets = TaggingPresets.isKeyInPresets(key);
        variant.values = new TreeSet<>(TaggingPresets.getPresetValues(key));
        variant.tagInPresets = TagChecker.isTagInPresets(key, value);
        variant.ignored = TagChecker.isTagIgnored(key, value);
        variant.invalidValue = counts.invalidValue;
        variant.invalidKey = counts.invalidKey;
        variant.total = counts.total;
        System.out.printf(Locale.ROOT, "      %-36s %-12s %-21s %-12s %-7s %d%n",
                label, variant.keyInPresets, variant.values, variant.tagInPresets,
                variant.ignored, variant.invalidValue);
        return variant;
    }

    /**
     * Load these preset sources and ignore file, run JOSM's own TagChecker over
     * these primitives, and count its preset findings.
     */
    private static Measurement measureFindings(List<String> presetSources, File ignore,
            Collection<OsmPrimitive> primitives) throws Exception {
        resetPresetCaches();
        List<String> sources = new ArrayList<>();
        sources.add(TagChecker.IGNORE_FILE);
        sources.add(TagChecker.SPELL_FILE);
        if (ignore != null) {
            sources.add(ignore.toURI().toString());
        }
        Config.getPref().putList(TagChecker.PREF_SOURCES, sources);

        Collection<TaggingPreset> presets = new ArrayList<>();
        for (String source : presetSources) {
            if (source.startsWith("resource://")) {
                presets.addAll(TaggingPresetReader.readAll(source, false));
            } else {
                presets.addAll(TaggingPresetReader.readAll(
                        new StringReader(Files.readString(new File(java.net.URI.create(source))
                                .toPath())), false));
            }
        }
        TaggingPresets.addTaggingPresets(presets);
        // addTaggingPresets does NOT populate the value cache; cachePresets is
        // what readFromPreferences calls, and it is the cache every answer here
        // comes out of.
        TaggingPresets.cachePresets(presets);

        TagChecker checker = new TagChecker();
        checker.initialize();
        checker.startTest(NullProgressMonitor.INSTANCE);
        checker.visit(new ArrayList<>(primitives));
        checker.endTest();

        Measurement counts = new Measurement();
        for (TestError error : checker.getErrors()) {
            counts.total++;
            if (error.getCode() == INVALID_VALUE) {
                counts.invalidValue++;
                counts.details.add("[value] " + error.getDescription());
            } else if (error.getCode() == INVALID_KEY) {
                counts.invalidKey++;
                counts.details.add("[key] " + error.getDescription());
            }
        }
        checker.clear();
        return counts;
    }

    /**
     * Clear JOSM's preset caches between variants.
     *
     * <p>{@code TaggingPresets.destroy()} would do it, but it reaches for
     * {@code MainApplication.getToolbar()} and the layer manager, which is a UI
     * dependency a measurement should not carry. The three static caches are
     * cleared directly instead - the same three {@code destroy()} clears.
     */
    private static void resetPresetCaches() throws Exception {
        clearStatic("TAGGING_PRESETS");
        clearStatic("PRESET_TAG_CACHE");
        clearStatic("PRESET_ROLE_CACHE");
    }

    private static void clearStatic(String name) throws Exception {
        Field field = TaggingPresets.class.getDeclaredField(name);
        field.setAccessible(true);
        Object value = field.get(null);
        value.getClass().getMethod("clear").invoke(value);
    }
}
