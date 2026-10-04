package org.loftsim.edit.schema;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;

import javax.swing.SwingUtilities;

import org.openstreetmap.josm.command.ChangePropertyCommand;
import org.openstreetmap.josm.command.Command;
import org.openstreetmap.josm.command.SequenceCommand;
import org.openstreetmap.josm.data.UndoRedoHandler;
import org.openstreetmap.josm.data.osm.Node;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.osm.event.TagsChangedEvent;
import org.openstreetmap.josm.tools.Logging;

/**
 * Normalizer for CNS infrastructure site nodes, driven entirely by the
 * generated schema ({@link AirspaceSchema}).
 *
 * <p>It used to carry its own copies of the site vocabulary - model
 * names, parameter key arrays, default values, rename map - which is one
 * of the three places the defaults had already drifted. Everything now
 * comes from the generated airspace_schema.json, so a simulator-side vocabulary
 * change propagates by regenerating the schema.
 *
 * <p>Sites are geographic objects and live on their own layer,
 * network/infrastructure.osm. They follow the SAME minimal-authoring rule
 * as the airspace network: this normalizer stamps the class discriminator,
 * the minted node_id, the model key and the required parameters, and
 * NOTHING else. It used to stamp every parameter of the selected model on
 * every selection and every tag change, which meant deleting an optional
 * device tag in JOSM was silently undone a moment later. An absent
 * parameter is now left absent and the simulator supplies it - it reads
 * each one as {@code _float_tag(tags, key, <built-in>)}, so an absent tag
 * is a default, never a warning.
 */
public class CnsSiteTagSchema {
    private static boolean syncing;

    private static AirspaceSchema schema() {
        return AirspaceSchema.load();
    }

    public static void syncSelection(Set<? extends OsmPrimitive> selection) {
        if (syncing || selection == null) {
            return;
        }
        List<Node> nodes = new ArrayList<>();
        for (OsmPrimitive primitive : selection) {
            if (primitive instanceof Node node && isInfrastructureCandidate(node)) {
                nodes.add(node);
            }
        }
        syncNodesLater(nodes);
    }

    private static void syncNodesLater(List<Node> nodes) {
        if (nodes.isEmpty()) {
            return;
        }
        SwingUtilities.invokeLater(() -> syncNodes(nodes));
    }

    private static void syncNodes(List<Node> nodes) {
        if (syncing) {
            return;
        }
        List<Command> commands = new ArrayList<>();
        for (Node node : nodes) {
            if (node != null
                    && !node.isDeleted()
                    && node.getDataSet() != null
                    && isInfrastructureCandidate(node)) {
                commands.addAll(safeCommandsFor(node));
            }
        }
        if (!commands.isEmpty()) {
            syncing = true;
            try {
                UndoRedoHandler.getInstance().add(new SequenceCommand("Sync CNS Site Tags", commands));
            } catch (RuntimeException ex) {
                Logging.warn(ex);
            } finally {
                syncing = false;
            }
        }
    }

    public static void syncAfterTagChange(TagsChangedEvent event) {
        if (syncing) {
            return;
        }
        OsmPrimitive primitive = event.getPrimitive();
        if (!(primitive instanceof Node node) || !isInfrastructureCandidate(node)) {
            return;
        }
        syncNodesLater(List.of(node));
    }

    private static List<Command> safeCommandsFor(Node node) {
        try {
            return commandsFor(node);
        } catch (RuntimeException ex) {
            Logging.warn(ex);
            return List.of();
        }
    }

    /** Canonical site types, e.g. comm_site / nav_site / surv_site. */
    public static List<String> siteTypes() {
        List<String> types = schema().siteTypes();
        return types.isEmpty() ? List.of("comm_site", "nav_site", "surv_site") : types;
    }

    public static boolean isInfrastructureCandidate(Node node) {
        if (normalizeSiteType(node.get("node_type")) != null) {
            return true;
        }
        if ("infrastructure".equals(node.get("node_type"))
                || "infrastructure".equals(node.get("object_type"))
                || node.get("infrastructure_type") != null
                || node.get("support_dimension") != null) {
            return true;
        }
        AirspaceSchema schema = schema();
        for (String type : siteTypes()) {
            String modelKey = schema.siteModelKey(type);
            if (!modelKey.isEmpty() && node.get(modelKey) != null) {
                return true;
            }
        }
        // The retired long spelling of the surveillance model key.
        return node.get("surveillance_model") != null;
    }

    public static List<Command> commandsFor(Node node) {
        AirspaceSchema schema = schema();
        String type = inferSiteType(node);
        String modelKey = schema.siteModelKey(type);
        String model = modelFor(schema, node, type);
        List<Command> commands = new ArrayList<>();

        Map<String, String> migrated = migrateRenamedKeys(schema, commands, node, type);
        removeTags(commands, node, schema.siteRetiredKeys());
        addTag(commands, node, "node_type", type);
        addDefault(commands, node, migrated, "node_id", defaultSiteNodeId(node));
        removeOtherTypeTags(schema, commands, node, type);

        // The model key is the sub-class discriminator: it decides which
        // parameter block the simulator evaluates, so it is written out
        // rather than left to the silent fallback.
        if (!modelKey.isEmpty()) {
            addTag(commands, node, modelKey, model);
        }
        // Required parameters are stamped when missing, exactly as
        // altitude=0 is on an airspace node. coverage_radius is required
        // because the simulator defaults it to 0, which under
        // radius_decay means quality 0 at every distance - leaving it
        // unset would switch the site off rather than inherit anything.
        for (String key : schema.siteRequiredParameters()) {
            addDefault(commands, node, migrated, key,
                    schema.siteParameterDefault(type, model, key));
        }
        // Only the SELECTED model's parameters belong on the node: a
        // stale block from a previous model choice is inert noise the
        // simulator would never read.
        for (String other : schema.siteModels(type)) {
            if (!other.equals(model)) {
                Set<String> stale = new LinkedHashSet<>(schema.siteModelParameters(type, other));
                stale.removeAll(schema.siteModelParameters(type, model));
                stale.removeAll(schema.siteRequiredParameters());
                removeTags(commands, node, stale);
            }
        }
        // NOTHING else is stamped. Every remaining device parameter is
        // optional: absent means the simulator's built-in value, and a
        // parameter the user deleted stays deleted.
        return commands;
    }

    /** Rename retired spellings to their canonical keys, preserving the
     * authored value; the old key is removed either way so re-opened old
     * workspaces converge. Returns the canonical keys whose values were
     * migrated (they must not be overwritten by the stamped defaults
     * queued later in the same command sequence). */
    private static Map<String, String> migrateRenamedKeys(
            AirspaceSchema schema, List<Command> commands, Node node, String type) {
        Set<String> allowed = schema.siteParameterKeys(type);
        Map<String, String> migrated = new LinkedHashMap<>();
        for (Map.Entry<String, String> rename : schema.siteRenamedKeys().entrySet()) {
            String oldValue = node.get(rename.getKey());
            if (oldValue == null) {
                continue;
            }
            String target = rename.getValue();
            if (allowed.contains(target) && blank(node.get(target)) && !oldValue.isBlank()) {
                commands.add(new ChangePropertyCommand(List.of(node), target, oldValue.trim()));
                migrated.put(target, oldValue.trim());
            }
            commands.add(new ChangePropertyCommand(List.of(node), rename.getKey(), null));
        }
        return migrated;
    }

    /** The model in force: the authored one, else the SIMULATOR's own
     *  fallback (radius_decay), so the plugin prunes and inspects against
     *  the block the simulator will actually evaluate. */
    public static String modelFor(AirspaceSchema schema, Node node, String type) {
        List<String> models = schema.siteModels(type);
        if (models.isEmpty()) {
            return "";
        }
        String fallback = schema.siteDefaultModel(type);
        if (!models.contains(fallback)) {
            fallback = models.get(0);
        }
        String modelKey = schema.siteModelKey(type);
        String authored = modelKey.isEmpty() ? null : node.get(modelKey);
        if (blank(authored)) {
            // Accept the retired surveillance_model spelling once.
            authored = node.get("surveillance_model");
        }
        String clean = blank(authored) ? fallback : authored.trim();
        return models.contains(clean) ? clean : fallback;
    }

    private static void removeOtherTypeTags(
            AirspaceSchema schema, List<Command> commands, Node node, String type) {
        Set<String> keep = schema.siteParameterKeys(type);
        Set<String> stale = new LinkedHashSet<>();
        for (String other : schema.siteTypes()) {
            if (other.equals(type)) {
                continue;
            }
            stale.addAll(schema.siteParameterKeys(other));
        }
        stale.removeAll(keep);
        removeTags(commands, node, stale);
    }

    private static void addDefault(
            List<Command> commands,
            Node node,
            Map<String, String> migrated,
            String key,
            String value) {
        if (!migrated.containsKey(key) && blank(node.get(key))) {
            addTag(commands, node, key, value);
        }
    }

    private static void addTag(List<Command> commands, Node node, String key, String value) {
        String clean = value == null ? "" : value.trim();
        if (!clean.isBlank() && !clean.equals(node.get(key))) {
            commands.add(new ChangePropertyCommand(List.of(node), key, clean));
        }
    }

    private static void removeTags(List<Command> commands, Node node, Iterable<String> keys) {
        for (String key : keys) {
            if (key != null && node.get(key) != null) {
                commands.add(new ChangePropertyCommand(List.of(node), key, null));
            }
        }
    }

    public static String defaultSiteNodeId(Node node) {
        String nodeId = node.get("node_id");
        if (!blank(nodeId)) {
            return nodeId.trim();
        }
        return "site_" + Math.abs(node.getUniqueId());
    }

    public static String inferSiteType(Node node) {
        String byNodeType = normalizeSiteType(node.get("node_type"));
        if (byNodeType != null) {
            return byNodeType;
        }
        String byModel = inferSiteTypeFromModelTags(node);
        if (byModel != null) {
            return byModel;
        }
        String byDimension = inferSiteTypeFromSupportDimension(node.get("support_dimension"));
        if (byDimension != null) {
            return byDimension;
        }
        String byInfraType = normalizeSiteType(node.get("infrastructure_type"));
        if (byInfraType != null) {
            return byInfraType;
        }
        List<String> types = siteTypes();
        return types.get(0);
    }

    private static String inferSiteTypeFromModelTags(Node node) {
        AirspaceSchema schema = schema();
        for (String type : siteTypes()) {
            String modelKey = schema.siteModelKey(type);
            if (!modelKey.isEmpty() && !blank(node.get(modelKey))) {
                return type;
            }
            for (String model : schema.siteModels(type)) {
                if ("radius_decay".equals(model)) {
                    continue;  // shared by every site type; identifies none
                }
                for (String key : schema.siteModelParameters(type, model)) {
                    if (!blank(node.get(key))) {
                        return type;
                    }
                }
            }
        }
        if (!blank(node.get("surveillance_model"))) {
            return normalizeSiteType("surv_site");
        }
        return null;
    }

    private static String inferSiteTypeFromSupportDimension(String supportDimension) {
        if (supportDimension == null) {
            return null;
        }
        List<String> dimensions = Arrays.stream(supportDimension.toLowerCase(Locale.ROOT).split("[,; ]+"))
                .map(String::trim)
                .filter(value -> !value.isBlank())
                .distinct()
                .toList();
        if (dimensions.size() != 1) {
            return null;
        }
        return switch (dimensions.get(0)) {
            case "nav", "navigation" -> "nav_site";
            case "surveillance", "surv" -> "surv_site";
            case "comm", "communication" -> "comm_site";
            default -> null;
        };
    }

    /** Canonical site node_type, or null when the value names no site.
     *  The retired long spellings are accepted so an old workspace still
     *  round-trips; they are rewritten on the next sync. */
    public static String normalizeSiteType(String value) {
        if (value == null || value.isBlank()) {
            return null;
        }
        String clean = value.trim().toLowerCase(Locale.ROOT);
        String renamed = schema().siteRenamedNodeTypes().get(clean);
        if (renamed != null) {
            clean = renamed;
        }
        return siteTypes().contains(clean) ? clean : null;
    }

    /** Human label for a site type, e.g. "Communication Site". */
    public static String siteTypeLabel(String type) {
        return switch (type) {
            case "comm_site" -> "Communication Site";
            case "nav_site" -> "Navigation Site";
            case "surv_site" -> "Surveillance Site";
            default -> type;
        };
    }

    private static boolean blank(String value) {
        return value == null || value.isBlank();
    }
}
