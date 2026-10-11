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

This is what makes the
[minimal-tagging rule]({{ '/airspace-editor/reference/tags-and-relations/' | relative_url }}#minimal-tagging-rule)
usable: a file that carries only its required tags is not a file that hides its
options, because the panel shows them all. Tags/Memberships can only show tags
that exist, so it cannot show an unwritten default.

## Open and Inspect the Panel

1. Open **Windows > Object Schema**. The panel docks alongside
   Tags/Memberships, Selection, and Relations.
2. Select an airspace node, corridor, route relation, or CNS infrastructure site.
3. Review each attribute, its effective value, and the source of that value.

The panel follows the current selection rather than object creation, so an
object created last week inspects exactly like one created a second ago, and an
existing project is inspected in exactly the same way as newly created geometry.

The help button in the panel's title bar (tooltip: *Open this panel's page on
the documentation website*) opens this page.

## Understand Value Sources

Each row states where its value comes from:

| Source | Meaning |
| --- | --- |
| `required` | Always written, and it cannot be cleared. |
| `set by you` | Present in the file, and kept verbatim - including when it equals the simulator's own value. |
| `simulator default` | Not in the file. The value shown is inherited from the simulator, which supplies it silently at load time. It is rendered grey and italic. |

This distinction keeps project files compact without hiding available
configuration. A file can contain only the required tags while the complete
model remains visible in the editor.

## Edit Attributes

Type a value into a `simulator default` row and it becomes yours: the panel
writes it to the selected object, and the row turns into `set by you`. Blank an
optional written value to delete its tag; the row goes back to
`simulator default`.

Edits use JOSM's undoable command system. When several objects of the same type
are selected, the panel shows their shared schema, marks different values as
`<differs>`, and applies a new value to the full selection. Empty and mixed-type
selections each show an explanatory message instead of an incorrect combined
form.

## Where to Use It

The panel supports airspace nodes and ways, route relations, corridor
waypoints, and CNS sites on `network/infrastructure.osm`. Use it when you need
to inspect or change optional model parameters after applying a preset. It is
also the place to edit a corridor's intermediate nodes - the waypoints, which
the preset palette does not offer as an object because they are the corridor's
geometry.

The preset creation dialog is a second place to see the complete schema: it
lists every field, with each optional field labelled `[unset = X]`. Leaving
those fields blank and clicking **Apply Preset** is the normal path and
produces a valid object with the minimal tag set.

Every row is a real OSM tag of the selected object. Simulation-wide operation
strategy is not an airspace-object attribute, so the panel has no rows for it.
It lives in `config/operation_strategy.xml`, which
[Configuration > Write Simulation Config]({{ '/airspace-editor/configuration/simulation-config/' | relative_url }})
rewrites every time it runs, so hand edits to that file are overwritten the
next time the dialog is used.
