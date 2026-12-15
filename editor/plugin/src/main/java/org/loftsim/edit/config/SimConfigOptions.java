package org.loftsim.edit.config;

public class SimConfigOptions {
    public final String mode;
    public final double planningHorizonS;
    public final double separationTimeS;
    public final double nodeSeparationTimeS;
    public final double departureSearchStepS;
    public final double maxDepartureDelayS;
    public final String maxFlights;
    public final boolean fourdRolling;
    public final double fourdReplanIntervalS;
    public final double fourdAnnounceLeadS;
    public final double fourdCommitHorizonS;
    public final int fourdOptimizeIterations;
    public final int fourdOptimizePatience;
    public final String capacityScope;
    public final double defaultCapacityPerHour;
    public final double burstWindowS;
    public final double maxGroundDelayS;
    public final boolean rejectAfterMaxDelay;
    public final String dcbCapacityPerHour;
    public final double dcbCapacityWindowS;
    public final double dcbHorizonS;
    public final double dcbReleaseStepS;
    public final double dcbMeteringIntervalS;
    public final double dcbDefaultSpeedMps;
    public final double dcbOptSmoothingWeight;
    public final double dcbOptSpreadTarget;
    public final double dcbOptSpreadTolerance;
    public final double totalDurationS;
    public final String stepS;
    public final int randomSeed;
    public final String outputsCsv;
    public final double summaryIntervalS;
    public final double fcdIntervalS;
    public final double corridorIntervalS;
    public final double safetyThresholdM;

    public SimConfigOptions(
            String mode,
            double planningHorizonS,
            double separationTimeS,
            double nodeSeparationTimeS,
            double departureSearchStepS,
            double maxDepartureDelayS,
            String maxFlights,
            boolean fourdRolling,
            double fourdReplanIntervalS,
            double fourdAnnounceLeadS,
            double fourdCommitHorizonS,
            int fourdOptimizeIterations,
            int fourdOptimizePatience,
            String capacityScope,
            double defaultCapacityPerHour,
            double burstWindowS,
            double maxGroundDelayS,
            boolean rejectAfterMaxDelay,
            String dcbCapacityPerHour,
            double dcbCapacityWindowS,
            double dcbHorizonS,
            double dcbReleaseStepS,
            double dcbMeteringIntervalS,
            double dcbDefaultSpeedMps,
            double dcbOptSmoothingWeight,
            double dcbOptSpreadTarget,
            double dcbOptSpreadTolerance,
            double totalDurationS,
            String stepS,
            int randomSeed,
            String outputsCsv,
            double summaryIntervalS,
            double fcdIntervalS,
            double corridorIntervalS,
            double safetyThresholdM) {
        this.mode = mode;
        this.planningHorizonS = planningHorizonS;
        this.separationTimeS = separationTimeS;
        this.nodeSeparationTimeS = nodeSeparationTimeS;
        this.departureSearchStepS = departureSearchStepS;
        this.maxDepartureDelayS = maxDepartureDelayS;
        this.maxFlights = maxFlights == null ? "" : maxFlights.trim();
        this.fourdRolling = fourdRolling;
        this.fourdReplanIntervalS = fourdReplanIntervalS;
        this.fourdAnnounceLeadS = fourdAnnounceLeadS;
        this.fourdCommitHorizonS = fourdCommitHorizonS;
        this.fourdOptimizeIterations = fourdOptimizeIterations;
        this.fourdOptimizePatience = fourdOptimizePatience;
        this.capacityScope = capacityScope == null ? "route_bottleneck" : capacityScope.trim();
        this.defaultCapacityPerHour = defaultCapacityPerHour;
        this.burstWindowS = burstWindowS;
        this.maxGroundDelayS = maxGroundDelayS;
        this.rejectAfterMaxDelay = rejectAfterMaxDelay;
        this.dcbCapacityPerHour = dcbCapacityPerHour == null ? "auto" : dcbCapacityPerHour.trim();
        this.dcbCapacityWindowS = dcbCapacityWindowS;
        this.dcbHorizonS = dcbHorizonS;
        this.dcbReleaseStepS = dcbReleaseStepS;
        this.dcbMeteringIntervalS = dcbMeteringIntervalS;
        this.dcbDefaultSpeedMps = dcbDefaultSpeedMps;
        this.dcbOptSmoothingWeight = dcbOptSmoothingWeight;
        this.dcbOptSpreadTarget = dcbOptSpreadTarget;
        this.dcbOptSpreadTolerance = dcbOptSpreadTolerance;
        this.totalDurationS = totalDurationS;
        this.stepS = stepS == null ? "" : stepS.trim();
        this.randomSeed = randomSeed;
        this.outputsCsv = outputsCsv;
        this.summaryIntervalS = summaryIntervalS;
        this.fcdIntervalS = fcdIntervalS;
        this.corridorIntervalS = corridorIntervalS;
        this.safetyThresholdM = safetyThresholdM;
    }

}
