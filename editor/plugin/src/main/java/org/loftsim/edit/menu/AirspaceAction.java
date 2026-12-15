package org.loftsim.edit.menu;

import java.util.List;

import org.openstreetmap.josm.actions.JosmAction;

import org.loftsim.edit.bridge.PythonBridge;

public abstract class AirspaceAction extends JosmAction {
    public AirspaceAction(String name, String tooltip) {
        super(
                name,
                (String) null,
                tooltip,
                null,
                false,
                false);
    }

    protected void run(List<String> args) {
        PythonBridge.run(args);
    }
}
