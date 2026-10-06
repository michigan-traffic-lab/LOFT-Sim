---
layout: default
title: Object Schema Panel
permalink: /airspace-editor/user-guide/schema-panel/
---

# Object Schema Panel

The **Object Schema** panel displays the complete attribute set for the current
LOFT selection. Unlike JOSM's native Tags/Memberships panel, it includes fields
that are not written in the file and shows the value LOFT-Sim will inherit for
each unset field.

## Open and Inspect the Panel

1. Open **Windows > Object Schema**.
2. Select an airspace node, corridor, route relation, or CNS infrastructure site.
3. Review each attribute, its effective value, and the source of that value.

The panel follows the current selection, so an existing project is inspected
in exactly the same way as newly created geometry.

## Understand Value Sources

| Source | Meaning |
| --- | --- |
| `required` | The field is required and remains written on the object. |
| `set by you` | The value is stored explicitly in the project file. |
| `simulator default` | The field is absent; the grey italic value is what LOFT-Sim supplies when loading the scenario. |

This distinction keeps project files compact without hiding available
configuration. A file can contain only the required tags while the complete
model remains visible in the editor.

## Edit Attributes

Type into a simulator-default row to write that value to the selected object.
The row then changes to **set by you**. Clear an optional written value to
remove its tag and return the row to the inherited simulator default.

Edits use JOSM's undoable command system. When several objects of the same type
are selected, the panel shows their shared schema, marks different values as
`<differs>`, and applies a new value to the full selection. Empty and mixed-type
selections show an explanatory message instead of an incorrect combined form.

## Where to Use It

The panel supports airspace nodes and ways, route relations, corridor
waypoints, and CNS sites on `network/infrastructure.osm`. Use it when you need
to inspect or change optional model parameters after applying a preset.

Simulation-wide operation strategy is not an airspace-object attribute. Set it
through [Simulation Configuration]({{ '/airspace-editor/configuration/simulation-config/' | relative_url }})
or the corresponding strategy file.
