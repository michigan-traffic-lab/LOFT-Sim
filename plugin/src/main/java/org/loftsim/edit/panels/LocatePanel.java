package org.loftsim.edit.panels;

import static org.openstreetmap.josm.tools.I18n.tr;

import java.awt.BorderLayout;
import java.awt.Font;
import java.awt.Insets;
import java.util.List;

import javax.swing.BorderFactory;
import javax.swing.JButton;
import javax.swing.JComponent;
import javax.swing.JLabel;
import javax.swing.JMenu;
import javax.swing.JMenuItem;
import javax.swing.JPanel;
import javax.swing.JPopupMenu;
import javax.swing.JTextField;

import org.openstreetmap.josm.gui.dialogs.ToggleDialog;

import org.loftsim.edit.HelpLinks;
import org.loftsim.edit.PluginState;
import org.loftsim.edit.bridge.Log;

/** Side panel for locating LOFT objects by semantic ID. */
public class LocatePanel extends ToggleDialog {
    private final JTextField idField = new JTextField();
    private final JLabel status = new JLabel("Enter node_id, corridor_id, route_id, site node_id, or flow_id.");

    public LocatePanel() {
        super(
                tr("Locate Object"),
                "loft_locate",
                tr("Find a LOFT object by ID."),
                null,
                193,
                true);

        JButton locate = new JButton("Locate");
        locate.addActionListener(e -> locateFromField());
        idField.addActionListener(e -> locateFromField());

        // The field alone requires knowing an ID before you can look one
        // up, which is backwards when the reason to open this panel is not
        // knowing it. This lists what is actually on the open layers.
        JButton idMenu = new JButton("▾");
        idMenu.setToolTipText(tr("List the IDs on the open layers, grouped by kind."));
        idMenu.setMargin(new Insets(0, 4, 0, 4));
        idMenu.addActionListener(e -> showIdMenu(idMenu));

        JPanel trailing = new JPanel(new BorderLayout(4, 0));
        trailing.add(idMenu, BorderLayout.WEST);
        trailing.add(locate, BorderLayout.EAST);

        JPanel input = new JPanel(new BorderLayout(4, 4));
        input.add(new JLabel("ID:"), BorderLayout.WEST);
        input.add(idField, BorderLayout.CENTER);
        input.add(trailing, BorderLayout.EAST);

        status.setFont(status.getFont().deriveFont(Font.ITALIC));
        status.setBorder(BorderFactory.createEmptyBorder(4, 0, 0, 0));

        JPanel content = new JPanel(new BorderLayout(4, 4));
        content.add(input, BorderLayout.NORTH);
        content.add(status, BorderLayout.CENTER);
        content.setBorder(BorderFactory.createEmptyBorder(4, 4, 4, 4));
        createLayout(content, false, null);
        // The title-bar help button resolves its topic against JOSM's own wiki,
        // where no page exists for this panel; point it at ours instead, as the
        // other two panels do. See HelpLinks.redirectHelpButton.
        HelpLinks.redirectHelpButton(this, HelpLinks.LOCATE_PANEL_DOC_URL);
    }

    /** A readable help topic; see {@code DemandPanel.helpTopic}. */
    @Override
    public String helpTopic() {
        return "AirspaceLocateObjectPanel";
    }

    private void locateFromField() {
        String id = idField.getText() == null ? "" : idField.getText().trim();
        if (id.isBlank()) {
            status.setText("Enter an ID first.");
            return;
        }
        Locator.LocateResult result = Locator.locateById(id);
        status.setText(result.message());
        if (!result.found()) {
            Log.notify(result.message());
        }
    }

    /** Drop the list of locatable IDs below the arrow, grouped by kind. */
    private void showIdMenu(JComponent anchor) {
        JPopupMenu menu = new JPopupMenu();
        // Rebuilt on every click: layers open and close, and IDs are edited
        // in Tags/Memberships while this panel stays docked. A list cached
        // at construction time would be wrong by the time it is read.
        for (Locator.IdGroup group : Locator.locatableIdGroups()) {
            JMenu sub = new JMenu(group.label() + "  (" + group.ids().size() + ")");
            addIdItems(sub, group.ids());
            menu.add(sub);
        }
        if (PluginState.demandMirrorLayer == null) {
            // Say so rather than omitting the kind. The mirror layer is
            // created by the Demand Panel, and creating it here -- as a
            // side effect of opening a menu -- would add a layer the user
            // did not ask for.
            JMenuItem hint = new JMenuItem("flow  (open the Demand Panel to list flows)");
            hint.setEnabled(false);
            menu.add(hint);
        }
        if (menu.getComponentCount() == 0) {
            JMenuItem empty = new JMenuItem("No LOFT IDs on the open layers");
            empty.setEnabled(false);
            menu.add(empty);
        }
        menu.show(anchor, 0, anchor.getHeight());
    }

    private void addIdItems(JMenu parent, List<String> ids) {
        if (ids.size() <= Locator.ID_MENU_CHUNK) {
            for (String id : ids) {
                parent.add(idItem(id));
            }
            return;
        }
        // Swing does not scroll a tall menu reliably across look-and-feels,
        // so a long kind is split into labelled ranges instead of being
        // truncated. Nothing is dropped.
        for (int start = 0; start < ids.size(); start += Locator.ID_MENU_CHUNK) {
            int end = Math.min(start + Locator.ID_MENU_CHUNK, ids.size());
            JMenu chunk = new JMenu(ids.get(start) + "  …  " + ids.get(end - 1));
            for (String id : ids.subList(start, end)) {
                chunk.add(idItem(id));
            }
            parent.add(chunk);
        }
    }

    private JMenuItem idItem(String id) {
        JMenuItem item = new JMenuItem(id);
        item.addActionListener(e -> {
            idField.setText(id);
            locateFromField();
        });
        return item;
    }
}
