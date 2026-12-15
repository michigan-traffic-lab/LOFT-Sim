package org.loftsim.edit.menu.actions;

import java.awt.event.ActionEvent;
import java.io.File;
import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

import javax.swing.JFileChooser;
import javax.swing.JOptionPane;

import org.openstreetmap.josm.gui.MainApplication;

import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.bridge.PythonBridge;
import org.loftsim.edit.menu.AirspaceAction;

public class ExportPackageAction extends AirspaceAction {
    public ExportPackageAction() {
        super("Export Package", "Bundle the network, demand, and config files for downstream use.");
    }

    @Override
    public void actionPerformed(ActionEvent e) {
        File input = NetworkLayers.requireCurrentLayerFile();
        if (input == null) {
            return;
        }
        File scenario = NetworkLayers.requireScenarioRoot(input);
        if (scenario == null) {
            return;
        }
        File network = input;
        File config = new File(scenario, "config");
        File export = new File(scenario, "export");
        File demand = new File(config, "demand_config.xml");
        File additional = new File(config, "additional.xml");
        File background = new File(new File(scenario, "network"), "ann_arbor_north_campus.osm");
        File simConfig = new File(config, "simulation_config.xml");
        File simOutputs = new File(export, "sim_outputs");
        JFileChooser chooser = new JFileChooser(export);
        chooser.setDialogTitle("Choose Where to Place the Export Package");
        chooser.setDialogType(JFileChooser.SAVE_DIALOG);
        chooser.setFileSelectionMode(JFileChooser.DIRECTORIES_ONLY);
        chooser.setAcceptAllFileFilterUsed(false);
        chooser.setSelectedFile(export);
        if (chooser.showDialog(MainApplication.getMainFrame(), "Place Package Here")
                != JFileChooser.APPROVE_OPTION) {
            return;
        }
        File packageParent = chooser.getSelectedFile();
        if (packageParent == null) {
            return;
        }
        File packageDir = new File(packageParent, scenario.getName());
        try {
            File target = packageDir.getCanonicalFile();
            File scenarioRoot = scenario.getCanonicalFile();
            File sourceNetworkDir = new File(scenarioRoot, "network").getCanonicalFile();
            File sourceConfigDir = new File(scenarioRoot, "config").getCanonicalFile();
            if (target.equals(scenarioRoot)
                    || target.equals(sourceNetworkDir)
                    || target.equals(sourceConfigDir)) {
                JOptionPane.showMessageDialog(
                        MainApplication.getMainFrame(),
                        "This location would overwrite the open project.\n"
                                + "Choose a different parent folder for the exported package.",
                        "Invalid Export Folder",
                        JOptionPane.ERROR_MESSAGE);
                return;
            }
            packageDir = target;
        } catch (IOException ex) {
            JOptionPane.showMessageDialog(
                    MainApplication.getMainFrame(),
                    "Could not resolve the selected export folder:\n" + ex.getMessage(),
                    "Invalid Export Folder",
                    JOptionPane.ERROR_MESSAGE);
            return;
        }
        List<List<String>> commands = new ArrayList<>();
        if (!simConfig.isFile()) {
            List<String> writeConfigArgs = new ArrayList<>(List.of(
                    "write-sim-config",
                    "--output", simConfig.getAbsolutePath(),
                    "--network", network.getAbsolutePath(),
                    "--demand", demand.getAbsolutePath(),
                    "--additional", additional.getAbsolutePath(),
                    "--output-dir", simOutputs.getAbsolutePath()));
            if (background.isFile()) {
                writeConfigArgs.add("--background-osm");
                writeConfigArgs.add(background.getAbsolutePath());
            }
            commands.add(writeConfigArgs);
        }
        commands.add(List.of("export-package",
                "--network", network.getAbsolutePath(),
                "--demand", demand.getAbsolutePath(),
                "--sim-config", simConfig.getAbsolutePath(),
                "--output-dir", packageDir.getAbsolutePath()));
        File exportedManifest = new File(packageDir, "package_manifest.json");
        PythonBridge.runWithSavedCurrentNetwork(network, commands, () -> {
            PluginState.lastPackageManifest = exportedManifest;
        });
    }
}
