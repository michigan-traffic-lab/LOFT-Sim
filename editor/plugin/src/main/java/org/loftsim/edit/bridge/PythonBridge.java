package org.loftsim.edit.bridge;

import java.io.BufferedReader;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.function.BooleanSupplier;

import javax.swing.SwingUtilities;

import org.openstreetmap.josm.spi.preferences.Config;

import org.loftsim.edit.LoftEditPlugin;
import org.loftsim.edit.PluginState;
import org.loftsim.edit.validation.MessageEntry;

/**
 * Runs the Python side ({@code python -m loft_edit <subcommand> ...}) and resolves the
 * interpreter, working directory, schema and icon the launcher hands over through JOSM
 * preferences.
 */
public final class PythonBridge {
    private PythonBridge() {
    }

    /**
     * The exit code {@link #runOne(List, List)} reports for a {@code validate}
     * run that never got as far as validating: the process exited 1 but printed
     * neither a {@code LOFTMSG} line nor an {@code AIRSPACE_VALIDATION_REPORT}
     * line. Same value as a process that could not be started at all.
     */
    public static final int VALIDATOR_DID_NOT_RUN = 2;

    /** Whether the last {@link #collectValidatorFindings()} could not run the validator. */
    private static volatile boolean lastValidationFailed;

    /**
     * True when the most recent {@link #collectValidatorFindings()} could not run
     * the validator, so its empty finding list means "no result", not "no
     * findings". The summary notification reads it so a failed run is never
     * announced as "0 error(s)".
     */
    public static boolean lastValidationFailed() {
        return lastValidationFailed;
    }

    /**
     * Run the Python validator over the resolved airspace network layer and
     * return its findings.
     *
     * <p>Called from {@link LoftValidationTest#startTest} on JOSM's validation
     * worker, never on the EDT: it blocks on a subprocess. Python remains the
     * only implementation of the checks - this method neither re-checks nor
     * second-guesses anything, it just runs the tool and parses LOFTMSG.
     *
     * <p>The tool reads a FILE, so the layer is written to its own file first
     * when it has unsaved edits. That is the same "the tools see what you see"
     * rule every other LOFT action follows, and it is why validation only runs
     * on a saved layer.
     *
     * <p>Returns an empty list - not an error - when no airspace network layer
     * is open at all, so the test can be left enabled while editing unrelated
     * OSM data.
     */
    public static List<MessageEntry> collectValidatorFindings() {
        lastValidationFailed = false;
        // The NETWORK layer, never the active one; see networkDataSet().
        if (NetworkLayers.networkDataSet() == null) {
            return List.of();
        }
        // No panel refresh: this runs on JOSM's validation worker, and
        // refreshing the Demand panel would rebuild the demand mirror's DataSet
        // under a validation run that has already snapshotted its primitives.
        // See NetworkLayers.requireCurrentLayerFile(boolean).
        File network = NetworkLayers.requireCurrentLayerFile(false);
        if (network == null) {
            return List.of();
        }
        if (!LayerSnapshots.snapshotOpenScenarioLayerIfModified(network, "infrastructure.osm")) {
            return List.of();
        }
        List<String> args = new ArrayList<>();
        args.add("validate");
        args.add(network.getAbsolutePath());
        args.add("--lines");
        args.add("--html-report");
        args.add(LayerSnapshots.validationReportPath(network).getAbsolutePath());
        // NO --additional-file / --demand-file here, deliberately.
        //
        // This used to add them whenever config/additional.xml and
        // config/demand_config.xml EXISTED, which is a second implementation of
        // "what does this scenario load" and answers a different question from
        // the one the simulator asks. The simulator reads
        // config/simulation_config.xml and opens input/additional_file only when
        // that option is non-empty: the simulator's tests/data/case_study ships a
        // complete additional.xml with network_smoothing enabled="true" and an
        // <additional_file value=""/> that deliberately never loads it, and
        // every published number for that scenario was flown on the authored
        // polyline. Passing the file because it is on disk would have made JOSM
        // report curvature on a smoothed shape that scenario does not fly.
        //
        // The validate subcommand of the loft_edit package resolves both inputs
        // from the declaration instead, through the simulator's own config loader.
        List<MessageEntry> findings = new ArrayList<>();
        int code = PythonBridge.runOne(args, findings);
        // Exit code 1 means "hard errors found", which is a RESULT, not a
        // failure: the findings are in the list and belong in the window.
        // runOne only lets a 1 through when the validator printed its report
        // or a finding; an interpreter without the loft_edit package also
        // exits 1, and that comes back as VALIDATOR_DID_NOT_RUN instead.
        if (code != 0 && code != 1) {
            lastValidationFailed = true;
            Log.appendValidation("validator exited with code " + code);
            Log.notify("Airspace command failed: LOFT validation could not run, so no findings"
                    + " were produced. See the JOSM log (Help > Show Status Report).");
        }
        return findings;
    }

    /** The interpreter that runs {@code -m loft_edit}. */
    public static final String PREF_PYTHON = "loft.edit.python";
    /** The LOFT-Edit folder ({@code editor/}): the working directory of every subprocess, and the
     *  root the resource fallbacks below resolve against. */
    public static final String PREF_REPO = "loft.edit.repo";
    /** Absolute path of the {@code airspace_schema.json} the launcher staged. */
    public static final String PREF_SCHEMA = "loft.edit.schema";
    /** Absolute path of the 256 px application icon. */
    public static final String PREF_ICON = "loft.edit.icon";

    /** The Python package the plugin drives; every command is {@code python -m loft_edit ...}. */
    public static final String PYTHON_MODULE = "loft_edit";

    /** Where the schema lives when the launcher does not say ({@link #PREF_SCHEMA}). */
    static final String SCHEMA_FALLBACK = "src/loft_edit/resources/schema/airspace_schema.json";
    /** Where the icon lives when the launcher does not say ({@link #PREF_ICON}). */
    static final String ICON_FALLBACK = "src/loft_edit/resources/icons/loft-edit-256.png";

    public static File repoRoot() {
        String configured = Config.getPref().get(PREF_REPO, "");
        if (!configured.isBlank()) {
            return new File(configured);
        }
        return new File(System.getProperty("user.dir", "."));
    }

    /**
     * The generated schema file: the launcher's {@code loft.edit.schema} preference,
     * else the package resource under the repository.
     */
    public static File schemaFile() {
        return configuredFile(PREF_SCHEMA, SCHEMA_FALLBACK);
    }

    /**
     * The 256 px application icon: the launcher's {@code loft.edit.icon} preference,
     * else the package resource under the repository.
     */
    public static File iconFile() {
        return configuredFile(PREF_ICON, ICON_FALLBACK);
    }

    private static File configuredFile(String preference, String fallbackRelativeToRepo) {
        String configured = Config.getPref() == null ? "" : Config.getPref().get(preference, "");
        if (configured != null && !configured.isBlank()) {
            return new File(configured);
        }
        return new File(repoRoot(), fallbackRelativeToRepo.replace("/", File.separator));
    }

    static String python() {
        String configured = Config.getPref().get(PREF_PYTHON, "");
        if (!configured.isBlank()) {
            return configured;
        }
        return "python";
    }

    public static void run(List<String> args) {
        runChained(List.of(args));
    }

    public static void runChained(List<List<String>> commands) {
        runChainedAndThen(commands, null);
    }

    public static void runWithSavedCurrentNetwork(
            File network,
            List<List<String>> commands,
            Runnable afterSuccess) {
        if (!LayerSnapshots.snapshotCurrentNetworkIfNeeded(network)) {
            return;
        }
        runChainedAndThen(commands, afterSuccess);
    }

    private static void runChainedAndThen(List<List<String>> commands, Runnable afterSuccess) {
        BooleanSupplier success = null;
        if (afterSuccess != null) {
            success = () -> {
                afterSuccess.run();
                return true;
            };
        }
        runChainedAndThen(commands, success, null);
    }

    private static void runChainedAndThen(
            List<List<String>> commands,
            BooleanSupplier afterSuccess,
            Runnable afterFailure) {
        LoftEditPlugin.showPanel();
        PluginState.refreshSidePanels();
        Thread worker = new Thread(() -> {
            for (List<String> args : commands) {
                int code = runOne(args);
                if (code != 0) {
                    if (!args.isEmpty() && "validate".equals(args.get(0)) && code == 1) {
                        Log.appendValidation("Validation completed with hard errors. Open the report for details.");
                        continue;
                    }
                    Log.append("Command failed with exit code " + code + ".");
                    if (afterFailure != null) {
                        afterFailure.run();
                    }
                    Log.notify("Airspace command failed. See the JOSM log (Help > Show Status Report).");
                    return;
                }
            }
            if (afterSuccess != null && !afterSuccess.getAsBoolean()) {
                SwingUtilities.invokeLater(PluginState::refreshSidePanels);
                return;
            }
            SwingUtilities.invokeLater(() -> {
                PluginState.refreshSidePanels();
            });
            Log.notify("Airspace command completed.");
        }, "loft-edit-worker");
        worker.setDaemon(true);
        worker.start();
    }

    public static int runOne(List<String> args) {
        return runOne(args, null);
    }

    /** The full command line for one subcommand invocation; see {@link #runOne(List, List)}. */
    public static List<String> commandLine(List<String> args) {
        List<String> cmd = new ArrayList<>();
        cmd.add(python());
        cmd.add("-m");
        cmd.add(PYTHON_MODULE);
        cmd.addAll(args);
        return cmd;
    }

    /**
     * Run one {@code python -m loft_edit} command, streaming its output to the log.
     *
     * <p>The command line is {@code [python, "-m", "loft_edit", <subcommand>, args...]},
     * run with the repository ({@link #repoRoot()}) as its working directory. The
     * subcommands and their flags - {@code validate}, {@code write-demand},
     * {@code write-additional}, {@code export-smoothing-preview},
     * {@code write-sim-config}, {@code export-package} - are the Python package's
     * command-line contract.
     *
     * <p>For {@code validate}, exit code 1 means "hard errors found" only when
     * the run printed a {@code LOFTMSG} or {@code AIRSPACE_VALIDATION_REPORT}
     * line (every in-plugin caller passes {@code --lines} and
     * {@code --html-report}, so a completed run always prints one). An
     * interpreter without the package ({@code No module named loft_edit}) or a
     * crash before the report also exits 1; that is returned as
     * {@link #VALIDATOR_DID_NOT_RUN} so it is reported as a failure rather than
     * as a clean result.
     *
     * @param findings when non-null, LOFTMSG lines are parsed into it
     *                 instead of being logged as text. This is the seam the
     *                 native validator test collects findings through; the
     *                 LOFTMSG wire format itself is unchanged.
     */
    public static int runOne(List<String> args, List<MessageEntry> findings) {
        List<String> cmd = commandLine(args);
        boolean validationCommand = !args.isEmpty() && "validate".equals(args.get(0));
        if (validationCommand) {
            Log.appendValidation("$ " + String.join(" ", cmd));
        } else {
            Log.append("$ " + String.join(" ", cmd));
        }
        ProcessBuilder pb = new ProcessBuilder(cmd);
        pb.directory(repoRoot());
        pb.redirectErrorStream(true);
        boolean sawValidatorOutput = false;
        try {
            Process process = pb.start();
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                    process.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    if (line.startsWith("LOFTMSG\t")) {
                        // LOFTMSG\tlevel\tobject\tmessage[\tfix] - the
                        // optional fifth column is the quick-fix spec.
                        String[] parts = line.split("\t", 5);
                        if (parts.length >= 4) {
                            sawValidatorOutput = true;
                            if (findings != null) {
                                findings.add(new MessageEntry(parts[1], parts[2], parts[3],
                                        parts.length == 5 ? parts[4] : ""));
                            }
                            continue;
                        }
                    }
                    if (line.startsWith("AIRSPACE_VALIDATION_REPORT\t")) {
                        String[] parts = line.split("\t", 2);
                        if (parts.length == 2) {
                            sawValidatorOutput = true;
                            PluginState.lastValidationReport = new File(parts[1]);
                            Log.appendValidation("Validation report: " + PluginState.lastValidationReport.getAbsolutePath());
                            continue;
                        }
                    }
                    if (validationCommand) {
                        Log.appendValidation(line);
                    } else {
                        Log.append(line);
                    }
                }
            }
            int code = process.waitFor();
            if (validationCommand && code == 1 && !sawValidatorOutput) {
                Log.appendValidation("Failed to run command: the validator exited with code 1"
                        + " without printing a report or a finding, so it did not run."
                        + " Check that '" + python() + " -m " + PYTHON_MODULE
                        + "' works (loft-edit-launch sets " + PREF_PYTHON + ").");
                return VALIDATOR_DID_NOT_RUN;
            }
            return code;
        } catch (IOException ex) {
            if (validationCommand) {
                Log.appendValidation("Failed to run command: " + ex.getMessage());
            } else {
                Log.append("Failed to run command: " + ex.getMessage());
            }
            return 2;
        } catch (InterruptedException ex) {
            Thread.currentThread().interrupt();
            if (validationCommand) {
                Log.appendValidation("Command interrupted.");
            } else {
                Log.append("Command interrupted.");
            }
            return 130;
        }
    }
}
