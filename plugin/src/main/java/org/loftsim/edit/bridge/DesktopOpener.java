package org.loftsim.edit.bridge;

import java.awt.Desktop;
import java.io.File;
import java.io.IOException;
import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

import javax.swing.Action;

import org.loftsim.edit.PluginState;

/**
 * Opens files and folders with the operating system.
 */
public final class DesktopOpener {
    private DesktopOpener() {
    }

    public static void openLastValidationReport(File fallback) {
        File report = PluginState.lastValidationReport != null && PluginState.lastValidationReport.isFile()
                ? PluginState.lastValidationReport
                : fallback;
        if (report == null || !report.isFile()) {
            Log.notify("Run Validate Current Layer first to generate a validation report.");
            return;
        }
        if (openFile(report)) {
            Log.append("Opened validation report: " + report.getAbsolutePath());
            return;
        }
        Log.append("Failed to open validation report directly; opening containing folder: " + report.getAbsolutePath());
        openFolder(report.getParentFile());
        Log.notify("Could not open the report directly, so the validation folder was opened.");
    }

    /** Open a folder in the OS file manager. The only caller is the
     *  validation-report opener's fallback path; the deleted Open Output
     *  Folder menu item was the other one. */
    static void openFolder(File folder) {
        folder.mkdirs();
        List<String> cmd;
        if (System.getProperty("os.name", "").toLowerCase().contains("mac")) {
            cmd = List.of("open", folder.getAbsolutePath());
        } else if (System.getProperty("os.name", "").toLowerCase().contains("win")) {
            cmd = List.of("explorer", folder.getAbsolutePath());
        } else {
            cmd = List.of("xdg-open", folder.getAbsolutePath());
        }
        try {
            new ProcessBuilder(cmd).directory(PythonBridge.repoRoot()).start();
            Log.append("$ " + String.join(" ", cmd));
        } catch (IOException ex) {
            Log.append("Failed to open folder: " + ex.getMessage());
            Log.notify("Could not open the folder.");
        }
    }

    static boolean openFile(File file) {
        List<List<String>> fallbacks = new ArrayList<>();
        String os = System.getProperty("os.name", "").toLowerCase(Locale.ROOT);
        if (os.contains("win")) {
            fallbacks.add(List.of("cmd", "/c", "start", "", file.getAbsolutePath()));
            fallbacks.add(List.of("explorer", "/select,", file.getAbsolutePath()));
        } else if (os.contains("mac")) {
            fallbacks.add(List.of("open", file.getAbsolutePath()));
        } else {
            fallbacks.add(List.of("xdg-open", file.getAbsolutePath()));
        }
        try {
            if (Desktop.isDesktopSupported() && Desktop.getDesktop().isSupported(Desktop.Action.OPEN)) {
                Desktop.getDesktop().open(file);
                return true;
            }
        } catch (IOException | SecurityException ex) {
            Log.append("Desktop.open failed: " + ex.getMessage());
        }
        try {
            if (Desktop.isDesktopSupported() && Desktop.getDesktop().isSupported(Desktop.Action.BROWSE)) {
                URI uri = file.toURI();
                Desktop.getDesktop().browse(uri);
                return true;
            }
        } catch (IOException | SecurityException ex) {
            Log.append("Desktop.browse failed: " + ex.getMessage());
        }
        for (List<String> cmd : fallbacks) {
            try {
                new ProcessBuilder(cmd).directory(PythonBridge.repoRoot()).start();
                Log.append("$ " + String.join(" ", cmd));
                return true;
            } catch (IOException | SecurityException ex) {
                Log.append("Open file fallback failed: " + String.join(" ", cmd) + " -> " + ex.getMessage());
            }
        }
        return false;
    }
}
