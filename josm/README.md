# JOSM resources

The files JOSM loads for LOFT-Edit, besides the plugin itself
(`plugin/dist/loft-edit.jar`, built from `plugin/`). The launcher
(`loft-edit-launch`) registers all of them in the editor's own JOSM profile under
`runtime/`, so there is nothing to install by hand and the user's normal JOSM
profile is never touched.

| Path | What it is |
| --- | --- |
| `presets/loft_airspace_presets.xml` | The `LOFT-Edit Objects` preset palette: airspace nodes and ways, CNS infrastructure sites and the route relation. **Generated** by `python dev-tools/generate_schema.py`; do not edit by hand. |
| `validator/loft_airspace.ignoretags.cfg` | Keys whose values JOSM's own tag checker must not compare against the values listed in the preset (free-text and multi-select fields). **Generated** from the preset. |
| `validator/loft_airspace.validator.mapcss` | The few tag rules the Python validator does not report into JOSM's Validation Results window. |
| `styles/loft_airspace.mapcss` | Map paint style for airspace objects. |
| `icons/` | SVG/PNG icons used by the presets and the style, and the plugin's panel icons (bundled into the jar by `plugin/build_plugin.py`). |

`python dev-tools/generate_schema.py --check` fails when the generated files are
out of date with the simulator vocabulary.

## Loading them without the launcher

They are ordinary JOSM resources, so for a quick look they can be added by hand
in JOSM's preferences: the preset XML under Tagging Presets, the style under Map
Paint Styles, and the validator MapCSS under Data Validator > Tag checker rules.
The editing workflow (validation, the Object Schema and Demand panels, scenario
writing) needs the plugin and the launcher.
