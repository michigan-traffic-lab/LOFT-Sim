from __future__ import annotations

from loft.config import settings
from loft.core.infrastructure import NodeType
from loft.models import MissionPlan, MissionSegment


class MissionPlanner:
    """
    Converts a corridor route into explicit mission segments.

    Route assignment intentionally stays simple for now: the network still
    supplies the shortest path, and this planner expands that path into
    operationally meaningful segments.
    """

    def build_plan(self, start_node, end_node, path_corridors, speed_profile=None) -> MissionPlan:
        if not path_corridors:
            raise ValueError("A mission path must contain at least one corridor.")
        if path_corridors[0].start_node is not start_node or path_corridors[-1].end_node is not end_node:
            raise ValueError("Mission path endpoints do not match its requested origin/destination.")
        if any(
            upstream.end_node is not downstream.start_node
            for upstream, downstream in zip(path_corridors, path_corridors[1:])
        ):
            raise ValueError("A mission path must be a consecutive head-to-tail corridor chain.")
        interior_vertiports = [
            corridor.end_node
            for corridor in path_corridors[:-1]
            if corridor.end_node.node_type == NodeType.VERTIPORT
        ]
        if interior_vertiports:
            ids = ", ".join(_public_node_id(node) for node in interior_vertiports)
            raise ValueError(
                f"A mission path cannot contain interior vertiport stop(s) {ids}; "
                "multi-stop itineraries are not supported yet: split the "
                "itinerary into separate route legs (landing at intermediate "
                "vertiports is a planned feature)."
            )
        speed_profile_by_corridor = {
            row.get("corridor_id"): row
            for row in (speed_profile or [])
            if row.get("corridor_id")
        }
        segments = [
            MissionSegment(
                segment_type="hover",
                start_node_id=_public_node_id(start_node),
                end_node_id=_public_node_id(start_node),
                target_altitude_m=getattr(start_node, "z", 0.0),
                description="Departure pad / hover segment",
            )
        ]

        for idx, corridor in enumerate(path_corridors):
            nominal_speed_mps = getattr(corridor, "speed_mps", None)
            if nominal_speed_mps is None:
                nominal_speed_mps = settings.active.vehicle.cruise_speed_mps
            speed_plan = speed_profile_by_corridor.get(corridor.corridor_id, {})
            if speed_plan:
                nominal_speed_mps = float(speed_plan.get("max_speed_mps", nominal_speed_mps))

            speed_profile_points = tuple(
                sorted(
                    (float(s), float(v))
                    for s, v in speed_plan.get("points", [])
                )
            )

            segments.append(
                MissionSegment(
                    # Planned climb/cruise/descent is evaluated locally from
                    # the 3-D path slope by BehaviorIntentModel. One corridor
                    # can contain multiple vertical phases.
                    segment_type="cruise",
                    corridor_id=corridor.corridor_id,
                    start_node_id=_public_node_id(corridor.start_node),
                    end_node_id=_public_node_id(corridor.end_node),
                    # Zero is the guidance sentinel for following the local
                    # 3-D waypoint altitude rather than a corridor-wide layer.
                    target_altitude_m=0.0,
                    nominal_ground_speed_mps=nominal_speed_mps,
                    speed_profile_points=speed_profile_points,
                    description=f"Traverse corridor {corridor.corridor_id}",
                )
            )

            if idx < len(path_corridors) - 1:
                segments.append(
                    MissionSegment(
                        segment_type="turn",
                        corridor_id=corridor.corridor_id,
                        start_node_id=_public_node_id(corridor.end_node),
                        end_node_id=_public_node_id(corridor.end_node),
                        target_altitude_m=corridor.get_coords(corridor.length)[2],
                        nominal_ground_speed_mps=(
                            0.7 * settings.active.vehicle.cruise_speed_mps
                        ),
                        description="Turn / merge at network node",
                    )
                )

        segments.append(
            MissionSegment(
                segment_type="hover",
                start_node_id=_public_node_id(end_node),
                end_node_id=_public_node_id(end_node),
                target_altitude_m=getattr(end_node, "z", 0.0),
                description="Arrival pad / hover segment",
            )
        )

        corridor_segment_indices = [
            idx
            for idx, segment in enumerate(segments)
            if segment.corridor_id is not None
            and segment.segment_type in {"climb", "cruise", "descend"}
        ]
        return MissionPlan(
            segments=segments,
            corridor_segment_indices=corridor_segment_indices,
        )


def _public_node_id(node) -> str:
    return str(node.node_id)
