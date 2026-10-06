"""Rendering a validation report: the LOFTMSG line protocol, text, and HTML.

The LOFTMSG wire format is a contract with the JOSM plugin and is
byte-identical to what it has always been::

    LOFTMSG\t<level>\t<object>\t<message>[\t<fix>]

one line per finding, hard and soft alike (see :func:`print_lines_report`),
preceded, when a report file was requested, by::

    AIRSPACE_VALIDATION_REPORT\t<path>
"""

from __future__ import annotations

import html
from pathlib import Path

from loft_edit.paths import repo_display_path
from loft_edit.validation.tag_level import _display_check


#: Sentinel prefix so a host UI (the JOSM plugin) can pick validator messages
#: out of an otherwise free-form stdout stream. Format is tab-separated:
#: ``LOFTMSG\t<level>\t<object>\t<message>`` with an optional fifth
#: ``<fix>`` column carrying the machine-readable quick-fix spec
#: (see :func:`_message`) when the finding is auto-fixable.
LINE_MESSAGE_PREFIX = "LOFTMSG"


#: The check id a soft diagnostic without one is filed under: the same
#: fallback the report's per-check table (``soft_report["by_check"]``) uses.
_UNCLASSIFIED_SOFT_CHECK = "LOFT-V-S00"


def print_lines_report(report: dict) -> None:
    """Emit one machine-parseable line per validator message.

    Used by the JOSM plugin to build a clickable result list. The object field
    carries a ``node_id:``, ``corridor_id:``, or ``route_id:`` token so the host
    can locate the element without exposing its internal OSM reference; a
    finding about a pair of objects (LOFT-V-H34) carries both, comma-separated.

    The hard messages come first, then the soft diagnostics. The plugin keeps
    every LOFT-V-S* finding out of its window, because they belong to the HTML
    report, but it COUNTS them for the one informational row that tells the
    user the report holds more. This used to print the hard messages only, so
    that count was always zero and the promised row never appeared.
    """
    for msg in report["tag_report"]["messages"]:
        _print_line(msg, _display_check(msg))
    for msg in report.get("soft_report", {}).get("messages", []):
        # The plugin sorts findings by check-id family and shows a line with no
        # check id as a hard finding, so an unclassified soft message has to
        # carry a soft id to stay out of the window.
        _print_line(msg, _display_check(msg) or f"{_UNCLASSIFIED_SOFT_CHECK} ")


def _print_line(msg: dict, check: str) -> None:
    text = f"{check}{msg['message']}".replace("\t", " ").replace("\n", " ")
    fix = str(msg.get("fix", "") or "").replace("\t", " ").replace("\n", " ")
    suffix = f"\t{fix}" if fix else ""
    print(f"{LINE_MESSAGE_PREFIX}\t{msg['level']}\t{msg['object']}\t{text}{suffix}")


def print_text_report(report: dict) -> None:
    print(f"Input: {repo_display_path(report['input'])}")
    if report["additional_file"]:
        print(f"Additional config: {repo_display_path(report['additional_file'])}")
    if report.get("demand_file"):
        print(f"Demand config: {repo_display_path(report['demand_file'])}")
    print(f"Errors: {report['errors']}")
    print(f"Warnings: {report['warnings']}")
    print(f"Soft diagnostic warnings: {report.get('diagnostic_warnings', 0)}")
    print(f"Soft diagnostic info: {report.get('diagnostic_info', 0)}")
    tag = report["tag_report"]
    graph = report["graph_report"]
    soft = report.get("soft_report", {})
    print(f"Soft geometry mode: {soft.get('geometry_mode', 'authored')}")
    if soft.get("geometry_mode_reason"):
        print(f"  because {soft['geometry_mode_reason']}")
    print("")
    print("Tag-level summary:")
    print(f"  Airspace nodes: {tag['airspace_nodes']}")
    print(f"  Authored corridor ways: {tag['authored_corridor_ways']}")
    print(f"  Route relations: {tag.get('route_relations', 0)}")
    print(f"  Editor segment estimate: {tag['simulator_loader_segments_estimate']}")
    print(f"  Node types: {tag['node_type_counts']}")
    print(f"  Way types: {tag.get('way_type_counts', {})}")
    if tag["split_summary"]:
        print("  Ways crossing topology boundaries (auto-split by the simulator at load time):")
        for item in tag["split_summary"]:
            print(f"    corridor_id:{item['corridor_id']} -> "
                  f"{item['segments']} segments, split at Node IDs {item['split_at']}")
    print("")
    print("Graph-level summary:")
    print(f"  Loaded nodes: {graph['loaded_nodes']}")
    print(f"  Loaded corridors: {graph['loaded_corridors']}")
    print(f"  Graph edges: {graph['graph_edges']}")
    print(f"  Vertiports: {graph['vertiports']}")
    print(f"  Routable vertiport pairs: {len(graph['routable_vertiport_pairs'])}")
    print(f"  Unroutable vertiport pairs: {len(graph['unroutable_vertiport_pairs'])}")
    if graph.get("isolated_corridors"):
        print(f"  Isolated corridors (no vertiport in component): {graph['isolated_corridors']}")
    if tag["messages"]:
        print("")
        print("Hard validation messages:")
        for msg in tag["messages"]:
            print(f"  [{msg['level']}] {_display_check(msg)}{msg['object']}: {msg['message']}")
    if soft.get("messages"):
        print("")
        print("Soft diagnostic messages:")
        for msg in soft["messages"]:
            print(f"  [{msg['level']}] {_display_check(msg)}{msg['object']}: {msg['message']}")


def _html_row(cells: list[object]) -> str:
    return "<tr>" + "".join(f"<td>{html.escape(str(cell))}</td>" for cell in cells) + "</tr>"


def _level_class(level: str) -> str:
    text = str(level or "").strip().lower()
    if text == "error":
        return "error"
    if text == "warning":
        return "warning"
    return "info"


def _html_messages_table(messages: list[dict[str, str]]) -> str:
    if not messages:
        return "<div class='empty-state'>No messages in this section.</div>"
    rows = [
        "<tr>"
        f"<td><span class='badge badge-{_level_class(msg.get('level', ''))}'>{html.escape(str(msg.get('level', '')))}</span></td>"
        f"<td><code>{html.escape(str(msg.get('check_id', '')))}</code></td>"
        f"<td><code>{html.escape(str(msg.get('object', '')))}</code></td>"
        f"<td>{html.escape(str(msg.get('message', '')))}</td>"
        "</tr>"
        for msg in messages
    ]
    return (
        "<table class='message-table'><thead><tr><th>Level</th><th>Check</th><th>Object</th><th>Message</th></tr></thead>"
        "<tbody>" + "\n".join(rows) + "</tbody></table>"
    )


def _capacity_chart(metrics: list[dict[str, object]]) -> str:
    rows = [
        item for item in metrics
        if isinstance(item.get("capacity_per_hour"), (int, float))
    ]
    if not rows:
        return "<p class='muted'>No corridor capacity metrics available.</p>"
    rows = sorted(rows, key=lambda item: float(item["capacity_per_hour"]), reverse=True)[:20]
    max_value = max(float(item["capacity_per_hour"]) for item in rows) or 1.0
    bars = []
    for item in rows:
        value = float(item["capacity_per_hour"])
        width = max(2.0, 100.0 * value / max_value)
        label = html.escape(str(item.get("corridor_id") or item.get("object")))
        bars.append(
            "<div class='bar-row'>"
            f"<div class='bar-label'>{label}</div>"
            f"<div class='bar-track'><div class='bar' style='width:{width:.1f}%'></div></div>"
            f"<div class='bar-value'>{value:.1f}/h</div>"
            "</div>"
        )
    return "\n".join(bars)


def _metric_card(label: str, value: object, tone: str = "neutral", hint: str = "") -> str:
    hint_html = f"<small>{html.escape(str(hint))}</small>" if hint else ""
    return (
        f"<div class='metric metric-{tone}'>"
        f"<span>{html.escape(label)}</span>"
        f"<strong>{html.escape(str(value))}</strong>"
        f"{hint_html}"
        "</div>"
    )


def _section(title: str, content: str, subtitle: str = "") -> str:
    subtitle_html = f"<p class='section-subtitle'>{html.escape(subtitle)}</p>" if subtitle else ""
    return (
        "<section class='panel'>"
        f"<div class='panel-heading'><h2>{html.escape(title)}</h2>{subtitle_html}</div>"
        f"{content}"
        "</section>"
    )


def write_html_report(report: dict, output_path: Path) -> None:
    tag = report["tag_report"]
    graph = report["graph_report"]
    soft = report.get("soft_report", {})
    hard_messages = tag.get("messages", [])
    soft_messages = soft.get("messages", [])
    soft_warnings = int(report.get("diagnostic_warnings", 0) or 0)
    soft_info = int(report.get("diagnostic_info", 0) or 0)
    soft_total = soft_warnings + soft_info
    status = "Needs Attention" if report["errors"] else ("Review Warnings" if report["warnings"] or report.get("diagnostic_warnings", 0) else "Ready")
    status_tone = "error" if report["errors"] else ("warning" if report["warnings"] or report.get("diagnostic_warnings", 0) else "success")
    by_check_rows = [
        _html_row([check_id, count])
        for check_id, count in sorted(soft.get("by_check", {}).items())
    ]
    by_check_table = (
        "<table><thead><tr><th>Soft Check</th><th>Count</th></tr></thead><tbody>"
        + "\n".join(by_check_rows)
        + "</tbody></table>"
        if by_check_rows else "<div class='empty-state'>No soft-check findings.</div>"
    )
    summary_cards = "\n".join([
        _metric_card("Status", status, status_tone, "Hard validation controls simulation readiness."),
        _metric_card("Hard Errors", report["errors"], "error" if report["errors"] else "success"),
        _metric_card("Hard Warnings", report["warnings"], "warning" if report["warnings"] else "success"),
        _metric_card("Soft Diagnostics", soft_total,
                     "warning" if soft_warnings else ("neutral" if soft_total else "success"),
                     f"{soft_warnings} warning(s), {soft_info} info."),
        _metric_card("Soft Warnings", soft_warnings,
                     "warning" if soft_warnings else "success"),
        _metric_card("Loaded Corridors", graph.get("loaded_corridors", 0), "neutral"),
        _metric_card("Vertiports", len(graph.get("vertiports", [])), "neutral"),
    ])
    network_table = (
        "<table class='summary-table'><tbody>"
        + _html_row(['Soft geometry mode', soft.get('geometry_mode', 'authored')])
        # The verdict is useless without what produced it: an author looking at
        # "authored" needs to see that their additional_file is declared empty.
        + _html_row(['Geometry mode because', soft.get('geometry_mode_reason', '')])
        + _html_row(['Airspace nodes', tag['airspace_nodes']])
        + _html_row(['Authored corridor ways', tag['authored_corridor_ways']])
        + _html_row(['Route relations', tag.get('route_relations', 0)])
        + _html_row(['Editor segment estimate', tag['simulator_loader_segments_estimate']])
        + _html_row(['Node types', tag['node_type_counts']])
        + _html_row(['Way types', tag.get('way_type_counts', {})])
        + _html_row(['Routable vertiport pairs', len(graph.get('routable_vertiport_pairs', []))])
        + _html_row(['Unroutable vertiport pairs', len(graph.get('unroutable_vertiport_pairs', []))])
        + "</tbody></table>"
    )
    css = """
* { box-sizing: border-box; }
body {
  margin: 0;
  background: #f5f7fb;
  color: #182230;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Arial, sans-serif;
  line-height: 1.45;
}
.page { max-width: 1180px; margin: 0 auto; padding: 28px; }
.hero {
  background: linear-gradient(135deg, #102a43 0%, #1f6f78 100%);
  color: white;
  border-radius: 14px;
  padding: 24px 28px;
  box-shadow: 0 14px 32px rgba(16, 42, 67, 0.18);
}
.hero h1 { margin: 0 0 8px; font-size: 2rem; letter-spacing: 0; }
.hero p { margin: 0; color: rgba(255,255,255,0.78); word-break: break-all; }
.summary {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
  gap: 12px;
  margin: 18px 0;
}
.metric {
  background: white;
  border: 1px solid #e3e8ef;
  border-left: 5px solid #98a2b3;
  border-radius: 10px;
  padding: 14px;
  box-shadow: 0 2px 8px rgba(16, 24, 40, 0.04);
}
.metric span { display: block; color: #667085; font-size: 0.86rem; }
.metric strong { display: block; margin-top: 4px; font-size: 1.65rem; color: #101828; }
.metric small { display: block; margin-top: 6px; color: #667085; }
.metric-error { border-left-color: #d92d20; }
.metric-warning { border-left-color: #f79009; }
.metric-success { border-left-color: #12b76a; }
.panel {
  background: white;
  border: 1px solid #e3e8ef;
  border-radius: 12px;
  padding: 18px;
  margin: 16px 0;
  box-shadow: 0 2px 10px rgba(16, 24, 40, 0.04);
}
.panel-heading { display: flex; justify-content: space-between; gap: 16px; align-items: baseline; margin-bottom: 10px; }
h2 { margin: 0; font-size: 1.2rem; }
.section-subtitle { margin: 0; color: #667085; font-size: 0.9rem; }
table { border-collapse: collapse; width: 100%; font-size: 0.92rem; }
th, td { border-bottom: 1px solid #eaecf0; padding: 9px 10px; text-align: left; vertical-align: top; }
th { background: #f8fafc; color: #475467; font-weight: 650; }
tr:hover td { background: #fcfcfd; }
code { font-family: "Cascadia Mono", Consolas, monospace; font-size: 0.86rem; color: #344054; }
.badge {
  display: inline-block;
  min-width: 68px;
  border-radius: 999px;
  padding: 3px 9px;
  text-align: center;
  font-size: 0.78rem;
  font-weight: 700;
  text-transform: uppercase;
}
.badge-error { color: #b42318; background: #fee4e2; }
.badge-warning { color: #b54708; background: #fef0c7; }
.badge-info { color: #175cd3; background: #dbeafe; }
.empty-state {
  border: 1px dashed #cbd5e1;
  border-radius: 10px;
  color: #667085;
  background: #f8fafc;
  padding: 14px;
}
.bar-row {
  display: grid;
  grid-template-columns: minmax(160px, 280px) 1fr 86px;
  gap: 12px;
  align-items: center;
  margin: 9px 0;
}
.bar-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #344054; }
.bar-track { background: #eef2f6; height: 16px; border-radius: 999px; overflow: hidden; }
.bar { height: 100%; background: linear-gradient(90deg, #18b6a3, #fdb022, #f04438); border-radius: 999px; }
.bar-value { text-align: right; font-variant-numeric: tabular-nums; color: #344054; }
.footer { color: #667085; font-size: 0.86rem; margin: 18px 4px 4px; }
"""
    body = f"""<!doctype html>
<html><head><meta charset="utf-8"><title>LOFT-Sim Validation Report</title><style>{css}</style></head>
<body>
<main class="page">
<header class="hero">
<h1>LOFT-Sim Validation Report</h1>
<p>{html.escape(report['input'])}</p>
</header>
<div class="summary">
{summary_cards}
</div>
{_section("Network Summary", network_table, "Counts and connectivity generated from the loaded OSM network.")}
{_section("Hard Validation", _html_messages_table(hard_messages), "Errors should be fixed before simulation; warnings indicate likely authoring issues.")}
{_section("Soft Check Distribution", by_check_table, "Design diagnostics grouped by check ID.")}
{_section("Corridor Capacity Preview", _capacity_chart(soft.get('corridor_metrics', [])), "Top implied capacities from nominal_speed / assumed min_headway * 3600. In-trail spacing is not a network attribute, so these are previews, not policy.")}
{_section("Soft Diagnostic Messages", _html_messages_table(soft_messages), "Advisory checks for design quality, spacing, turn radius, and consistency.")}
<p class="footer">Generated by LOFT-Edit validation tools.</p>
</main>
</body></html>"""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(body, encoding="utf-8")
