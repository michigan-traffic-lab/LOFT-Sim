package org.loftsim.edit.config;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

import javax.xml.parsers.DocumentBuilderFactory;

import org.openstreetmap.josm.tools.Logging;

import org.w3c.dom.Document;
import org.w3c.dom.Element;
import org.w3c.dom.NodeList;

import org.loftsim.edit.bridge.Log;
import org.loftsim.edit.schema.AirspaceSchema;

/**
 * The corridor-smoothing form and its additional.xml round-trip.
 *
 * <p>Shape and resolution are SEPARATE concerns. The method and its shape
 * parameters choose the curve; {@code resolution} alone - the target
 * spacing in metres of the output polyline - sets how densely it is
 * sampled. The removed {@code num_points} and {@code samples_per_segment}
 * knobs are rejected by the simulator outright, so they are neither shown
 * nor written; an old additional.xml carrying them is read as if they
 * were absent.
 *
 * <p>Field defaults and descriptions come from {@link AirspaceSchema},
 * not from literals here.
 */
public class SmoothingOptions {
    public final boolean enabled;
    public final String method;
    public final double resolution;
    public final int chaikinIterations;
    public final double tension;
    public final String parameterization;
    public final boolean smoothZ;
    public final boolean clampSmoothedAltitude;
    public final boolean includeVertiportInterfaces;
    public final boolean blendEndpointTangents;
    public final String wayTypes;

    public SmoothingOptions(
            boolean enabled,
            String method,
            double resolution,
            int chaikinIterations,
            double tension,
            String parameterization,
            boolean smoothZ,
            boolean clampSmoothedAltitude,
            boolean includeVertiportInterfaces,
            boolean blendEndpointTangents,
            String wayTypes) {
        this.enabled = enabled;
        this.method = method;
        this.resolution = resolution;
        this.chaikinIterations = chaikinIterations;
        this.tension = tension;
        this.parameterization =
                parameterization == null || parameterization.isBlank()
                        ? "centripetal"
                        : parameterization.trim();
        this.smoothZ = smoothZ;
        this.clampSmoothedAltitude = clampSmoothedAltitude;
        this.includeVertiportInterfaces = includeVertiportInterfaces;
        this.blendEndpointTangents = blendEndpointTangents;
        this.wayTypes = wayTypes == null || wayTypes.isBlank() ? "all" : wayTypes.trim();
    }

    public static AirspaceSchema schema() {
        return AirspaceSchema.load();
    }

    public static SmoothingOptions readExisting(File additionalFile) {
        AirspaceSchema schema = schema();
        SmoothingOptions defaults = new SmoothingOptions(
                boolValue(schema.smoothingDefault("enabled", "false"), false),
                schema.smoothingDefault("method", "catmull_rom"),
                doubleValue(schema.smoothingDefault("resolution", "10"), 10.0),
                intValue(schema.smoothingDefault("chaikin_iterations", "2"), 2),
                doubleValue(schema.smoothingDefault("tension", "0"), 0.0),
                schema.smoothingDefault("parameterization", "centripetal"),
                boolValue(schema.smoothingDefault("smooth_z", "false"), false),
                boolValue(schema.smoothingDefault("clamp_smoothed_altitude", "true"), true),
                false,
                boolValue(schema.smoothingDefault("blend_endpoint_tangents", "false"), false),
                schema.smoothingDefault("way_types", "all"));
        if (additionalFile == null || !additionalFile.isFile()) {
            return defaults;
        }
        try {
            Document document = DocumentBuilderFactory.newInstance().newDocumentBuilder().parse(additionalFile);
            Element smoothing = firstElement(document.getDocumentElement(), "network_smoothing");
            if (smoothing == null) {
                return defaults;
            }
            // The canonical shape is attribute-style; an old element-text
            // document is still readable so a stale workspace opens.
            boolean enabled = boolValue(valueOf(smoothing, "enabled"), defaults.enabled);
            String method = stringValue(valueOf(smoothing, "method"), defaults.method);
            double resolution = doubleValue(valueOf(smoothing, "resolution"), defaults.resolution);
            int chaikin = intValue(valueOf(smoothing, "chaikin_iterations"), defaults.chaikinIterations);
            double tension = doubleValue(valueOf(smoothing, "tension"), defaults.tension);
            String parameterization =
                    stringValue(valueOf(smoothing, "parameterization"), defaults.parameterization);
            boolean smoothZ = boolValue(valueOf(smoothing, "smooth_z"), defaults.smoothZ);
            boolean clampAltitude = boolValue(
                    valueOf(smoothing, "clamp_smoothed_altitude"), defaults.clampSmoothedAltitude);
            boolean preserveVertiport = boolValue(valueOf(smoothing, "preserve_vertiport_interfaces"), true);
            boolean blendTangents = boolValue(
                    valueOf(smoothing, "blend_endpoint_tangents"), defaults.blendEndpointTangents);
            String wayTypes = stringValue(valueOf(smoothing, "way_types"), defaults.wayTypes);
            for (String removed : schema.smoothingRemovedKeys()) {
                if (!valueOf(smoothing, removed).isBlank()) {
                    Log.append("Ignoring removed <network_smoothing> attribute "
                            + removed + " in " + additionalFile.getName()
                            + "; the simulator rejects it. Saving these settings rewrites the file.");
                }
            }
            return new SmoothingOptions(
                    enabled,
                    method,
                    resolution,
                    chaikin,
                    tension,
                    parameterization,
                    smoothZ,
                    clampAltitude,
                    !preserveVertiport,
                    blendTangents,
                    wayTypes);
        } catch (Exception ex) {
            Logging.warn("Could not read smoothing settings from {0}: {1}", additionalFile, ex.getMessage());
            return defaults;
        }
    }

    public static List<String> writeAdditionalCommand(
            File output,
            File network,
            SmoothingOptions options,
            boolean forceEnabled) {
        List<String> args = new ArrayList<>();
        args.add("write-additional");
        args.add("--output");
        args.add(output.getAbsolutePath());
        if (network != null) {
            args.add("--network");
            args.add(network.getAbsolutePath());
        }
        args.add(forceEnabled ? "--smoothing-enabled" : "--smoothing-disabled");
        args.add("--smoothing-method");
        args.add(options.method);
        args.add("--smoothing-resolution");
        args.add(Double.toString(options.resolution));
        args.add("--smoothing-chaikin-iterations");
        args.add(Integer.toString(options.chaikinIterations));
        args.add("--smoothing-tension");
        args.add(Double.toString(options.tension));
        args.add("--smoothing-parameterization");
        args.add(options.parameterization);
        args.add("--smoothing-way-types");
        args.add(options.wayTypes);
        if (options.smoothZ) {
            args.add("--smoothing-smooth-z");
        }
        if (!options.clampSmoothedAltitude) {
            args.add("--smoothing-no-clamp-altitude");
        }
        if (options.includeVertiportInterfaces) {
            args.add("--smoothing-include-vertiport-interfaces");
        }
        if (!options.blendEndpointTangents) {
            args.add("--smoothing-no-blend-endpoint-tangents");
        }
        return args;
    }

    private static Element firstElement(Element parent, String tagName) {
        if (parent == null) {
            return null;
        }
        NodeList children = parent.getElementsByTagName(tagName);
        return children.getLength() > 0 ? (Element) children.item(0) : null;
    }

    /** One configuration value: attribute first, legacy child text second. */
    private static String valueOf(Element parent, String key) {
        if (parent == null) {
            return "";
        }
        String attribute = parent.getAttribute(key);
        if (attribute != null && !attribute.isBlank()) {
            return attribute.trim();
        }
        Element child = firstElement(parent, key);
        return child == null ? "" : child.getTextContent().trim();
    }

    private static String stringValue(String raw, String fallback) {
        return raw == null || raw.isBlank() ? fallback : raw.trim();
    }

    private static boolean boolValue(String raw, boolean fallback) {
        if (raw == null || raw.isBlank()) {
            return fallback;
        }
        return "true".equalsIgnoreCase(raw.trim()) || "1".equals(raw.trim()) || "yes".equalsIgnoreCase(raw.trim());
    }

    private static int intValue(String raw, int fallback) {
        try {
            return raw == null || raw.isBlank() ? fallback : Integer.parseInt(raw.trim());
        } catch (NumberFormatException ex) {
            return fallback;
        }
    }

    private static double doubleValue(String raw, double fallback) {
        try {
            return raw == null || raw.isBlank() ? fallback : Double.parseDouble(raw.trim());
        } catch (NumberFormatException ex) {
            return fallback;
        }
    }
}
