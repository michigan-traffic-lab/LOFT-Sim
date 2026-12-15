# LOFT-Edit

## What is LOFT-Edit?

LOFT-Edit is the airspace network editor of the
[LOFT-Sim](https://github.com/michigan-traffic-lab/LOFT-Sim) platform. It runs
as a plugin inside [JOSM](https://josm.openstreetmap.de/), the OpenStreetMap
editor, and is used to draw an airspace network on a map: corridors,
intersections, vertiports, routes and CNS infrastructure sites. It also
prepares the demand and the simulation configuration, and exports everything
as a scenario package that LOFT-Sim runs directly.

LOFT-Edit has two parts: a Java plugin that adds the menus, panels and map
overlays to JOSM, and a Python package (`loft_edit`) that reads and writes the
scenario files using the definitions of the installed LOFT-Sim.

## Where to get it

- Source code: <https://github.com/michigan-traffic-lab/LOFT-Edit>
- Simulator: <https://github.com/michigan-traffic-lab/LOFT-Sim>
- Documentation: <https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/>

## Build and installation

LOFT-Edit needs Python 3.12 or newer, a Java 17 or newer JDK,
[JOSM](https://josm.openstreetmap.de/) (revision 19481 or newer) and a LOFT-Sim
checkout next to this one.

```bash
git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
git clone https://github.com/michigan-traffic-lab/LOFT-Edit.git
cd LOFT-Edit
python3 -m venv .venv           # Windows: py -3.13 -m venv .venv
source .venv/bin/activate       # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e ../LOFT-Sim
python -m pip install -e .
loft-edit doctor                # checks the setup and names the fix for any problem
```

[Installation](https://michigan-traffic-lab.github.io/LOFT-Sim/installation/)
has the details for each operating system, including how to install Java and
JOSM and how to use a different folder layout.

## Getting started

Start the editor with the launcher for your operating system
(`launchers\loft-edit.cmd` on Windows, `launchers/LOFT-Edit.app` on macOS,
`launchers/loft-edit.sh` on Linux), or with `loft-edit-launch` in the activated
environment. The first launch builds the JOSM plugin.

On the start screen, open the sample project `examples/sample_demo`. The
[End-to-End Workflow](https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/user-guide/end-to-end/)
then goes from a new project to an exported package and a simulator run.

## Documentation

- [LOFT-Edit manual](https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/)
- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): the components and the file model
- [`docs/airspace_tag_schema.md`](docs/airspace_tag_schema.md): the tags and attributes the editor writes

## Improving LOFT-Edit

Bug reports, questions and pull requests are welcome on the
[issue tracker](https://github.com/michigan-traffic-lab/LOFT-Edit/issues).
[`docs/CONTRIBUTING.md`](docs/CONTRIBUTING.md) describes the development setup,
the tests and what to rerun after each kind of change.

## Citation

If you use LOFT-Edit in your research, please cite the LOFT-Sim paper listed in
[`CITATION.cff`](CITATION.cff).

## Contact

For questions about using LOFT-Edit, open an issue. Other contact information
is on the [documentation website](https://michigan-traffic-lab.github.io/LOFT-Sim/).

## License

The license is being finalized (expected BSD-3-Clause, matching LOFT-Sim); see
[`LICENSE`](LICENSE). Until then, please contact the maintainers before
redistributing or reusing this code. JOSM is licensed under the GPL and is not
distributed with this repository. The sample base map is OpenStreetMap data
under the ODbL.
