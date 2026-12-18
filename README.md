<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="doc/assets/img/loft-sim-banner-dark.png">
    <img src="doc/assets/img/loft-sim-banner.png" alt="LOFT-Sim: Low-altitude Fast-time Traffic Simulator" width="600">
  </picture>
</p>

# LOFT-Sim

## What is LOFT-Sim?

**LOFT-Sim** (**LO**w-altitude **F**ast-time **T**raffic **Sim**ulator) is an
open-source fast-time traffic simulation platform for structured low-altitude
urban air mobility (UAM). It represents shared airspace resources, such as
corridors, vertiports, crossing points and CNS support services, as managed
objects with monitored states, alongside the individual vehicles that fly
through them. That makes it possible to design an airspace network, attach
demand and an operating policy, and evaluate how the whole system behaves under
nominal and degraded conditions.

The platform has two parts. **LOFT-Edit** is a JOSM-based editor for creating
airspace networks and preparing scenario inputs. **LOFT-Sim** is the simulator
that runs those scenarios and produces evaluation outputs. Network structure,
traffic demand, operation strategy and simulation settings are separate files,
so the same components can be reused across experiments.

In this repository the simulator is in [`loft/`](loft/), LOFT-Edit is in
[`editor/`](editor/README.md), and the source of the browser viewer is in
[`ui/`](ui/README.md).

<p align="center">
  <img src="doc/figures/readme-overview.webp" alt="Four LOFT-Sim screenshots: the LOFT-Edit editor, the browser viewer, a demand flow overlay and a CNS coverage overlay" width="100%">
</p>

From left to right: an airspace network in LOFT-Edit, the browser viewer during
a run, and the demand flow and CNS coverage overlays in LOFT-Edit.

## Where to get it

- Source code: <https://github.com/michigan-traffic-lab/LOFT-Sim>
- Project page: <https://michigan-traffic-lab.github.io/LOFT-Sim/>
- Documentation: <https://michigan-traffic-lab.github.io/LOFT-Sim/documentation/>

## Build and installation

LOFT-Sim needs Python 3.12 or newer.

```bash
git clone https://github.com/michigan-traffic-lab/LOFT-Sim.git
cd LOFT-Sim
python3 -m venv .venv           # Windows: py -3.13 -m venv .venv
source .venv/bin/activate       # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -e .
```

[Installation](https://michigan-traffic-lab.github.io/LOFT-Sim/installation/)
has the details, including how to install LOFT-Edit.

## Getting started

Run these from the repository root:

```bash
loft-sim run            # the sample scenario, shown in the browser viewer
loft-sim run --nogui    # the same scenario without a viewer
```

The first run with the viewer downloads the viewer files once.
[Getting Started](https://michigan-traffic-lab.github.io/LOFT-Sim/getting-started/)
explains the sample scenario and how a scenario is put together, and
[`example/`](example/README.md) lists the bundled scenarios and tutorials.

## Documentation

- [Documentation website](https://michigan-traffic-lab.github.io/LOFT-Sim/documentation/)
- [Tutorials](https://michigan-traffic-lab.github.io/LOFT-Sim/tutorials/)
- [Configuration reference](https://michigan-traffic-lab.github.io/LOFT-Sim/configuration/)
- [ACI reference](https://michigan-traffic-lab.github.io/LOFT-Sim/aci/)
- [LOFT-Edit manual](https://michigan-traffic-lab.github.io/LOFT-Sim/airspace-editor/)

The source of the website is in [`doc/`](doc/README.md).

## Improving LOFT-Sim

Bug reports, questions and pull requests are welcome on the
[issue tracker](https://github.com/michigan-traffic-lab/LOFT-Sim/issues).
To run the tests:

```bash
python -m pip install -e ".[dev]"
python -m pytest
```

## Citation

If you use LOFT-Sim in your research, please cite the paper,
[arXiv:2612.27525](https://arxiv.org/abs/2612.27525):

```bibtex
@misc{he2026loftsim,
  title         = {{LOFT-Sim}: A Fast-Time Traffic Simulator for Aggregate-Based
                   Urban Air Mobility Operations over Structured Airspace},
  author        = {He, Xingyi and Wang, Xingmin and Wang, Zihao and
                   Zhao, Zhongwei and Li, Max Z. and Liu, Henry X.},
  year          = {2026},
  eprint        = {2612.27525},
  archivePrefix = {arXiv},
  primaryClass  = {cs.RO},
  url           = {https://arxiv.org/abs/2612.27525}
}
```

The same reference is in [`CITATION.cff`](CITATION.cff). The simulator version
used for the experiments in the paper is commit `c187ca0` of this repository.

## Credits

- **Platform design and development:** Xingyi He and Xingmin Wang
- **LOFT-Edit, the airspace network editor:** Zhongwei Zhao
- **Browser viewer:** Zihao Wang
- **Faculty advisors:** Max Z. Li and Henry X. Liu (corresponding author of the paper)

## Contact

For questions about using LOFT-Sim, open an
[issue](https://github.com/michigan-traffic-lab/LOFT-Sim/issues). For other
inquiries, contact:

- Xingyi He, [hexingyi@umich.edu](mailto:hexingyi@umich.edu)
- Henry X. Liu, [henryliu@umich.edu](mailto:henryliu@umich.edu)

## License

LOFT-Sim and LOFT-Edit are released under the BSD 3-Clause License; see
[`LICENSE`](LICENSE).
