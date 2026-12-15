package org.loftsim.edit.menu.actions;

import java.awt.Frame;
import java.awt.event.ActionEvent;

import org.openstreetmap.josm.gui.MainApplication;

import org.loftsim.edit.dialogs.WorkflowChecklistDialog;
import org.loftsim.edit.menu.AirspaceAction;

public class WorkflowChecklistAction extends AirspaceAction {
    public WorkflowChecklistAction() {
        super("Workflow Checklist", "Open the guided airspace network creation checklist.");
    }

    @Override
    public void actionPerformed(ActionEvent e) {
        Frame owner = (Frame) MainApplication.getMainFrame();
        WorkflowChecklistDialog dialog = new WorkflowChecklistDialog(owner);
        dialog.setVisible(true);
    }
}
