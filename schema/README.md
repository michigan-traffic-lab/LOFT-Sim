# Configuration schemas

W3C XML Schema (XSD 1.0) for every configuration file LOFT-Sim defines.

| Schema | Validates | Root element(s) |
| --- | --- | --- |
| `simulation_config.xsd` | `simulation_config.xml`, `sim_config_*.xml`, `example/tutorials/cases/config_*.xml` | `<simulation_config>` |
| `demand_config.xsd` | `demand_config.xml`, `demand_config_empty.xml` | `<demand_config>` |
| `additional.xsd` | `additional.xml` | `<additional>`, `<additional_config>` |
| `operation_strategy.xsd` | `operation_strategy*.xml` | `<operation_strategy>` |

Network and infrastructure inputs are OpenStreetMap documents, not LOFT
formats, and are not covered here. LOFT-Edit generates
`src/loft_edit/resources/schema/airspace_schema.json` in its repository for
their tag vocabulary.

## These files are generated

Do not edit them. They are produced by `tools/generate_xsd.py` from the
loader's own definitions — `DEFAULT_SIMULATION_CONFIG`,
`DEFAULT_DEMAND_CONFIG`, the flow key sets, `NETWORK_SMOOTHING_DEFAULTS`,
`VEHICLE_TYPE_RECORD_KEYS`, `CORRIDOR_OVERRIDE_KEYS`, the operation-strategy
key tables, and the numeric-rule and vocabulary tables — so there is no second
source of truth to drift. The generator's module docstring maps every part of
every schema to the definition it came from.

```bash
python tools/generate_xsd.py            # regenerate
python tools/generate_xsd.py --check    # what CI runs
```

`--check` fails when a schema is stale with respect to the code, and when any
shipped configuration file disagrees with its schema.
`tests/test_config_schemas.py` runs the same checks under pytest and adds the
negative cases — a schema that accepted everything would pass a
validate-only test trivially.

## Why XSD

SUMO ships an XSD per file type; that is the bar. XSD 1.0 was chosen over
RELAX NG and Schematron because every XML editor, IDE and CI linter supports
it without a plugin, and over JSON Schema because these are XML documents.

## Using them

```bash
xmllint --noout --schema schema/simulation_config.xsd \
  example/scenarios/default/config/simulation_config.xml

python -c "import xmlschema, sys; \
  xmlschema.XMLSchema('schema/simulation_config.xsd').validate(sys.argv[1])" \
  example/scenarios/default/config/simulation_config.xml
```

Most editors also accept a schema mapping by filename pattern, which is the
recommended way to get completion and inline errors while authoring.

## What the schemas encode

The three vocabulary rules are structural, not conventions a reader has to
remember:

- **SI base units are implicit.** No attribute name carries a unit suffix;
  only a non-SI unit is spelled out in full, as in `arrival_rate_per_hour`.
  The schemas take names verbatim from the code, and
  `tests/test_config_schemas.py` asserts none of them violates
  `check_conventions.py` RULE-1.
- **Every value lives in an attribute, never in element text.** No generated
  type permits mixed or simple content, so a value written as element text
  fails validation.
- **Nesting is only for grouping.** Grouping elements are `xs:all` with every
  member optional and non-repeating, so grouping carries no order and no
  cardinality. The real row containers — `<flows>`, `<vTypes>`,
  `<corridor_overrides>`, `<class_defaults>` and `<element_overrides>` — are
  sequences. `<output>` is a group too: one optional element per output kind.

## Where the schema and the loader deliberately differ

**Schema looser, in one place.** XSD 1.0 has no conditional attribute
assignment, so `<class>` accepts the union of the corridor, node and vertiport
rule tables rather than only those of the class it names. The loader is the
authority.

**Schema stricter, in two places.** The loader runs a closed-world check on
`simulation_config` (unknown keys) and on `demand_config` (unknown sections,
and unknown elements inside `<flows>`), so a typo in either is a load error,
not a silent omission. `additional.xml` is the remaining gap: an unknown
section there still passes the loader and fails only against this schema.
The other is the retired element-text form of an operation strategy
(`<model>4d_volume</model>`): the schema rejects it, while the loader still
loads it with the same values and prints one `RetiredStrategyFormWarning` per
file.

That asymmetry used to be much worse and is worth remembering. A demand
document accepted anything it did not recognise, so `<flows>` mistyped as
`<Flows>` yielded zero flows without complaint — and `traffic.arrival_rate`
defaulted to 1000 veh/h, so the aggregate fallback then produced a completed
run over randomly chosen vertiport OD pairs. An unnoticed typo became
plausible numbers rather than an error. The default is now zero and the
document is closed-world; `tests/test_config_document_shape.py` pins both.

Some constraints are not expressible in XSD 1.0 at all and remain the
loader's: a `<flow>` needs exactly one arrival source and exactly one path
form (`origin`+`destination` XOR `route_id`); `<time>` needs `end` XOR
`total_duration`; `flow_id` and `<class name>` must be unique.

## Known follow-up: configs cannot yet point at their schema

SUMO configs carry `xsi:noNamespaceSchemaLocation` so an editor validates
without being configured. LOFT configs cannot yet: the loader's closed-world
check reads root attributes, so

```text
ValueError: Unknown simulation configuration key(s):
{http://www.w3.org/2001/XMLSchema-instance}noNamespaceSchemaLocation
```

Making that work means teaching the loader to ignore the
`http://www.w3.org/2001/XMLSchema-instance` namespace. It is a small change
and worth doing, but it touches the frozen paper scenario's config files, so
it was left out of the change that introduced these schemas.
