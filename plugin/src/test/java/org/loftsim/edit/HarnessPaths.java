package org.loftsim.edit;

import java.io.File;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.stream.Stream;

import org.openstreetmap.josm.spi.preferences.Config;

import org.loftsim.edit.bridge.PythonBridge;

/**
 * Where the runtime harnesses find the repository's files.
 *
 * <p>Every harness runs with the repository root as its working directory
 * ({@code user.dir}), which is also what {@code tests/test_josm_plugin_runtime.py}
 * and {@code plugin/build_plugin.py --test} arrange. The plugin itself learns
 * its paths from JOSM preferences the launcher writes; a harness has no
 * launcher, so {@link #configurePreferences()} writes the same preferences into
 * the in-memory preference store a harness installs first.
 */
public final class HarnessPaths {
    private HarnessPaths() {
    }

    /** The repository root: the harness's working directory. */
    public static File repoRoot() {
        return new File(System.getProperty("user.dir"));
    }

    /**
     * The generated schema, as the Python package ships it
     * ({@code dev-tools/generate_schema.py} writes it there).
     */
    public static File schemaFile() {
        return repoFile("src/loft_edit/resources/schema/airspace_schema.json");
    }

    /** The sample scenario the acceptance measurements run against. */
    public static File sampleDemo() {
        return repoFile("examples/sample_demo");
    }

    /**
     * A committed test network under {@code tests/fixtures/}, e.g.
     * {@code broken_airspace_network.osm}, whose whole job is carrying defects.
     */
    public static File fixture(String name) {
        return repoFile("tests/fixtures/" + name);
    }

    /**
     * The interpreter the harness hands the plugin for {@code python -m loft_edit}:
     * the {@code LOFT_EDIT_PYTHON} environment variable when the test runner set it
     * (both {@code tests/test_josm_plugin_runtime.py} and
     * {@code plugin/build_plugin.py --test} pass their own interpreter and put
     * {@code src/} on {@code PYTHONPATH}), else whatever {@code python} is on the PATH.
     */
    public static String python() {
        String configured = System.getenv("LOFT_EDIT_PYTHON");
        return configured == null || configured.isBlank() ? "python" : configured.trim();
    }

    /**
     * Point the plugin at the same files: the preferences the launcher would
     * write. Call AFTER {@code Config.setPreferencesInstance(...)}.
     */
    public static void configurePreferences() {
        Config.getPref().put(PythonBridge.PREF_REPO, repoRoot().getAbsolutePath());
        Config.getPref().put(PythonBridge.PREF_SCHEMA, schemaFile().getAbsolutePath());
        Config.getPref().put(PythonBridge.PREF_PYTHON, python());
    }

    /** The plugin's main sources, concatenated, for the few text-level checks. */
    public static String pluginSources() throws IOException {
        Path root = repoRoot().toPath().resolve("plugin").resolve("src").resolve("main").resolve("java");
        StringBuilder all = new StringBuilder();
        List<Path> files = new ArrayList<>();
        try (Stream<Path> walk = Files.walk(root)) {
            walk.filter(path -> path.toString().endsWith(".java")).sorted().forEach(files::add);
        }
        for (Path file : files) {
            all.append(Files.readString(file, StandardCharsets.UTF_8)).append('\n');
        }
        return all.toString();
    }

    private static File repoFile(String relative) {
        return new File(repoRoot(), relative.replace("/", File.separator));
    }
}
