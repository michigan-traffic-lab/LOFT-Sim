package org.loftsim.edit.panels;

import java.awt.Component;

import javax.swing.DefaultListCellRenderer;
import javax.swing.JLabel;
import javax.swing.JList;

import org.loftsim.edit.demand.DemandEntry;

public class DemandEntryRenderer extends DefaultListCellRenderer {
    @Override
    public Component getListCellRendererComponent(JList<?> list, Object value, int index,
            boolean isSelected, boolean cellHasFocus) {
        JLabel label = (JLabel) super.getListCellRendererComponent(list, value, index, isSelected, cellHasFocus);
        if (value instanceof DemandEntry) {
            DemandEntry entry = (DemandEntry) value;
            label.setText(entry.toString());
            String tip = entry.isRouteDemand()
                    ? "route=" + entry.routeId
                    : "OD=" + entry.origin + " -> " + entry.destination;
            if (!entry.streamId.isBlank()) {
                tip += ", stream=" + entry.streamId;
            }
            if (!entry.priorityClass.isBlank()) {
                tip += ", priority=" + entry.priorityClass;
            }
            if (!entry.beginS.isBlank() || !entry.endS.isBlank()) {
                tip += ", window=" + (entry.beginS.isBlank() ? "0" : entry.beginS)
                        + "-" + (entry.endS.isBlank() ? "end" : entry.endS) + "s";
            }
            label.setToolTipText(tip);
        }
        return label;
    }
}
