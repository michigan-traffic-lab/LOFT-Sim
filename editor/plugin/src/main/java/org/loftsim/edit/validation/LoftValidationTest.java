package org.loftsim.edit.validation;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.util.ArrayList;
import java.util.Collection;
import java.util.List;
import java.util.Locale;
import java.util.function.Supplier;

import org.openstreetmap.josm.command.Command;
import org.openstreetmap.josm.data.osm.DataSet;
import org.openstreetmap.josm.data.osm.OsmPrimitive;
import org.openstreetmap.josm.data.validation.Severity;
import org.openstreetmap.josm.data.validation.Test;
import org.openstreetmap.josm.data.validation.TestError;
import org.openstreetmap.josm.gui.progress.ProgressMonitor;
import org.openstreetmap.josm.tools.Logging;

import org.loftsim.edit.bridge.NetworkLayers;
import org.loftsim.edit.bridge.PythonBridge;

/**
 * The LOFT-Sim network checks, shown through JOSM's Validation Results window.
 *
 * <p>There is no LOFT validation window any more. The plugin's
 * {@code Validation > Validate} action runs this one test directly and writes
 * its {@link TestError} objects into JOSM's OWN Validation Results window,
 * where the user already knows how to read them, locate objects, and apply
 * quick fixes. The test is deliberately not registered with JOSM's global
 * validator: native OSM tests inspect the active data set and can mistake the
 * editor's demand-mirror objects for ordinary map nodes.
 *
 * <p>The claim that the native window "cannot host subprocess findings" was
 * wrong. The window hosts {@link TestError} objects; where a Test gets them is
 * its own business. This one runs the Python validator
 * ({@code python -m loft_edit validate}) in {@link #startTest} and translates
 * its LOFTMSG lines into TestErrors in {@link #endTest}. Python stays the only
 * implementation of the checks.
 *
 * <h2>Severity mapping</h2>
 * The validator's three levels map onto JOSM's three severities:
 * <table>
 *   <caption>LOFT level to JOSM severity</caption>
 *   <tr><th>LOFT level</th><th>JOSM severity</th><th>Meaning</th></tr>
 *   <tr><td>{@code error}</td><td>{@link Severity#ERROR}</td>
 *       <td>The simulator's loader REJECTS the network; it does not load at
 *           all.</td></tr>
 *   <tr><td>{@code warning}</td><td>{@link Severity#WARNING}</td>
 *       <td>The network loads, but something is probably not what was
 *           intended, or the finding is a judgement the author has to
 *           make.</td></tr>
 *   <tr><td>{@code info}</td><td>{@link Severity#OTHER}</td>
 *       <td>Purely informational: loader notices, auto-split notices, a
 *           default applying.</td></tr>
 * </table>
 * Anything else defaults to {@link Severity#OTHER} rather than being dropped.
 *
 * <p>The level word is not decided per call site any more. The user ran
 * validation and saw all 91 findings under "Other (91)", with nothing to say
 * which mattered; three checks were also classified as errors on numbers
 * derived from an assumed in-trail headway their own message disclaims. So the
 * classification is a TABLE, keyed on check id and derived from one question -
 * does the condition make {@code AirspaceNetwork.load_osm} raise - and it lives
 * beside the checks, in {@code loft_edit.validation.tag_level.CHECK_SEVERITY}, which
 * names the rejecting line of {@code loft/core/network.py} per row. Every
 * report carries the table and any message that disagrees with it, so a
 * misclassification shows up where the findings are.
 *
 * <p>This side adds one guard the table cannot enforce, because it is about
 * what reaches JOSM: see {@link #severityOf(String, String)}. A soft
 * diagnostic (LOFT-V-S*) is a judgement, and a judgement may never render as
 * {@link Severity#ERROR} - that would tell the owner the network does not load
 * when it does.
 *
 * <p>ONE consequence of the {@code info} row has to be stated because it is
 * JOSM's behaviour, not ours: {@code ValidationTask} discards
 * {@link Severity#OTHER} errors unless the {@code validator.other} preference
 * ("Show informational level") is on, and JOSM ships it OFF. The launcher
 * therefore seeds {@code validator.other=true}, which is also what makes the
 * remaining MapCSS rules in
 * {@code josm/validator/loft_airspace.validator.mapcss} visible. With the
 * classification in place that preference stops deciding whether the findings
 * that MATTER are visible at all: an error and a warning reach the window
 * whatever it is set to, and only the informational rows depend on it.
 *
 * <h2>Hard checks here, soft checks in the report</h2>
 * Only the HARD check family (LOFT-V-H*) reaches this window; the soft
 * diagnostics (LOFT-V-S*) stay in the standalone HTML report. See
 * {@link #isHardCheck(String)} for why - and {@link #softReportPointer(int)} for
 * the one informational row that tells the user the other half exists, because a
 * split nobody is told about reads as checks that silently vanished.
 *
 * <h2>Fixes</h2>
 * The validator's machine-readable fix column becomes a native fix through
 * {@link TestError.Builder#fix(Supplier)}, so JOSM's own Fix button applies it
 * as an undoable command:
 * <ul>
 *   <li>{@code remove_tag:key1,key2} - drop the named tag(s) from the object
 *       the finding points at (restated simulator defaults);</li>
 *   <li>{@code mint_ids} - mint the missing node_id / corridor_id / route_id
 *       tags. A missing-id finding cannot name its object (there is no id to
 *       name it by), so this fix covers every object in the layer that needs
 *       one, and the finding carries exactly those objects.</li>
 * </ul>
 *
 * <p>A fix is attached ONLY when the finding's objects were resolved in the
 * layer, because {@link TestError#isFixable()} is false for an error with no
 * primitives ({@code OsmUtils.isOsmCollectionEditable} rejects an empty
 * collection). That is the honest form of the old panel's bug, where a Quick
 * Fix button could look available for a finding nothing could be applied to:
 * here a finding either carries its objects and JOSM's Fix button lights up, or
 * it does not and the button stays visibly dark.
 */
public class LoftValidationTest extends Test {

    /**
     * Base code for LOFT findings, offset by the numeric part of the check id.
     *
     * <p>The code is what JOSM's ignore list keys on, so it has to be STABLE
     * per check rather than per run: LOFT-V-H01 is always 3801, LOFT-V-S12 is
     * always 3912. Findings whose check id cannot be parsed share
     * {@link #CODE_UNCLASSIFIED}.
     */
    public static final int CODE_BASE = 3800;
    /** The prefix every check id carries; see {@code _display_check}. */
    public static final String CHECK_ID_PREFIX = "LOFT-V-";
    /** Offset for the soft-diagnostic ("S") check family. */
    static final int CODE_SOFT_OFFSET = 100;
    /** Code for a finding that carries no recognizable check id. */
    public static final int CODE_UNCLASSIFIED = 3999;
    /**
     * Code for the soft-report pointer row; see {@link #softReportPointer(int)}.
     *
     * <p>BELOW {@link #CODE_BASE}, so it cannot collide with a check: the hard
     * family occupies 3800-3899 and the soft family 3900-3999. It is stable, so a
     * user who does not want the row can Ignore it like any other.
     */
    public static final int CODE_SOFT_REPORT_POINTER = 3799;

    /** Findings from the current run, collected in startTest. */
    private List<MessageEntry> findings = List.of();
    /** The airspace network's data set, resolved in startTest; see visit(). */
    private DataSet dataSet;

    /** Public no-argument constructor: {@link ValidationTask} instantiates the test. */
    public LoftValidationTest() {
        // The name and description as they read in Preferences > Validator,
        // beside "Tag checker" and "Relation checker": what the test checks, not
        // which product ships it.
        super(tr("Airspace network"),
                tr("Runs the airspace tag, graph and simulator-loader checks on the "
                        + "project's airspace network layer, whichever layer is active."));
    }

    /**
     * Resolve the network layer and run the Python validator.
     *
     * <p>Nothing thrown in here may leave: {@code PleaseWaitRunnable.doRealRun}
     * catches whatever escapes a {@code ValidationTask} and hands it to
     * {@code BugReportExceptionHandler}, which is the "You have encountered a
     * bug in JOSM" dialog the user saw. So this catches {@link Exception} AND
     * {@link Error} rather than {@code RuntimeException} alone - a
     * {@code LinkageError} or an {@code AssertionError} from the subprocess path
     * would otherwise reach that dialog with our name on it. The findings list
     * stays empty and the rest of JOSM's validation run continues, which is the
     * honest failure mode for a check that could not run.
     */
    @Override
    public void startTest(ProgressMonitor monitor) {
        super.startTest(monitor);
        findings = List.of();
        dataSet = null;
        try {
            // The AIRSPACE NETWORK layer's data set, resolved up front and NOT
            // taken from the primitives JOSM hands us; see visit(Collection).
            dataSet = NetworkLayers.networkDataSet();
            findings = PythonBridge.collectValidatorFindings();
        } catch (Exception | Error ex) {
            // A failed subprocess must not abort JOSM's whole validation run.
            Logging.warn("LOFT-Sim validation could not run: " + ex);
            Logging.debug(ex);
            findings = List.of();
        }
    }

    /**
     * Ignore the visited collection.
     *
     * <p>The base implementation dispatches to the per-primitive visitors,
     * which this test has no use for: every finding comes from the file, not
     * from walking the graph in Java.
     *
     * <p>It used to take the DataSet to resolve findings against FROM this
     * collection, which is the second half of the user's third-batch item 1.
     * JOSM validates whatever data set is active - {@code ValidateAction} reads
     * {@code MainLayerManager.getActiveDataSet()}, verified in the jar - so
     * selecting a flow handed this test the demand mirror's primitives, and the
     * airspace findings had nowhere to attach. The network layer is resolved in
     * {@link #startTest} instead, so a finding lands on the network object it
     * names whatever the user last clicked, {@code Fix} still applies to it, and
     * clicking a finding still zooms to the right object.
     */
    @Override
    public void visit(Collection<OsmPrimitive> selection) {
        // Intentionally empty.
    }

    /**
     * Turn the findings into native errors.
     *
     * <p>Per finding, and each one guarded: one unconvertible finding must cost
     * that finding, not JOSM's whole validation run. See {@link #startTest} for
     * why anything escaping this method reaches JOSM's bug-report dialog.
     */
    @Override
    public void endTest() {
        if (dataSet != null) {
            int soft = 0;
            for (MessageEntry finding : findings) {
                if (!isHardCheck(splitCheckId(finding.message)[0])) {
                    // Counted, never shown: the validator streams the soft
                    // diagnostics too, so this count is the one the pointer
                    // row below states.
                    soft++;
                    continue;
                }
                try {
                    errors.add(toTestError(finding));
                } catch (Exception | Error ex) {
                    Logging.warn("LOFT-Sim finding could not be reported: " + finding.message
                            + " (" + ex + ")");
                    Logging.debug(ex);
                }
            }
            if (soft > 0) {
                errors.add(softReportPointer(soft));
            }
        }
        findings = List.of();
        dataSet = null;
        super.endTest();
    }

    /**
     * One informational row saying how many soft diagnostics the report holds.
     *
     * <p>This is the deeper half of the user's finding. Splitting the checks was
     * right - a cross-object plausibility judgement has no object to attach to and
     * no edit to apply, so it made the Fix button look broken sitting next to
     * fixable rows - but it left the user with no reason to suspect the other half
     * exists. Someone who runs Validate, sees two informational rows, and stops
     * has silently skipped every {@code LOFT-V-S*} check. Nothing in the window
     * said otherwise.
     *
     * <p>Why this is honest rather than a fake finding:
     *
     * <ul>
     *   <li>{@link Severity#OTHER} - informational - always. It is not a claim
     *       about the network, so it may never render as an error or a warning,
     *       the same rule {@link #severityOf(String, String)} applies to the soft
     *       family itself;</li>
     *   <li>its group title is a sentence about the report, not a
     *       {@code LOFT-V-} check id, so it cannot be misread as a check that
     *       fired;</li>
     *   <li>it names no object and carries no fix, so JOSM's Fix button stays
     *       visibly dark and clicking it zooms nowhere - which is the truth about
     *       a pointer;</li>
     *   <li>it appears ONLY when soft findings actually exist, and it states their
     *       count, so it is falsifiable against the report it points at.</li>
     * </ul>
     *
     * <p>Like every other {@link Severity#OTHER} row it is only visible while
     * {@code validator.other} ("Show informational level") is on. JOSM ships that
     * preference OFF and the launcher seeds it ON; see the class comment.
     */
    public TestError softReportPointer(int count) {
        return TestError.builder(this, Severity.OTHER, CODE_SOFT_REPORT_POINTER)
                .messageWithManuallyTranslatedDescription(
                        tr("Soft diagnostics are in the validation report"),
                        softReportPointerText(count),
                        softReportPointerText(count))
                .primitives(List.of())
                .build();
    }

    /** The pointer row's text: the count, and both doors to the report. */
    static String softReportPointerText(int count) {
        return tr("{0} soft diagnostic(s) (LOFT-V-S*) are reported only in the standalone "
                + "HTML report, not in this window. Open it with the Open Report button "
                + "below, or Validation > Open Validation Report.",
                Integer.toString(count));
    }

    /**
     * Whether a check id belongs to the HARD family, i.e. in this window.
     *
     * <p>Design decision: the native window carries the hard checks, the HTML
     * report carries the soft ones. The hard checks are the ones that describe
     * the file itself - a missing required attribute, a value the simulator
     * loader rejects, a restated default - so each of them can name the object
     * it is about and hand JOSM a {@code fix}. The soft checks are
     * cross-object plausibility diagnostics (curvature versus planned speed,
     * implied capacity, speed ratios between neighbours) whose answer is "a
     * human should look at this", with no edit to apply. Mixing the two put
     * unfixable findings next to fixable ones in one tree, which is what made
     * the Fix button look broken.
     *
     * <p>A finding whose check id is unparsable counts as hard: an
     * unclassifiable finding is better shown than silently dropped.
     */
    public static boolean isHardCheck(String checkId) {
        if (checkId == null || checkId.length() <= CHECK_ID_PREFIX.length()
                || !checkId.startsWith(CHECK_ID_PREFIX)) {
            return true;
        }
        char family = checkId.charAt(CHECK_ID_PREFIX.length());
        return family != 'S' && family != 's';
    }

    /** One validator finding as a native TestError. */
    private TestError toTestError(MessageEntry finding) {
        String[] split = splitCheckId(finding.message);
        String checkId = split[0];
        String detail = split[1];
        List<OsmPrimitive> primitives = FindingFixes.findingPrimitives(dataSet, finding);
        List<OsmPrimitive> fixTargets = new ArrayList<>();
        Supplier<Command> fix = FindingFixes.findingFix(dataSet, finding, fixTargets);
        if (primitives.isEmpty()) {
            // A missing-id finding names no object; the fix targets ARE its
            // objects, which is also what makes the native Fix button work.
            primitives = fixTargets;
        }
        TestError.Builder builder = TestError.builder(
                this, severityOf(finding.level, checkId), codeOf(checkId))
                .messageWithManuallyTranslatedDescription(
                        groupTitle(checkId),
                        describe(finding.object, detail),
                        describe(finding.object, detail))
                // Always set, even when empty: Builder.build() rejects a null
                // primitives collection outright (CheckParameterUtil,
                // "primitives not set"), so a whole-network finding has to pass
                // an EMPTY list rather than skip the call.
                .primitives(primitives);
        if (fix != null && !primitives.isEmpty()) {
            builder = builder.fix(fix);
        }
        return builder.build();
    }

    /**
     * The validator's level word as a JOSM severity; see the class comment.
     *
     * <p>Kept for the level word on its own, where no check id is in hand.
     * Prefer {@link #severityOf(String, String)}, which also applies the
     * soft-family guard.
     */
    public static Severity severityOf(String level) {
        String value = level == null ? "" : level.trim().toLowerCase(Locale.ROOT);
        switch (value) {
            case "error":
                return Severity.ERROR;
            case "warning":
                return Severity.WARNING;
            case "info":
            default:
                return Severity.OTHER;
        }
    }

    /**
     * The severity of one finding, level word plus the soft-family guard.
     *
     * <p>The classification itself is the validator's
     * {@code CHECK_SEVERITY} table - it is derived from which conditions make
     * {@code AirspaceNetwork.load_osm} raise, which is knowledge that belongs
     * beside the checks and not in a second table here. What this adds is the
     * one rule that is about JOSM rather than about the loader: a soft
     * diagnostic may never render as {@link Severity#ERROR}.
     *
     * <p>LOFT-V-S* findings are cross-object plausibility judgements - implied
     * capacity against an assumed headway, curvature against planned speed,
     * speed ratios between neighbours. {@link Severity#ERROR} in JOSM's window
     * means "this will not work"; a judgement claiming that would be telling the
     * owner the network does not load when it does. Design decision, and the reason
     * three checks were reclassified on the Python side: H30, H31 and H34 were
     * errors on numbers their own messages label as assumptions.
     *
     * @param level   the validator's level word
     * @param checkId the finding's check id, or "" when unparsable
     */
    public static Severity severityOf(String level, String checkId) {
        Severity severity = severityOf(level);
        if (severity == Severity.ERROR && !isHardCheck(checkId)) {
            return Severity.WARNING;
        }
        return severity;
    }

    /**
     * Split the leading {@code LOFT-V-xnn} check id off a finding's text.
     *
     * <p>The validator prefixes it (see {@code _display_check}), and it is what
     * groups the findings in the native tree - one node per check rather than
     * one node per finding.
     *
     * @return {@code {checkId, remainingText}}; checkId is "" when absent
     */
    public static String[] splitCheckId(String message) {
        String text = message == null ? "" : message.trim();
        int space = text.indexOf(' ');
        if (space <= 0) {
            return new String[]{"", text};
        }
        String head = text.substring(0, space);
        if (!head.startsWith(CHECK_ID_PREFIX)) {
            return new String[]{"", text};
        }
        return new String[]{head, text.substring(space + 1).trim()};
    }

    /** Stable per-check error code; see {@link #CODE_BASE}. */
    public static int codeOf(String checkId) {
        if (checkId == null || !checkId.startsWith(CHECK_ID_PREFIX)) {
            return CODE_UNCLASSIFIED;
        }
        String tail = checkId.substring(CHECK_ID_PREFIX.length());
        if (tail.length() < 2) {
            return CODE_UNCLASSIFIED;
        }
        int offset = tail.charAt(0) == 'S' || tail.charAt(0) == 's' ? CODE_SOFT_OFFSET : 0;
        try {
            return CODE_BASE + offset + Integer.parseInt(tail.substring(1));
        } catch (NumberFormatException ex) {
            return CODE_UNCLASSIFIED;
        }
    }

    /** The tree group node: one per check id.
     *
     *  <p>The check id alone. It used to be prefixed with the product name,
     *  which is both redundant with the LOFT-V- the id already carries and a
     *  product name on a user-visible surface. The ids themselves stay: they are
     *  the documented check vocabulary, and JOSM's ignore list keys on them. */
    public static String groupTitle(String checkId) {
        return checkId == null || checkId.isEmpty()
                ? tr("Airspace network check")
                : checkId;
    }

    /** The leaf line: which object, then what about it. */
    static String describe(String object, String detail) {
        String subject = object == null ? "" : object.trim();
        String text = detail == null ? "" : detail.trim();
        if (subject.isEmpty()) {
            return text;
        }
        return text.isEmpty() ? subject : subject + ": " + text;
    }
}
