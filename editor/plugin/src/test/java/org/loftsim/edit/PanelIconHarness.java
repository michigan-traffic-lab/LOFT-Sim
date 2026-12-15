package org.loftsim.edit;

import java.awt.image.BufferedImage;
import java.io.File;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Set;

import javax.swing.ImageIcon;

import org.openstreetmap.josm.spi.preferences.Config;
import org.openstreetmap.josm.spi.preferences.MemoryPreferences;
import org.openstreetmap.josm.tools.ImageProvider;
import org.openstreetmap.josm.tools.ImageResource;

/**
 * MEASURES that the panel and button icons resolve and scale through JOSM's OWN
 * ImageProvider, at the three sizes JOSM actually asks for.
 *
 * <h2>Why a harness and not a reading of the SVG</h2>
 * The Python test holds the DECISIONS - 24x24, Tango palette, filled to the
 * edge, no gradients, no hairlines - and it can do that without a JOSM install.
 * What it cannot answer is whether JOSM's rasterizer produces a usable image
 * from these files. A file can be valid SVG, pass every convention check, and
 * still render as an empty square: an unsupported element, a viewBox JOSM reads
 * differently, or artwork that survives at 24 and dissolves at 16.
 *
 * <p>So this asks the jar. For each icon and each of the three sizes JOSM uses -
 * {@code SMALLICON} 16 (menu row), {@code SIDEBUTTON} 20 (the button rows these
 * sit in) and {@code LARGEICON} 24 (dialog slot) - it renders through
 * {@code ImageProvider} and measures:
 *
 * <ul>
 *   <li>the icon resolves at all, by the same {@code ImageProvider("dialogs",
 *       name)} lookup the plugin uses;</li>
 *   <li>the raster is exactly the requested size;</li>
 *   <li>it is not blank, and not a single flat colour - a glyph that scaled down
 *       to mush would pass a "non-null" check and fail this one;</li>
 *   <li>it still holds several distinct colours at 16px, which is the size the
 *       previous icons failed at: their 1.6-unit strokes were about a pixel of
 *       nothing.</li>
 * </ul>
 *
 * <p>What this CANNOT measure is whether the icons look good. That is the
 * owner's call and nobody else's; this only proves they arrive intact.
 */
public final class PanelIconHarness {

    /** The names the panels and the two plain buttons ask JOSM for. */
    private static final String[] ICONS = {
        "loft_schema", "loft_demand", "loft_auto_split", "loft_validation_report",
    };

    private static int failures;

    private static void check(String what, boolean ok) {
        System.out.println((ok ? "PASS " : "FAIL ") + what);
        if (!ok) {
            failures++;
        }
    }

    public static void main(String[] args) {
        try {
            run();
        } catch (Exception | Error ex) {
            check("the harness itself ran to the end: " + ex, false);
            ex.printStackTrace(System.out);
        }
        System.out.println(failures == 0 ? "ALL PASS" : (failures + " FAILURES"));
        System.exit(failures == 0 ? 0 : 1);
    }

    private static void run() throws Exception {
        Config.setPreferencesInstance(new MemoryPreferences());
        HarnessPaths.configurePreferences();
        Config.setUrlsProvider(
                org.openstreetmap.josm.data.preferences.JosmUrls.getInstance());
        // ImageProvider walks Preferences.getAllPossiblePreferenceDirs() before
        // its own resources, and a bare JVM has no base directories at all.
        final File scratch = new File(System.getProperty("java.io.tmpdir"),
                "loft-panel-icon-harness");
        scratch.mkdirs();
        Config.setBaseDirectoriesProvider(
                new org.openstreetmap.josm.spi.preferences.IBaseDirectories() {
                    @Override
                    public File getPreferencesDirectory(boolean c) {
                        return scratch;
                    }

                    @Override
                    public File getUserDataDirectory(boolean c) {
                        return scratch;
                    }

                    @Override
                    public File getCacheDirectory(boolean c) {
                        return scratch;
                    }
                });

        // The icons are resolved the way the RUNNING plugin resolves them, by
        // name under "dialogs" - but out of the source tree rather than out of a
        // built jar, so this measures the files as committed. ImageProvider
        // searches its directories before its own jar resources.
        File icons = new File(HarnessPaths.repoRoot(), "josm");
        check("the icon directory is where the harness expects it: " + icons,
                new File(icons, "icons/loft_schema.svg").isFile());
        // ImageProvider appends the subdirectory ("dialogs") to each search
        // directory, so the search root has to be the PARENT of a directory
        // named dialogs. josm/icons is not that, so the files are staged into a
        // temp tree shaped the way the jar is: <root>/dialogs/<name>.svg.
        File root = new File(System.getProperty("java.io.tmpdir"), "loft-panel-icons");
        File dialogs = new File(root, "dialogs");
        dialogs.mkdirs();
        for (String name : ICONS) {
            java.nio.file.Files.copy(
                    new File(icons, "icons/" + name + ".svg").toPath(),
                    new File(dialogs, name + ".svg").toPath(),
                    java.nio.file.StandardCopyOption.REPLACE_EXISTING);
        }
        // setDirs below IS the search path; no preference needs seeding.

        ImageProvider.ImageSizes[] sizes = {
            ImageProvider.ImageSizes.SMALLICON,
            ImageProvider.ImageSizes.SIDEBUTTON,
            ImageProvider.ImageSizes.LARGEICON,
        };

        for (String name : ICONS) {
            ImageResource resource = new ImageProvider("dialogs", name)
                    .setDirs(List.of(root.getAbsolutePath()))
                    .setOptional(true)
                    .getResource();
            check(name + " resolves through ImageProvider(\"dialogs\", name)",
                    resource != null);
            if (resource == null) {
                continue;
            }
            for (ImageProvider.ImageSizes size : sizes) {
                ImageIcon icon = resource.getImageIcon(size.getImageDimension());
                int want = size.getAdjustedHeight();
                boolean sized = icon != null
                        && icon.getIconWidth() == size.getAdjustedWidth()
                        && icon.getIconHeight() == want;
                check(name + " renders at " + size + " (" + want + "px): "
                                + (icon == null ? "null"
                                        : icon.getIconWidth() + "x" + icon.getIconHeight()),
                        sized);
                if (!sized) {
                    continue;
                }
                Set<Integer> colours = distinctOpaqueColours(icon);
                check(name + " at " + size + " is not blank: " + colours.size()
                                + " distinct opaque colour(s)",
                        colours.size() >= 3);
            }
        }
    }

    /** Every distinct fully-or-mostly opaque ARGB value in the raster. */
    private static Set<Integer> distinctOpaqueColours(ImageIcon icon) {
        BufferedImage image = new BufferedImage(icon.getIconWidth(), icon.getIconHeight(),
                BufferedImage.TYPE_INT_ARGB);
        java.awt.Graphics2D g = image.createGraphics();
        icon.paintIcon(null, g, 0, 0);
        g.dispose();
        Set<Integer> colours = new LinkedHashSet<>();
        List<Integer> ignored = new ArrayList<>();
        for (int y = 0; y < image.getHeight(); y++) {
            for (int x = 0; x < image.getWidth(); x++) {
                int argb = image.getRGB(x, y);
                if (((argb >>> 24) & 0xff) < 0x80) {
                    ignored.add(argb);
                    continue;
                }
                colours.add(argb & 0xffffff);
            }
        }
        return colours;
    }
}
