from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any

from nicegui import app, ui

from routing import RouteResult, RoutingError, get_loop_route, get_route
from utils import (
    closest_distance_m,
    deserialize_waypoints,
    haversine_meters,
    serialize_waypoints,
    waypoint_label,
)

Coordinate = tuple[float, float]
DEFAULT_CENTER: Coordinate = (40.730610, -73.935242)
WAYPOINT_REACHED_M = 25.0
AUTO_CENTER_ZOOM = 16
STATE_STORAGE_KEY = "looptrack_state_v1"


@dataclass(slots=True)
class AppState:
    waypoints: list[Coordinate] = field(default_factory=list)
    route_points: list[Coordinate] = field(default_factory=list)
    route_distance_m: float = 0.0
    route_duration_s: float = 0.0
    current_position: Coordinate | None = None
    current_accuracy_m: float | None = None
    next_target_index: int = 0
    tracking_enabled: bool = False
    center_on_next_fix: bool = True
    last_reroute_at: float = 0.0
    profile: str = "walking"
    current_speed_mps: float | None = None
    speed_mps_smooth: float = 0.0
    speed_samples: int = 0
    last_speed_fix_at: float | None = None
    last_speed_position: Coordinate | None = None
    follow_user_position: bool = True


ui.add_head_html(
    """
    <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no" />
    """,
    shared=True,
)

ui.add_css(
    """
    body {
      background: linear-gradient(180deg, #f6f4ef 0%, #efe9df 100%);
      color: #2a2a2a;
      font-family: "Avenir Next", "Helvetica Neue", sans-serif;
    }
    .panel {
      background: #fffaf2;
      border: 1px solid #e5d8c4;
      border-radius: 12px;
      padding: 12px;
      color: #2f2a24;
    }
    .panel-warning {
      border: 1px solid #f0bf80;
      color: #6e4e2d;
      background: #fff2df;
    }
    .q-item__label,
    .q-field__label,
    .q-field__native,
    .q-field__input,
    .q-expansion-item__label,
    .q-btn__content,
    .q-icon,
    .q-field__marginal {
      color: #2f2a24 !important;
    }
    .q-field--outlined .q-field__control {
      background: #fffdf8;
      border-color: #d6c6af !important;
    }
    .leaflet-tooltip.waypoint-tag {
      background: #fff6e8;
      border: 1px solid #d2b48c;
      color: #5a4630;
      font-weight: 700;
      border-radius: 6px;
      box-shadow: 0 4px 10px rgba(70, 50, 20, 0.12);
    }
    """,
    shared=True,
)


@ui.page("/")
def main_page() -> None:
    state = AppState()
    dynamic_layers: list[Any] = []
    restored_tracking_enabled = False

    def get_user_storage() -> Any | None:
        try:
            return app.storage.user
        except RuntimeError:
            return None

    def restore_state() -> None:
        nonlocal restored_tracking_enabled
        storage = get_user_storage()
        if storage is None:
            return
        raw_state = storage.get(STATE_STORAGE_KEY)
        if not isinstance(raw_state, dict):
            return

        restored_waypoints: list[Coordinate] = []
        for item in raw_state.get("waypoints", []):
            if isinstance(item, (list, tuple)) and len(item) == 2:
                restored_waypoints.append((float(item[0]), float(item[1])))

        state.waypoints = restored_waypoints
        state.profile = str(raw_state.get("profile", state.profile))
        state.next_target_index = int(raw_state.get("next_target_index", 0))

        current_position = raw_state.get("current_position")
        if isinstance(current_position, (list, tuple)) and len(current_position) == 2:
            state.current_position = (float(current_position[0]), float(current_position[1]))

        speed_value = raw_state.get("speed_mps_smooth")
        if speed_value is not None:
            state.speed_mps_smooth = float(speed_value)

        speed_samples = raw_state.get("speed_samples")
        if speed_samples is not None:
            state.speed_samples = max(0, int(speed_samples))

        restored_tracking_enabled = bool(raw_state.get("tracking_enabled", False))
        state.tracking_enabled = restored_tracking_enabled
        state.follow_user_position = bool(raw_state.get("follow_user_position", True))
        clamp_progress()

    def persist_state() -> None:
        storage = get_user_storage()
        if storage is None:
            return
        storage[STATE_STORAGE_KEY] = {
            "waypoints": [[lat, lon] for lat, lon in state.waypoints],
            "profile": state.profile,
            "next_target_index": state.next_target_index,
            "tracking_enabled": state.tracking_enabled,
            "follow_user_position": state.follow_user_position,
            "current_position": (
                [state.current_position[0], state.current_position[1]]
                if state.current_position is not None
                else None
            ),
            "speed_mps_smooth": state.speed_mps_smooth,
            "speed_samples": state.speed_samples,
        }

    def loop_targets() -> list[Coordinate]:
        if len(state.waypoints) < 2:
            return list(state.waypoints)
        return [*state.waypoints, state.waypoints[0]]

    def reroute_threshold_m() -> float:
        if state.profile == "running":
            return 40.0
        if state.profile == "walking":
            return 45.0
        return 60.0

    def reroute_interval_s() -> float:
        if state.profile == "running":
            return 3.0
        if state.profile == "walking":
            return 4.0
        return 5.0

    def clamp_progress() -> None:
        total_targets = len(loop_targets())
        if total_targets == 0:
            state.next_target_index = 0
            return
        state.next_target_index = max(0, min(state.next_target_index, total_targets))

    def extract_latlng(args: Any) -> Coordinate | None:
        if not isinstance(args, dict):
            return None

        latlng = args.get("latlng")
        if isinstance(latlng, dict) and "lat" in latlng and "lng" in latlng:
            return float(latlng["lat"]), float(latlng["lng"])

        if "lat" in args and "lng" in args:
            return float(args["lat"]), float(args["lng"])

        return None

    def clear_dynamic_layers() -> None:
        for layer in dynamic_layers:
            leaflet_map.remove_layer(layer)
        dynamic_layers.clear()

    def draw_map() -> None:
        clear_dynamic_layers()

        if state.route_points:
            route_layer = leaflet_map.generic_layer(
                name="polyline",
                args=[
                    state.route_points,
                    {
                        "color": "#39FF14",
                        "weight": 7,
                        "opacity": 0.95,
                    },
                ],
            )
            dynamic_layers.append(route_layer)

        for idx, waypoint in enumerate(state.waypoints):
            is_reached = idx < min(state.next_target_index, len(state.waypoints))
            marker_color = "#8aa1b6" if is_reached else "#ffda57"
            if idx == 0:
                marker_color = "#39FF14" if not is_reached else "#8aa1b6"

            marker = leaflet_map.generic_layer(
                name="circleMarker",
                args=[
                    waypoint,
                    {
                        "radius": 7,
                        "color": marker_color,
                        "fillColor": marker_color,
                        "fillOpacity": 1.0,
                    },
                ],
            )
            marker.run_method(
                "bindTooltip",
                waypoint_label(idx),
                {
                    "permanent": True,
                    "direction": "top",
                    "className": "waypoint-tag",
                },
            )
            dynamic_layers.append(marker)

        if state.current_position is not None:
            user_marker = leaflet_map.generic_layer(
                name="circleMarker",
                args=[
                    state.current_position,
                    {
                        "radius": 8,
                        "color": "#00d9ff",
                        "fillColor": "#00d9ff",
                        "fillOpacity": 1.0,
                    },
                ],
            )
            user_marker.run_method("bindTooltip", "You")
            dynamic_layers.append(user_marker)

    def set_status(message: str) -> None:
        status_label.set_text(message)

    def refresh_labels() -> None:
        if state.waypoints:
            lines = [
                f"{waypoint_label(idx)}: {lat:.5f}, {lon:.5f}"
                for idx, (lat, lon) in enumerate(state.waypoints)
            ]
            waypoints_label.set_text("\n".join(lines))
        else:
            waypoints_label.set_text("Tap the map to add waypoints.")

        target_list = loop_targets()
        if state.next_target_index >= len(target_list) and target_list:
            next_text = "Loop complete"
        elif state.next_target_index < len(target_list):
            if len(state.waypoints) >= 2 and state.next_target_index == len(state.waypoints):
                target = state.waypoints[0]
                next_name = f"{waypoint_label(0)} (finish)"
            else:
                target = target_list[state.next_target_index]
                next_name = waypoint_label(state.next_target_index)

            if state.current_position is None:
                next_text = next_name
            else:
                distance = haversine_meters(state.current_position, target)
                next_text = f"{next_name} ({distance:.0f} m)"
        else:
            next_text = "n/a"

        tracking_state = "ON" if state.tracking_enabled else "OFF"
        route_km = state.route_distance_m / 1000
        route_min = state.route_duration_s / 60
        progress = f"{state.next_target_index}/{len(target_list)}" if target_list else "0/0"
        speed_kmh = state.speed_mps_smooth * 3.6 if state.speed_samples > 0 else 0.0

        metrics_label.set_text(
            f"Mode: {state.profile} | GPS: {tracking_state} | Next: {next_text} | "
            f"Route: {route_km:.2f} km ({route_min:.0f} min) | Speed: {speed_kmh:.1f} km/h | Progress: {progress}"
        )

    def apply_route_result(result: RouteResult | None) -> None:
        if result is None:
            state.route_points = []
            state.route_distance_m = 0.0
            state.route_duration_s = 0.0
            return

        state.route_points = result.coordinates
        state.route_distance_m = result.distance_m
        state.route_duration_s = result.duration_s

    def build_fallback_route(points: list[Coordinate]) -> RouteResult | None:
        if len(points) < 2:
            return None

        distance_m = 0.0
        for idx in range(len(points) - 1):
            distance_m += haversine_meters(points[idx], points[idx + 1])

        if state.profile == "walking":
            speed_mps = 1.4
        elif state.profile == "running":
            speed_mps = 2.8
        else:
            speed_mps = 4.5
        duration_s = distance_m / speed_mps if speed_mps > 0 else 0.0

        return RouteResult(
            coordinates=points,
            distance_m=distance_m,
            duration_s=duration_s,
        )

    def recompute_route(prefer_current_start: bool = False) -> None:
        if len(state.waypoints) < 2:
            apply_route_result(None)
            clamp_progress()
            draw_map()
            refresh_labels()
            return

        route_input: list[Coordinate] | None = None

        try:
            route_result: RouteResult | None
            if prefer_current_start and state.tracking_enabled and state.current_position:
                remaining_targets = loop_targets()[state.next_target_index :]
                if remaining_targets:
                    route_input = [state.current_position, *remaining_targets]
                    route_result = get_route(route_input, profile=state.profile)
                else:
                    route_result = None
            else:
                route_input = [*state.waypoints, state.waypoints[0]]
                route_result = get_loop_route(state.waypoints, profile=state.profile)

            if route_result is not None and not route_result.coordinates:
                raise RoutingError("OSRM returned an empty route geometry.")

            apply_route_result(route_result)
            set_status("Route updated.")

        except (RoutingError, ValueError) as exc:
            fallback = build_fallback_route(route_input or loop_targets())
            apply_route_result(fallback)
            if fallback is None:
                set_status(f"Routing error: {exc}")
            else:
                set_status("OSRM route unavailable. Showing direct line path.")

        clamp_progress()
        draw_map()
        refresh_labels()
        persist_state()

    def update_tracking_button() -> None:
        tracking_button.set_text("Stop GPS" if state.tracking_enabled else "Start GPS")

    def request_location(*, watch: bool, set_view: bool) -> None:
        leaflet_map.run_map_method(
            "locate",
            {
                "watch": watch,
                "setView": set_view,
                "enableHighAccuracy": True,
                "maximumAge": 3_000,
                "timeout": 12_000,
            },
        )

    def center_map_on_me() -> None:
        state.follow_user_position = True
        state.center_on_next_fix = True
        request_location(watch=False, set_view=True)
        if not state.tracking_enabled:
            set_status("Requesting current location...")
        else:
            set_status("Re-centered on your location. Auto-follow resumed.")

    def toggle_tracking() -> None:
        if state.tracking_enabled:
            state.tracking_enabled = False
            leaflet_map.run_map_method("stopLocate")
            set_status("GPS tracking paused.")
            update_tracking_button()
            refresh_labels()
            draw_map()
            persist_state()
            return

        state.tracking_enabled = True
        state.follow_user_position = True
        if state.next_target_index >= len(loop_targets()) and loop_targets():
            state.next_target_index = 0

        state.center_on_next_fix = True
        request_location(watch=True, set_view=False)
        set_status("GPS tracking enabled. Allow location permission if prompted.")
        update_tracking_button()
        refresh_labels()
        persist_state()

    def add_waypoint_from_click(event: Any) -> None:
        coordinate = extract_latlng(event.args)
        if coordinate is None:
            set_status("Unable to parse clicked location.")
            return

        if state.tracking_enabled:
            state.follow_user_position = False

        raw_insert_index = insert_index.value
        insert_at = int(raw_insert_index) if raw_insert_index is not None else -1

        if insert_at >= 0:
            insert_at = max(0, min(insert_at, len(state.waypoints)))
            state.waypoints.insert(insert_at, coordinate)
            if state.tracking_enabled and insert_at <= state.next_target_index:
                state.next_target_index = insert_at
            set_status(f"Inserted waypoint {waypoint_label(insert_at)}.")
        else:
            state.waypoints.append(coordinate)
            set_status(f"Added waypoint {waypoint_label(len(state.waypoints) - 1)}.")

        recompute_route(prefer_current_start=state.tracking_enabled)

    def handle_location_update(event: Any) -> None:
        coordinate = extract_latlng(event.args)
        if coordinate is None:
            return

        now = time.monotonic()
        derived_speed_mps: float | None = None
        state.current_position = coordinate
        if isinstance(event.args, dict) and "accuracy" in event.args:
            state.current_accuracy_m = float(event.args["accuracy"])
            speed = event.args.get("speed")
            if speed is not None:
                derived_speed_mps = max(0.0, float(speed))

        if derived_speed_mps is None and state.last_speed_position and state.last_speed_fix_at is not None:
            elapsed_s = now - state.last_speed_fix_at
            if elapsed_s >= 0.6:
                distance_m = haversine_meters(state.last_speed_position, coordinate)
                derived_speed_mps = max(0.0, distance_m / elapsed_s)

        if derived_speed_mps is not None:
            state.current_speed_mps = derived_speed_mps
            if state.speed_samples == 0:
                state.speed_mps_smooth = derived_speed_mps
            else:
                alpha = 0.35
                state.speed_mps_smooth = alpha * derived_speed_mps + (1 - alpha) * state.speed_mps_smooth
            state.speed_samples += 1

        state.last_speed_position = coordinate
        state.last_speed_fix_at = now

        if state.center_on_next_fix:
            leaflet_map.run_map_method(
                "flyTo",
                state.current_position,
                AUTO_CENTER_ZOOM,
                {"duration": 0.8, "easeLinearity": 0.25},
            )
            state.center_on_next_fix = False
        elif state.tracking_enabled and state.follow_user_position:
            leaflet_map.run_map_method(
                "panTo",
                state.current_position,
                {"animate": True, "duration": 0.6, "easeLinearity": 0.3},
            )

        if not state.tracking_enabled:
            draw_map()
            refresh_labels()
            return

        targets = loop_targets()
        reached_any = False

        while state.next_target_index < len(targets):
            target = targets[state.next_target_index]
            distance = haversine_meters(state.current_position, target)
            if distance > WAYPOINT_REACHED_M:
                break

            reached_index = state.next_target_index
            state.next_target_index += 1
            reached_any = True

            if len(state.waypoints) >= 2 and reached_index == len(state.waypoints):
                ui.notify("Loop complete.", color="positive")
            else:
                ui.notify(f"Reached waypoint {waypoint_label(reached_index)}.", color="positive")

        if reached_any:
            recompute_route(prefer_current_start=True)
        else:
            off_route_distance = closest_distance_m(state.current_position, state.route_points)
            if (
                state.route_points
                and off_route_distance > reroute_threshold_m()
                and (now - state.last_reroute_at) >= reroute_interval_s()
            ):
                state.last_reroute_at = now
                set_status(f"Off route by {off_route_distance:.0f} m. Re-routing.")
                recompute_route(prefer_current_start=True)
            else:
                draw_map()
                refresh_labels()
                persist_state()

    def handle_location_error(event: Any) -> None:
        message = "Location permission denied or unavailable."
        if isinstance(event.args, dict):
            message = event.args.get("message", message)

        if state.tracking_enabled:
            state.tracking_enabled = False
            update_tracking_button()

        set_status(
            "GPS error: "
            f"{message}. If using mobile, allow Location for browser and use https/ngrok URL."
        )
        refresh_labels()
        draw_map()
        persist_state()

    def pause_follow_on_manual_map_action(_: Any) -> None:
        if state.center_on_next_fix:
            return
        if not state.tracking_enabled or not state.follow_user_position:
            return
        state.follow_user_position = False
        set_status("Auto-follow paused while you browse the map. Tap 'Center on me' to resume.")
        persist_state()

    def clear_waypoints() -> None:
        state.waypoints.clear()
        state.next_target_index = 0
        apply_route_result(None)
        set_status("Cleared all waypoints.")
        draw_map()
        refresh_labels()
        persist_state()

    def undo_waypoint() -> None:
        if not state.waypoints:
            return

        removed = waypoint_label(len(state.waypoints) - 1)
        state.waypoints.pop()
        clamp_progress()
        set_status(f"Removed waypoint {removed}.")
        recompute_route(prefer_current_start=state.tracking_enabled)

    def export_waypoints() -> None:
        payload_box.value = serialize_waypoints(state.waypoints)
        set_status("Waypoint JSON exported below.")

    def import_waypoints() -> None:
        try:
            imported = deserialize_waypoints(payload_box.value or "")
        except ValueError as exc:
            set_status(f"Import failed: {exc}")
            return

        state.waypoints = imported
        state.next_target_index = 0
        set_status(f"Imported {len(imported)} waypoint(s).")
        recompute_route(prefer_current_start=state.tracking_enabled)

    restore_state()

    with ui.column().classes("w-full max-w-screen-md mx-auto gap-3 p-3"):
        ui.label("LoopTrack").classes("text-3xl font-bold")
        ui.label("GPS requires HTTPS (ngrok) or localhost. Local IP HTTP links can block iPhone geolocation.").classes("panel panel-warning")

        status_label = ui.label("Tap the map to add waypoints.").classes("panel")
        metrics_label = ui.label(
            "Mode: walking | GPS: OFF | Next: n/a | Route: 0.00 km (0 min) | Speed: 0.0 km/h | Progress: 0/0"
        ).classes("panel")

        with ui.row().classes("w-full items-center gap-2"):
            ui.select(
                options={"walking": "Walking", "running": "Running", "cycling": "Cycling"},
                value=state.profile,
                on_change=lambda e: (
                    setattr(state, "profile", e.value),
                    recompute_route(prefer_current_start=state.tracking_enabled),
                ),
            ).props("dense outlined")

            insert_index = ui.number("Insert Index (-1 append)", value=-1, min=-1, precision=0).props(
                "dense outlined"
            )

            tracking_button = ui.button("Start GPS", on_click=toggle_tracking, color="#1769aa")
            ui.button("Center on me", on_click=center_map_on_me, color="#0f6f8c")
            ui.button("Undo", on_click=undo_waypoint, color="#6f7a85")
            ui.button("Clear", on_click=clear_waypoints, color="#7a1f2a")

        leaflet_map = ui.leaflet(center=DEFAULT_CENTER, zoom=15).classes("w-full rounded-xl shadow-2xl").style(
            "height: 70vh; border: 2px solid #d6c6af;"
        )

        leaflet_map.on("map-click", add_waypoint_from_click)
        leaflet_map.on("map-dragstart", pause_follow_on_manual_map_action)
        leaflet_map.on("map-zoomstart", pause_follow_on_manual_map_action)
        leaflet_map.on("map-locationfound", handle_location_update)
        leaflet_map.on("map-locationerror", handle_location_error)

        with ui.expansion("Waypoint JSON Export/Import").classes("w-full panel"):
            payload_box = ui.textarea(
                value="",
                placeholder="Use Export, then edit/import JSON here...",
            ).props("outlined autogrow")

            with ui.row().classes("gap-2"):
                ui.button("Export", on_click=export_waypoints, color="#2f8f3a")
                ui.button("Import", on_click=import_waypoints, color="#8c5a1f")

        waypoints_label = ui.label("Tap the map to add waypoints.").classes("panel whitespace-pre-wrap")

    update_tracking_button()
    refresh_labels()
    if state.waypoints:
        recompute_route(prefer_current_start=restored_tracking_enabled)
    if restored_tracking_enabled:
        set_status("Session restored. Resuming GPS tracking.")
        request_location(watch=True, set_view=False)
    elif state.waypoints:
        set_status("Session restored.")

    # Request a single location fix shortly after load to center map on the user.
    if state.current_position is None and not restored_tracking_enabled:
        ui.timer(0.8, center_map_on_me, once=True)


ui.run(
    title="LoopTrack",
    port=8080,
    reload=False,
    storage_secret=os.environ.get("LOOPTRACK_STORAGE_SECRET", "looptrack-local-storage-secret"),
)
