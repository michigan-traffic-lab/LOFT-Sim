package org.loftsim.edit.validation;

import java.util.ArrayList;
import java.util.List;

/**
 * One validator finding, parsed from a LOFTMSG line.
 *
 * <p>{@link LoftValidationTest} - the native JOSM validator test - is what turns
 * these into {@code TestError}s, and {@link FindingFixes} resolves the objects
 * they name.
 */
public class MessageEntry {
    /** Quick-fix kinds the editor knows how to apply as native fixes. */
    public static final String FIX_REMOVE_TAG = "remove_tag";
    public static final String FIX_MINT_IDS = "mint_ids";

    /** The id tags the validator names objects by; it never emits an OSM reference. */
    private static final List<String> ID_TAGS =
            List.of("node_id", "corridor_id", "route_id", "semantic_id");

    public final String level;
    public final String object;
    public final String message;
    /**
     * The id tag and value of the ONE object the finding names, or null when it
     * names none, only a placeholder id, or several; see {@link #references}.
     */
    public final String idTag;
    public final String semanticId;
    /**
     * Every object the finding names, as {@code {idTag, semanticId}} pairs in the
     * validator's order: one pair for a single object, one per object for a
     * finding about several, none for a whole-network finding or a placeholder.
     */
    public final List<String[]> references;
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
        this.references = parseSemanticReferences(object);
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

    /**
     * Parse ONE public semantic-id token emitted by the validator.
     *
     * @return {@code {idTag, value}}, or null for a list, a placeholder id
     *         ({@code <missing-...>}) or anything that is not an id token
     */
    public static String[] parseSemanticReference(String object) {
        if (object == null || object.indexOf(',') >= 0) {
            return null;
        }
        String tag = idTagOf(object);
        if (tag == null) {
            return null;
        }
        String value = object.substring(object.indexOf(':') + 1).trim();
        if (value.isBlank() || value.startsWith("<missing-")) {
            return null;
        }
        return new String[]{tag, value};
    }

    /**
     * Every public semantic-id token in a finding's object field.
     *
     * <p>A finding about a pair names both objects, comma-separated: LOFT-V-H34
     * reports two corridors whose buffers overlap as
     * {@code corridor_id:a,corridor_id:b}, and clicking that row has to select
     * and zoom to both of them. {@link #parseSemanticReference} returns null for
     * such a list, which left the row pointing at nothing.
     *
     * <p>The field is read as a list only when EVERY part is an id token, so a
     * single object whose id happens to contain a comma still resolves to
     * nothing rather than to some other object. A part naming a placeholder id
     * names no object and is left out.
     */
    public static List<String[]> parseSemanticReferences(String object) {
        if (object == null) {
            return List.of();
        }
        if (object.indexOf(',') < 0) {
            String[] single = parseSemanticReference(object);
            return single == null ? List.of() : List.<String[]>of(single);
        }
        List<String[]> references = new ArrayList<>();
        for (String part : object.split(",", -1)) {
            if (idTagOf(part) == null) {
                return List.of();
            }
            String[] reference = parseSemanticReference(part);
            if (reference != null) {
                references.add(reference);
            }
        }
        return List.copyOf(references);
    }

    /** The token's id tag when it is one the validator names objects by, else null. */
    private static String idTagOf(String token) {
        int sep = token.indexOf(':');
        if (sep < 0) {
            return null;
        }
        String tag = token.substring(0, sep).trim();
        return ID_TAGS.contains(tag) ? tag : null;
    }

    @Override
    public String toString() {
        return "[" + level + "] " + object + ": " + message;
    }
}
