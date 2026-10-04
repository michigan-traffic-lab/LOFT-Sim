package org.loftsim.edit.validation;

import java.util.ArrayList;
import java.util.List;

/** A single validator message parsed from a LOFTMSG line. */
/**
 * One validator finding, parsed from a LOFTMSG line.
 *
 * <p>Package-private because {@link LoftValidationTest} - the native JOSM
 * validator test - is what turns these into {@code TestError}s now.
 */
public class MessageEntry {
    /** Quick-fix kinds the editor knows how to apply as native fixes. */
    public static final String FIX_REMOVE_TAG = "remove_tag";
    public static final String FIX_MINT_IDS = "mint_ids";

    public final String level;
    public final String object;
    public final String message;
    public final String idTag;
    public final String semanticId;
    /** Machine-readable fix spec from the validator, or "" when the
     *  finding is not auto-fixable. */
    public final String fix;

    public MessageEntry(String level, String object, String message) {
        this(level, object, message, "");
    }

    public MessageEntry(String level, String object, String message, String fix) {
        this.level = level;
        this.object = object;
        this.message = message;
        this.fix = fix == null ? "" : fix.trim();
        String[] reference = parseSemanticReference(object);
        this.idTag = reference == null ? null : reference[0];
        this.semanticId = reference == null ? null : reference[1];
    }

    public boolean hasFix() {
        String kind = fixKind();
        return FIX_MINT_IDS.equals(kind)
                || (FIX_REMOVE_TAG.equals(kind) && !fixKeys().isEmpty());
    }

    public String fixKind() {
        int sep = fix.indexOf(':');
        return sep < 0 ? fix : fix.substring(0, sep);
    }

    public List<String> fixKeys() {
        int sep = fix.indexOf(':');
        if (sep < 0) {
            return List.of();
        }
        List<String> keys = new ArrayList<>();
        for (String key : fix.substring(sep + 1).split(",")) {
            if (!key.isBlank()) {
                keys.add(key.trim());
            }
        }
        return keys;
    }

    /** Parse a public semantic-id token emitted by the validator. */
    public static String[] parseSemanticReference(String object) {
        if (object == null || object.indexOf(',') >= 0) {
            return null;
        }
        int sep = object.indexOf(':');
        if (sep < 0) {
            return null;
        }
        String tag = object.substring(0, sep).trim();
        String value = object.substring(sep + 1).trim();
        if (value.isBlank() || value.startsWith("<missing-")) {
            return null;
        }
        if ("node_id".equals(tag) || "corridor_id".equals(tag)
                || "route_id".equals(tag) || "semantic_id".equals(tag)) {
            return new String[]{tag, value};
        }
        return null;
    }

    @Override
    public String toString() {
        return "[" + level + "] " + object + ": " + message;
    }
}
