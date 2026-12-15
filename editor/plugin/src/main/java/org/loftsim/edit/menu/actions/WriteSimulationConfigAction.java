package org.loftsim.edit.menu.actions;

import java.awt.event.ActionEvent;
import java.io.File;
import java.util.ArrayList;
import java.util.List;

import org.loftsim.edit.LoftEditPlugin;
import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.config.SimConfigOptions;
import org.loftsim.edit.config.WorkflowState;
import org.loftsim.edit.dialogs.SimConfigDialog;
import org.loftsim.edit.menu.AirspaceAction;

public class WriteSimulationConfigAction extends AirspaceAction {
    public WriteSimulationConfigAction() {
        super("Write Simulation Config", "Write simulation_config.xml for packaging without running simulation.");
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
        if (!WorkflowState.hasDemandStreams(demand)) {
            Log.notify("Add demand flows first; no OD or route flows were found.");
            LoftEditPlugin.showPanel();
            Log.append("Simulation config skipped because demand is not ready: " + demand.getAbsolutePath());
            return;
        }
        SimConfigOptions options = SimConfigDialog.showDialog();
        if (options == null) {
            return;
        }
        LoftEditPlugin.showPanel();
        Log.append("Writing simulation configuration:");
        Log.append("  config: " + simConfig.getAbsolutePath());
        Log.append("  network: " + network.getAbsolutePath());
        Log.append("  demand: " + demand.getAbsolutePath());
        if (background.isFile()) {
            Log.append("  background OSM: " + background.getAbsolutePath());
        }
        Log.append("  additional: " + additional.getAbsolutePath());
        Log.append("  outputs: " + simOutputs.getAbsolutePath());
        Log.notify("Writing simulation_config.xml...");
        List<String> args = new ArrayList<>();
        args.add("write-sim-config");
        args.add("--output");
        args.add(simConfig.getAbsolutePath());
        args.add("--network");
        args.add(network.getAbsolutePath());
        args.add("--demand");
        args.add(demand.getAbsolutePath());
        if (background.isFile()) {
            args.add("--background-osm");
            args.add(background.getAbsolutePath());
        }
        args.add("--additional");
        args.add(additional.getAbsolutePath());
        args.add("--output-dir");
        args.add(simOutputs.getAbsolutePath());
        args.add("--mode");
        args.add(options.mode);
        args.add("--planning-horizon");
        args.add(Double.toString(options.planningHorizonS));
        args.add("--separation-time");
        args.add(Double.toString(options.separationTimeS));
        args.add("--node-separation-time");
        args.add(Double.toString(options.nodeSeparationTimeS));
        args.add("--departure-search-step");
        args.add(Double.toString(options.departureSearchStepS));
        args.add("--max-departure-delay");
        args.add(Double.toString(options.maxDepartureDelayS));
        if (!options.maxFlights.isBlank()) {
            args.add("--max-flights");
            args.add(options.maxFlights);
        }
        if (!options.fourdRolling) {
            args.add("--fourd-batch");
        }
        args.add("--fourd-replan-interval");
        args.add(Double.toString(options.fourdReplanIntervalS));
        args.add("--fourd-announce-lead");
        args.add(Double.toString(options.fourdAnnounceLeadS));
        args.add("--fourd-commit-horizon");
        args.add(Double.toString(options.fourdCommitHorizonS));
        args.add("--fourd-optimize-iterations");
        args.add(Integer.toString(options.fourdOptimizeIterations));
        args.add("--fourd-optimize-patience");
        args.add(Integer.toString(options.fourdOptimizePatience));
        args.add("--capacity-scope");
        args.add(options.capacityScope);
        args.add("--default-capacity-per-hour");
        args.add(Double.toString(options.defaultCapacityPerHour));
        args.add("--burst-window");
        args.add(Double.toString(options.burstWindowS));
        args.add("--max-ground-delay");
        args.add(Double.toString(options.maxGroundDelayS));
        if (!options.rejectAfterMaxDelay) {
            args.add("--keep-holding-after-max-delay");
        }
        args.add("--dcb-capacity-per-hour");
        args.add(options.dcbCapacityPerHour.isBlank() ? "auto" : options.dcbCapacityPerHour);
        args.add("--dcb-capacity-window");
        args.add(Double.toString(options.dcbCapacityWindowS));
        args.add("--dcb-horizon");
        args.add(Double.toString(options.dcbHorizonS));
        args.add("--dcb-release-step");
        args.add(Double.toString(options.dcbReleaseStepS));
        args.add("--dcb-metering-interval");
        args.add(Double.toString(options.dcbMeteringIntervalS));
        args.add("--dcb-default-speed");
        args.add(Double.toString(options.dcbDefaultSpeedMps));
        args.add("--dcb-opt-smoothing-weight");
        args.add(Double.toString(options.dcbOptSmoothingWeight));
        args.add("--dcb-opt-spread-target");
        args.add(Double.toString(options.dcbOptSpreadTarget));
        args.add("--dcb-opt-spread-tolerance");
        args.add(Double.toString(options.dcbOptSpreadTolerance));
        args.add("--total-duration");
        args.add(Double.toString(options.totalDurationS));
        if (!options.stepS.isBlank()) {
            args.add("--step");
            args.add(options.stepS);
        }
        args.add("--random-seed");
        args.add(Integer.toString(options.randomSeed));
        args.add("--outputs=" + options.outputsCsv);
        args.add("--summary-interval");
        args.add(Double.toString(options.summaryIntervalS));
        args.add("--fcd-interval");
        args.add(Double.toString(options.fcdIntervalS));
        args.add("--corridor-interval");
        args.add(Double.toString(options.corridorIntervalS));
        args.add("--safety-threshold");
        args.add(Double.toString(options.safetyThresholdM));
        run(args);
    }
}
