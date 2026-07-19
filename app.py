from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from nicegui import app, events, run, ui

from geocoding import GeocodingError, SearchResult, search_locations
from routing import RouteResult, RoutingError, get_loop_route, get_route
from utils import (
    closest_distance_m,
    decode_share_route,
    deserialize_gpx,
    deserialize_waypoints,
    encode_share_route,
    haversine_meters,
    reduce_coordinates,
    serialize_gpx,
    serialize_waypoints,
    waypoint_label,
)

Coordinate = tuple[float, float]
DEFAULT_CENTER: Coordinate = (25.0375, 121.5637)
WAYPOINT_REACHED_M = 25.0
AUTO_CENTER_ZOOM = 16
STATE_STORAGE_KEY = "looptrack_state_v2"
APP_PORT = int(os.environ.get("PORT", "8081"))
MAX_IMPORT_BYTES = 2 * 1024 * 1024
PROFILE_LABELS = {"walking": "健走", "running": "跑步", "cycling": "單車"}
PROFILE_SPEED_MPS = {"walking": 1.4, "running": 2.8, "cycling": 4.5}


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
    <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover" />
    <meta name="theme-color" content="#fbf7ef" />
    <meta name="apple-mobile-web-app-capable" content="yes" />
    <meta name="apple-mobile-web-app-status-bar-style" content="default" />
    <meta name="apple-mobile-web-app-title" content="LoopTrack" />
    """,
    shared=True,
)

ui.add_css(
    """
    :root {
      /* Color tokens */
      --color-canvas: #fbf7ef;
      --color-surface: #fffdf8;
      --color-surface-strong: #ffffff;
      --color-ink: #173042;
      --color-ink-soft: #334d5f;
      --color-muted: #5c6e79;
      --color-coral: #f0745b;
      --color-coral-hover: #e2644c;
      --color-coral-pressed: #d65842;
      --color-coral-soft: #fde8df;
      --color-mint: #cfe9da;
      --color-mint-strong: #acd7c2;
      --color-mint-soft: #edf7f1;
      --color-line: #ded9ce;
      --color-line-strong: #c9c3b8;
      --color-success: #21664f;
      --color-success-bg: #e3f2e9;
      --color-warning: #81551b;
      --color-warning-bg: #fff0cf;
      --color-danger: #a13f42;
      --color-danger-bg: #fbe8e7;
      --q-primary: #f0745b;
      --q-secondary: #cfe9da;
      --q-accent: #173042;
      --q-positive: #21664f;
      --q-negative: #a13f42;
      --q-info: #274f65;
      --q-warning: #81551b;

      /* Type, spacing, radius, shadow and motion tokens */
      --font-sans: "Avenir Next", "Nunito Sans", "Noto Sans TC", ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
      --space-1: 4px;
      --space-2: 8px;
      --space-3: 16px;
      --space-4: 24px;
      --space-5: 32px;
      --space-6: 48px;
      --space-7: 64px;
      --space-8: 80px;
      --radius-control: 16px;
      --radius-card-sm: 18px;
      --radius-card: 24px;
      --radius-pill: 999px;
      --shadow-sm: 0 2px 8px rgba(23, 48, 66, .07);
      --shadow-md: 0 12px 28px rgba(23, 48, 66, .09);
      --shadow-lg: 0 22px 54px rgba(23, 48, 66, .12);
      --motion-fast: 140ms;
      --motion-base: 220ms;
      --ease-spring: cubic-bezier(.22, 1, .36, 1);
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0;
      background: var(--color-canvas);
      color: var(--color-ink);
      font-family: var(--font-sans);
      min-height: 100vh;
      -webkit-font-smoothing: antialiased;
    }
    .q-layout, .q-page-container, .q-page { background: transparent !important; }
    .app-shell { width: min(1320px, 100%); margin: 0 auto; padding: 0 var(--space-4) var(--space-7); }
    .site-header {
      width: min(1320px, calc(100% - 48px)); min-height: 80px; margin: 0 auto;
      display: flex; align-items: center; justify-content: space-between; gap: var(--space-3);
      border-bottom: 1px solid rgba(23, 48, 66, .11);
    }
    .brand-lockup { display: flex; align-items: center; gap: 12px; min-width: 0; }
    .brand-mark {
      width: 44px; height: 44px; border-radius: 15px; display: grid; place-items: center;
      color: var(--color-ink); background: var(--color-coral);
      box-shadow: 4px 4px 0 var(--color-ink);
      transform: rotate(-2deg);
    }
    .brand-name { font-size: 1rem; line-height: 1; font-weight: 800; letter-spacing: .08em; }
    .brand-descriptor { color: var(--color-muted); font-size: .76rem; font-weight: 600; margin-top: 5px; }
    .header-chip {
      min-height: 44px; padding: 0 16px; display: flex; align-items: center; gap: 8px;
      border-radius: var(--radius-pill); background: var(--color-mint); color: var(--color-ink);
      font-size: .79rem; font-weight: 700;
    }
    .header-chip-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--color-success); }
    .hero {
      position: relative; width: 100%; padding: var(--space-7) 0 var(--space-6);
      display: grid; grid-template-columns: minmax(0, 1.25fr) minmax(320px, .75fr); gap: var(--space-6); align-items: end;
    }
    .eyebrow {
      color: var(--color-coral-pressed); font-size: .76rem; font-weight: 800;
      letter-spacing: .14em; line-height: 1.4; text-transform: uppercase;
    }
    .page-title {
      max-width: 760px; margin-top: 12px; font-size: clamp(2.7rem, 5.2vw, 5.1rem);
      font-weight: 800; line-height: .98; letter-spacing: -.055em;
    }
    .title-accent, .page-title span { color: var(--color-coral-pressed); }
    .page-subtitle { max-width: 650px; color: var(--color-ink-soft); font-size: 1.05rem; line-height: 1.75; margin-top: var(--space-3); }
    .hero-note {
      width: 100%; padding: var(--space-4); border: 1px solid var(--color-line);
      border-radius: var(--radius-card); background: var(--color-surface);
      box-shadow: var(--shadow-sm);
    }
    .hero-note-title { font-size: .83rem; font-weight: 800; letter-spacing: .08em; text-transform: uppercase; }
    .step-list { width: 100%; margin-top: var(--space-3); display: grid; gap: 12px; }
    .step-row { width: 100%; display: grid; grid-template-columns: 40px 1fr; gap: 12px; align-items: center; }
    .step-number {
      width: 40px; height: 40px; border-radius: 14px; display: grid; place-items: center;
      background: var(--color-mint); color: var(--color-ink); font-size: .78rem; font-weight: 800;
    }
    .step-row:nth-child(2) .step-number { background: var(--color-coral-soft); }
    .step-copy { color: var(--color-ink-soft); font-size: .87rem; line-height: 1.45; }
    .section-heading { width: 100%; margin-bottom: var(--space-4); display: flex; align-items: end; justify-content: space-between; gap: var(--space-3); }
    .section-title-large { font-size: clamp(1.65rem, 3vw, 2.35rem); font-weight: 800; line-height: 1.1; letter-spacing: -.035em; }
    .section-helper { max-width: 480px; color: var(--color-muted); font-size: .88rem; line-height: 1.6; text-align: right; }
    .workspace { width: 100%; min-width: 0; display: grid; grid-template-columns: minmax(0, 1fr) 400px; gap: var(--space-4); align-items: start; }
    .surface {
      background: var(--color-surface); border: 1px solid var(--color-line);
      border-radius: var(--radius-card); box-shadow: var(--shadow-md);
    }
    .map-card { width: 100%; min-width: 0; overflow: hidden; }
    .map-toolbar { padding: var(--space-3); border-bottom: 1px solid var(--color-line); background: var(--color-surface-strong); }
    .search-field .q-field__control { border-radius: var(--radius-control) !important; background: #f8f5ee; }
    .search-field .q-field__native::placeholder { color: var(--color-muted); opacity: 1; }
    .map-shell { position: relative; width: 100%; min-width: 0; }
    .route-map { height: min(70vh, 720px); min-height: 560px; width: 100%; z-index: 1; background: #e7eee7; }
    .map-actions {
      position: absolute; z-index: 500; top: var(--space-3); right: var(--space-3); display: flex; flex-direction: column; gap: var(--space-2);
    }
    .q-btn.map-action {
      width: 44px; height: 44px; min-width: 44px !important; min-height: 44px !important;
      color: var(--color-ink) !important; background: var(--color-surface-strong) !important;
      border: 1px solid var(--color-line); box-shadow: var(--shadow-md);
    }
    .map-hint {
      position: absolute; z-index: 500; left: 50%; bottom: var(--space-3); transform: translateX(-50%);
      white-space: nowrap; border-radius: var(--radius-pill); padding: 10px 16px; color: #fff;
      background: rgba(23,48,66,.92); box-shadow: var(--shadow-md); font-size: .79rem; font-weight: 700;
      pointer-events: none;
    }
    .side-stack { gap: var(--space-3); }
    .panel { padding: var(--space-4); }
    .overview-panel { background: var(--color-ink); color: #fff; border-color: var(--color-ink); }
    .section-title { font-size: .98rem; font-weight: 800; letter-spacing: -.015em; }
    .section-kicker { color: var(--color-muted); font-size: .78rem; font-weight: 600; line-height: 1.5; }
    .overview-panel .section-kicker { color: #b9c5cb; }
    .status-bar {
      width: 100%; min-height: 52px; padding: 11px 13px; border-radius: var(--radius-control); gap: 9px;
      align-items: center; font-size: .82rem; font-weight: 700; line-height: 1.45;
    }
    .status-info { background: #e8f0f4; color: #274f65; }
    .status-success { background: var(--color-success-bg); color: var(--color-success); }
    .status-warn { background: var(--color-warning-bg); color: var(--color-warning); }
    .status-error { background: var(--color-danger-bg); color: var(--color-danger); }
    .metrics-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; width: 100%; }
    .metric { background: rgba(255,255,255,.09); border: 1px solid rgba(255,255,255,.09); border-radius: var(--radius-control); padding: 14px 11px; min-width: 0; }
    .metric-value { font-size: 1.05rem; font-weight: 800; line-height: 1.15; letter-spacing: -.03em; }
    .metric-label { color: #b9c5cb; font-size: .69rem; font-weight: 600; margin-top: 6px; }
    .profile-toggle { width: 100%; padding: 4px; border-radius: var(--radius-control); background: rgba(255,255,255,.1); }
    .profile-toggle .q-btn { min-height: 44px; border-radius: 12px !important; color: #dce4e8 !important; font-size: .8rem; font-weight: 750; }
    .profile-toggle .q-btn[aria-pressed="true"] { background: var(--color-mint) !important; color: var(--color-ink) !important; box-shadow: var(--shadow-sm); }
    .q-btn.primary-action {
      width: 100%; min-height: 52px; border-radius: var(--radius-control) !important; background: var(--color-coral) !important;
      color: var(--color-ink) !important; font-weight: 800; box-shadow: 0 8px 0 rgba(0,0,0,.18);
    }
    .q-btn.primary-action.is-tracking { background: var(--color-mint) !important; }
    .secondary-action { min-height: 44px; border-radius: var(--radius-control) !important; color: var(--color-ink) !important; border-color: var(--color-line-strong) !important; font-weight: 700; }
    .overview-panel .secondary-action { color: #fff !important; border-color: rgba(255,255,255,.35) !important; }
    .danger-action { color: var(--color-danger) !important; }
    .overview-panel .danger-action { color: #ffd3d0 !important; }
    .waypoint-list { max-height: 240px; overflow-y: auto; padding-right: 3px; }
    .waypoint-row { width: 100%; min-height: 56px; padding: 8px 5px 8px 8px; border-radius: var(--radius-control); background: #f7f3eb; border: 1px solid transparent; }
    .waypoint-badge {
      width: 32px; height: 32px; border-radius: 11px; display: grid; place-items: center;
      background: var(--color-coral); color: var(--color-ink); font-size: .72rem; font-weight: 800; flex: 0 0 auto;
    }
    .waypoint-coord { color: var(--color-muted); font-size: .7rem; font-variant-numeric: tabular-nums; }
    .mini-btn { width: 44px; height: 44px; min-width: 44px !important; min-height: 44px !important; color: var(--color-muted) !important; }
    .empty-state { width: 100%; padding: 22px 16px; border: 1px dashed var(--color-line-strong); border-radius: var(--radius-control); color: var(--color-muted); text-align: center; font-size: .82rem; line-height: 1.6; background: #faf7f0; }
    .tool-row .q-btn { flex: 1 1 0; }
    .utility-expansion { border-top: 1px solid var(--color-line); }
    .trust-note { margin-top: var(--space-4); padding: 0 4px; display: flex; align-items: center; gap: 8px; color: var(--color-muted); font-size: .76rem; line-height: 1.5; }
    .q-field--outlined .q-field__control { min-height: 48px; border-radius: var(--radius-control); }
    .q-btn { text-transform: none; min-height: 44px; transition: transform var(--motion-base) var(--ease-spring), background-color var(--motion-base) ease, border-color var(--motion-base) ease, box-shadow var(--motion-base) var(--ease-spring), color var(--motion-base) ease; }
    .q-btn:not(.disabled):not([disabled]):hover { transform: translateY(-2px); }
    .q-btn.primary-action:not(.disabled):not([disabled]):hover { background: var(--color-coral-hover) !important; box-shadow: 0 10px 0 rgba(0,0,0,.2); }
    .q-btn:not(.disabled):not([disabled]):active { transform: translateY(1px) scale(.985); box-shadow: var(--shadow-sm); transition-duration: var(--motion-fast); }
    .q-btn.disabled, .q-btn[disabled], .q-field--disabled { opacity: .48 !important; cursor: not-allowed !important; filter: saturate(.6); }
    .q-btn:focus-visible, .q-field--focused .q-field__control, .q-expansion-item:focus-visible { outline: 3px solid rgba(240,116,91,.42); outline-offset: 3px; }
    .q-field__control:hover::before { border-color: var(--color-ink-soft) !important; }
    .waypoint-row:hover { border-color: var(--color-mint-strong); }
    .q-uploader { border-radius: var(--radius-control); overflow: hidden; box-shadow: none; }
    .q-uploader .q-uploader__header { background: var(--color-mint) !important; color: var(--color-ink) !important; }
    .q-dialog__inner > .q-card { border-radius: var(--radius-card) !important; background: var(--color-surface); box-shadow: var(--shadow-lg); }
    .leaflet-tooltip.waypoint-tag {
      background: var(--color-ink); border: 0; color: white; font-weight: 800; border-radius: 9px;
      box-shadow: var(--shadow-sm); padding: 5px 8px;
    }
    .leaflet-tooltip.waypoint-tag::before { border-top-color: var(--color-ink); }
    .route-spinner { color: var(--color-coral); }
    .footer-note { margin-top: var(--space-6); padding-top: var(--space-4); border-top: 1px solid var(--color-line); color: var(--color-muted); font-size: .78rem; line-height: 1.6; }

    @media (max-width: 1024px) {
      .hero { grid-template-columns: 1fr 320px; gap: var(--space-4); padding-top: var(--space-6); }
      .workspace { grid-template-columns: 1fr; }
      .side-stack { display: grid; grid-template-columns: 1fr 1fr; align-items: start; }
      .side-stack > :last-child { grid-column: 1 / -1; }
      .route-map { height: 58vh; min-height: 500px; }
    }
    @media (max-width: 767px) {
      .site-header { width: calc(100% - 32px); min-height: 72px; }
      .brand-descriptor { display: none; }
      .header-chip { padding: 0 12px; font-size: .72rem; }
      .app-shell { padding: 0 var(--space-3) calc(var(--space-5) + env(safe-area-inset-bottom)); }
      .hero { grid-template-columns: 1fr; gap: var(--space-4); padding: var(--space-5) 0 var(--space-6); }
      .page-title { font-size: clamp(2.55rem, 12vw, 3.8rem); max-width: 560px; }
      .page-subtitle { font-size: .98rem; line-height: 1.65; }
      .hero-note { padding: 20px; }
      .step-list { grid-template-columns: repeat(3, 1fr); gap: 8px; }
      .step-row { grid-template-columns: 1fr; align-items: start; gap: 8px; }
      .step-copy { font-size: .76rem; }
      .section-heading { align-items: start; flex-direction: column; }
      .section-helper { text-align: left; }
      .workspace { gap: var(--space-3); }
      .surface { border-radius: var(--radius-card); }
      .map-toolbar { padding: 12px; }
      .route-map { height: 56vh; min-height: 430px; }
      .map-actions { top: 12px; right: 12px; }
      .map-hint { bottom: 12px; max-width: calc(100% - 24px); overflow: hidden; text-overflow: ellipsis; }
      .side-stack { display: flex; }
      .panel { padding: 20px; }
      .metrics-grid { gap: 7px; }
      .metric { padding: 13px 8px; }
      .footer-note { margin-top: var(--space-5); }
    }
    @media (max-width: 479px) {
      .header-chip .chip-copy { display: none; }
      .header-chip { width: 44px; padding: 0; justify-content: center; }
      .hero { padding-top: var(--space-5); }
      .hero-note-title { font-size: .75rem; }
      .map-toolbar > .q-row { flex-wrap: wrap !important; }
      .map-toolbar .search-field { flex-basis: calc(100% - 54px); }
      .map-toolbar .q-select { flex-basis: 100%; }
      .map-toolbar .secondary-action { width: 100%; }
      .route-map { height: 52vh; min-height: 390px; }
      .tool-row { flex-wrap: wrap !important; }
      .tool-row .q-btn { min-width: calc(50% - 4px); }
    }
    @media (prefers-reduced-motion: reduce) {
      html { scroll-behavior: auto; }
      *, *::before, *::after { scroll-behavior: auto !important; transition-duration: .01ms !important; animation-duration: .01ms !important; animation-iteration-count: 1 !important; }
      .q-btn:not(.disabled):not([disabled]):hover, .q-btn:not(.disabled):not([disabled]):active { transform: none; }
    }
    """,
    shared=True,
)


@ui.page("/")
def main_page(route: str | None = None) -> None:
    ui.colors(
        primary="#f0745b",
        secondary="#cfe9da",
        accent="#173042",
        positive="#21664f",
        negative="#a13f42",
        info="#274f65",
        warning="#81551b",
        mint="#cfe9da",
    )
    state = AppState()
    route_layers: list[Any] = []
    user_marker: Any | None = None
    accuracy_layer: Any | None = None
    route_request_id = 0
    search_result_lookup: dict[str, SearchResult] = {}
    selected_search_result: SearchResult | None = None
    initial_status = "點一下地圖，加入第一個路線點。"
    initial_tone = "info"

    def loop_targets() -> list[Coordinate]:
        if len(state.waypoints) < 2:
            return list(state.waypoints)
        return [*state.waypoints, state.waypoints[0]]

    def clamp_progress() -> None:
        total_targets = len(loop_targets())
        state.next_target_index = max(0, min(state.next_target_index, total_targets))

    def get_user_storage() -> Any | None:
        try:
            return app.storage.user
        except RuntimeError:
            return None

    def restore_state() -> None:
        nonlocal initial_status, initial_tone
        storage = get_user_storage()
        if storage is not None:
            raw_state = storage.get(STATE_STORAGE_KEY)
            if isinstance(raw_state, dict):
                restored: list[Coordinate] = []
                for item in raw_state.get("waypoints", []):
                    if isinstance(item, (list, tuple)) and len(item) == 2:
                        try:
                            lat, lon = float(item[0]), float(item[1])
                        except (TypeError, ValueError):
                            continue
                        if -90 <= lat <= 90 and -180 <= lon <= 180:
                            restored.append((lat, lon))
                state.waypoints = restored[:40]
                stored_profile = str(raw_state.get("profile", state.profile))
                if stored_profile in PROFILE_LABELS:
                    state.profile = stored_profile
                state.next_target_index = int(raw_state.get("next_target_index", 0))
                if state.waypoints:
                    initial_status = "已還原上次規劃的路線。"
                    initial_tone = "success"

        if route:
            try:
                shared_waypoints, shared_profile = decode_share_route(route)
            except ValueError:
                initial_status = "這個分享連結似乎不完整，別擔心，你原本的路線仍在。"
                initial_tone = "warn"
            else:
                state.waypoints = shared_waypoints
                state.profile = shared_profile
                state.next_target_index = 0
                initial_status = "已載入分享路線，你可以繼續編輯。"
                initial_tone = "success"
        clamp_progress()

    def persist_state() -> None:
        storage = get_user_storage()
        if storage is None:
            return
        storage[STATE_STORAGE_KEY] = {
            "waypoints": [[lat, lon] for lat, lon in state.waypoints],
            "profile": state.profile,
            "next_target_index": state.next_target_index,
        }

    restore_state()

    def extract_latlng(args: Any) -> Coordinate | None:
        if not isinstance(args, dict):
            return None
        latlng = args.get("latlng")
        if isinstance(latlng, dict) and "lat" in latlng and "lng" in latlng:
            return float(latlng["lat"]), float(latlng["lng"])
        if "lat" in args and "lng" in args:
            return float(args["lat"]), float(args["lng"])
        return None

    def set_status(message: str, tone: str = "info", icon: str | None = None) -> None:
        icon_by_tone = {
            "info": "info",
            "success": "check_circle",
            "warn": "warning",
            "error": "error",
        }
        status_label.set_text(message)
        status_icon.set_name(icon or icon_by_tone.get(tone, "info"))
        status_bar.classes(remove="status-info status-success status-warn status-error")
        status_bar.classes(f"status-{tone}")

    def format_duration(seconds: float) -> str:
        if seconds <= 0:
            return "—"
        minutes = max(1, round(seconds / 60))
        if minutes < 60:
            return f"{minutes} 分"
        hours, remaining = divmod(minutes, 60)
        return f"{hours} 小時 {remaining:02d} 分"

    def refresh_metrics_and_controls() -> None:
        distance_km = state.route_distance_m / 1000
        distance_value.set_text(f"{distance_km:.2f} km" if distance_km else "—")
        duration_value.set_text(format_duration(state.route_duration_s))
        if state.route_distance_m > 0 and state.route_duration_s > 0:
            if state.profile == "cycling":
                average_kmh = state.route_distance_m / state.route_duration_s * 3.6
                detail_value.set_text(f"{average_kmh:.1f} km/h")
                detail_caption.set_text("預估均速")
            else:
                pace_seconds = state.route_duration_s / (state.route_distance_m / 1000)
                pace_min, pace_sec = divmod(round(pace_seconds), 60)
                detail_value.set_text(f"{pace_min}:{pace_sec:02d} /km")
                detail_caption.set_text("預估配速")
        else:
            detail_value.set_text("—")
            detail_caption.set_text("預估配速" if state.profile != "cycling" else "預估均速")

        targets = loop_targets()
        if targets and state.next_target_index >= len(targets):
            progress_text = "已完成"
        elif targets:
            progress_text = f"{state.next_target_index}/{len(targets)}"
        else:
            progress_text = "尚未開始"
        if state.tracking_enabled and state.speed_samples:
            progress_text += f" · {state.speed_mps_smooth * 3.6:.1f} km/h"
        progress_label.set_text(progress_text)

        tracking_button.set_text("結束導航" if state.tracking_enabled else "開始 GPS 導航")
        tracking_button.set_icon("stop_circle" if state.tracking_enabled else "navigation")
        tracking_button.classes(remove="is-tracking")
        if state.tracking_enabled:
            tracking_button.classes("is-tracking")
        undo_button.set_enabled(bool(state.waypoints))
        clear_button.set_enabled(bool(state.waypoints))
        fit_button.set_enabled(bool(state.route_points or state.waypoints))
        share_button.set_enabled(bool(state.waypoints))
        gpx_export_button.set_enabled(bool(state.route_points or state.waypoints))

        insert_options: dict[str, str] = {"append": "加到最後"}
        for index in range(len(state.waypoints)):
            insert_options[f"after:{index}"] = f"加在 {waypoint_label(index)} 之後"
        current_insert = str(insert_position.value or "append")
        insert_position.options = insert_options
        insert_position.set_value(current_insert if current_insert in insert_options else "append")
        waypoint_count_label.set_text(f"{len(state.waypoints)} 個點")

    def apply_route_result(result: RouteResult | None) -> None:
        if result is None:
            state.route_points = []
            state.route_distance_m = 0.0
            state.route_duration_s = 0.0
            return
        state.route_points = result.coordinates
        state.route_distance_m = result.distance_m
        # Public routers optimize the path, while LoopTrack owns the activity
        # estimate so walking, running, and cycling never show car-like ETAs.
        state.route_duration_s = result.distance_m / PROFILE_SPEED_MPS[state.profile]

    def build_fallback_route(points: list[Coordinate]) -> RouteResult | None:
        if len(points) < 2:
            return None
        distance_m = sum(
            haversine_meters(points[index], points[index + 1])
            for index in range(len(points) - 1)
        )
        duration_s = distance_m / PROFILE_SPEED_MPS[state.profile]
        return RouteResult(points, distance_m, duration_s)

    def clear_route_layers() -> None:
        for layer in list(route_layers):
            if layer in leaflet_map.layers:
                leaflet_map.remove_layer(layer)
        route_layers.clear()

    def draw_route_layers() -> None:
        clear_route_layers()
        if state.route_points:
            outline = leaflet_map.generic_layer(
                name="polyline",
                args=[state.route_points, {"color": "#fffdf8", "weight": 10, "opacity": 0.96}],
            )
            route_line = leaflet_map.generic_layer(
                name="polyline",
                args=[state.route_points, {"color": "#d65842", "weight": 6, "opacity": 0.98}],
            )
            route_layers.extend([outline, route_line])

        for index, waypoint in enumerate(state.waypoints):
            reached = index < min(state.next_target_index, len(state.waypoints))
            color = "#789286" if reached else ("#f0745b" if index == 0 else "#173042")
            marker = leaflet_map.generic_layer(
                name="circleMarker",
                args=[
                    waypoint,
                    {
                        "radius": 8 if index == 0 else 7,
                        "color": "#ffffff",
                        "weight": 3,
                        "fillColor": color,
                        "fillOpacity": 1.0,
                    },
                ],
            )
            marker.run_method(
                "bindTooltip",
                waypoint_label(index),
                {"permanent": True, "direction": "top", "className": "waypoint-tag", "offset": [0, -5]},
            )
            route_layers.append(marker)

    def update_position_layers() -> None:
        nonlocal user_marker, accuracy_layer
        if state.current_position is None:
            return
        if accuracy_layer is None:
            accuracy_layer = leaflet_map.generic_layer(
                name="circle",
                args=[
                    state.current_position,
                    {
                        "radius": state.current_accuracy_m or 20,
                        "color": "#2f9de0",
                        "weight": 1,
                        "fillColor": "#64b5e8",
                        "fillOpacity": 0.12,
                        "interactive": False,
                    },
                ],
            )
        else:
            accuracy_layer.run_method("setLatLng", state.current_position)
            accuracy_layer.run_method("setRadius", state.current_accuracy_m or 20)
        if user_marker is None:
            user_marker = leaflet_map.generic_layer(
                name="circleMarker",
                args=[
                    state.current_position,
                    {"radius": 8, "color": "#ffffff", "weight": 3, "fillColor": "#168ed3", "fillOpacity": 1.0},
                ],
            )
            user_marker.run_method("bindTooltip", "目前位置", {"direction": "top"})
        else:
            user_marker.run_method("setLatLng", state.current_position)
        if user_marker is not None:
            user_marker.run_method("bringToFront")

    def fit_route() -> None:
        points = state.route_points or state.waypoints
        if not points:
            set_status("先在地圖上加入路線點。", "warn")
            return
        if len(points) == 1:
            leaflet_map.run_map_method("setView", points[0], AUTO_CENTER_ZOOM)
        else:
            latitudes = [point[0] for point in points]
            longitudes = [point[1] for point in points]
            bounds = [[min(latitudes), min(longitudes)], [max(latitudes), max(longitudes)]]
            leaflet_map.run_map_method("fitBounds", bounds, {"padding": [36, 36], "maxZoom": 16})
        state.follow_user_position = False

    async def recompute_route(*, prefer_current_start: bool = False, fit_after: bool = False) -> None:
        nonlocal route_request_id
        route_request_id += 1
        request_id = route_request_id
        if len(state.waypoints) < 2:
            apply_route_result(None)
            clamp_progress()
            draw_route_layers()
            refresh_metrics_and_controls()
            waypoint_list.refresh()
            persist_state()
            return

        route_spinner.set_visibility(True)
        set_status("正在貼合道路並計算路線…", "info", "route")
        route_input: list[Coordinate]
        try:
            if prefer_current_start and state.tracking_enabled and state.current_position:
                remaining_targets = loop_targets()[state.next_target_index:]
                if not remaining_targets:
                    return
                route_input = [state.current_position, *remaining_targets]
                route_result = await run.io_bound(get_route, route_input, state.profile)
            else:
                route_input = [*state.waypoints, state.waypoints[0]]
                route_result = await run.io_bound(get_loop_route, state.waypoints, state.profile)
            if request_id != route_request_id:
                return
            if not route_result.coordinates:
                raise RoutingError("Routing service returned an empty route.")
            apply_route_result(route_result)
            set_status("路線已更新，可以繼續加點或開始導航。", "success")
        except (RoutingError, ValueError) as exc:
            if request_id != route_request_id:
                return
            fallback = build_fallback_route(route_input)
            apply_route_result(fallback)
            if fallback is None:
                set_status("這次沒有算出路線。請移動其中一個點，我們再試一次。", "error")
            else:
                set_status("道路服務暫時無法使用，先以直線預覽；稍後可再試。", "warn")
        finally:
            if request_id == route_request_id:
                route_spinner.set_visibility(False)

        if request_id != route_request_id:
            return
        clamp_progress()
        draw_route_layers()
        update_position_layers()
        refresh_metrics_and_controls()
        waypoint_list.refresh()
        persist_state()
        if fit_after:
            fit_route()

    async def set_profile(event: events.ValueChangeEventArguments) -> None:
        profile = str(event.value)
        if profile not in PROFILE_LABELS or profile == state.profile:
            return
        state.profile = profile
        state.next_target_index = 0
        await recompute_route(fit_after=False)

    async def add_waypoint(coordinate: Coordinate) -> None:
        if len(state.waypoints) >= 40:
            set_status("為維持效能，每條路線最多 40 個規劃點。", "warn")
            return
        insert_value = str(insert_position.value or "append")
        if insert_value.startswith("after:"):
            try:
                insert_at = int(insert_value.split(":", 1)[1]) + 1
            except ValueError:
                insert_at = len(state.waypoints)
            insert_at = max(0, min(insert_at, len(state.waypoints)))
            state.waypoints.insert(insert_at, coordinate)
            if insert_at <= state.next_target_index and state.tracking_enabled:
                state.next_target_index = insert_at
        else:
            insert_at = len(state.waypoints)
            state.waypoints.append(coordinate)
        state.follow_user_position = False
        set_status(f"已加入路線點 {waypoint_label(insert_at)}。", "success")
        await recompute_route(prefer_current_start=state.tracking_enabled)

    async def add_waypoint_from_click(event: Any) -> None:
        coordinate = extract_latlng(event.args)
        if coordinate is None:
            set_status("剛才沒有接到位置，再點一次地圖就好。", "error")
            return
        await add_waypoint(coordinate)

    async def move_waypoint(index: int, offset: int) -> None:
        destination = index + offset
        if not 0 <= index < len(state.waypoints) or not 0 <= destination < len(state.waypoints):
            return
        state.waypoints[index], state.waypoints[destination] = (
            state.waypoints[destination],
            state.waypoints[index],
        )
        state.next_target_index = 0
        set_status("已調整路線點順序。", "success")
        await recompute_route(prefer_current_start=state.tracking_enabled)

    async def remove_waypoint(index: int) -> None:
        if not 0 <= index < len(state.waypoints):
            return
        removed = waypoint_label(index)
        state.waypoints.pop(index)
        if index < state.next_target_index:
            state.next_target_index -= 1
        clamp_progress()
        set_status(f"已移除路線點 {removed}。", "success")
        await recompute_route(prefer_current_start=state.tracking_enabled)

    async def undo_waypoint() -> None:
        if not state.waypoints:
            return
        removed = waypoint_label(len(state.waypoints) - 1)
        state.waypoints.pop()
        clamp_progress()
        set_status(f"已復原路線點 {removed}。", "success")
        await recompute_route(prefer_current_start=state.tracking_enabled)

    def clear_waypoints() -> None:
        nonlocal route_request_id
        route_request_id += 1
        state.waypoints.clear()
        state.next_target_index = 0
        apply_route_result(None)
        clear_route_layers()
        route_spinner.set_visibility(False)
        set_status("路線已清空，點一下地圖重新開始。", "info")
        refresh_metrics_and_controls()
        waypoint_list.refresh()
        persist_state()
        clear_dialog.close()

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
        set_status("正在取得目前位置…", "info", "my_location")

    def toggle_tracking() -> None:
        if state.tracking_enabled:
            state.tracking_enabled = False
            leaflet_map.run_map_method("stopLocate")
            set_status("GPS 導航已結束，路線仍保留在地圖上。", "info")
        else:
            state.tracking_enabled = True
            state.follow_user_position = True
            if state.next_target_index >= len(loop_targets()) and loop_targets():
                state.next_target_index = 0
            state.center_on_next_fix = True
            request_location(watch=True, set_view=False)
            set_status("GPS 導航已啟動，請允許瀏覽器使用定位。", "success", "navigation")
        refresh_metrics_and_controls()

    async def handle_location_update(event: Any) -> None:
        coordinate = extract_latlng(event.args)
        if coordinate is None:
            return
        now = time.monotonic()
        state.current_position = coordinate
        accuracy = None
        browser_speed = None
        if isinstance(event.args, dict):
            if event.args.get("accuracy") is not None:
                accuracy = max(0.0, float(event.args["accuracy"]))
                state.current_accuracy_m = accuracy
            if event.args.get("speed") is not None:
                browser_speed = max(0.0, float(event.args["speed"]))

        derived_speed = browser_speed
        if derived_speed is None and state.last_speed_position and state.last_speed_fix_at is not None:
            elapsed_s = now - state.last_speed_fix_at
            if elapsed_s >= 0.8:
                distance_m = haversine_meters(state.last_speed_position, coordinate)
                derived_speed = distance_m / elapsed_s
        if derived_speed is not None and derived_speed <= 25 and (accuracy is None or accuracy <= 80):
            state.current_speed_mps = derived_speed
            alpha = 1.0 if state.speed_samples == 0 else 0.3
            state.speed_mps_smooth = alpha * derived_speed + (1 - alpha) * state.speed_mps_smooth
            state.speed_samples += 1
        if accuracy is None or accuracy <= 80:
            state.last_speed_position = coordinate
            state.last_speed_fix_at = now

        update_position_layers()
        if state.center_on_next_fix:
            leaflet_map.run_map_method(
                "flyTo",
                coordinate,
                AUTO_CENTER_ZOOM,
                {"duration": 0.65, "easeLinearity": 0.25},
            )
            state.center_on_next_fix = False
        elif state.tracking_enabled and state.follow_user_position:
            leaflet_map.run_map_method("panTo", coordinate, {"animate": True, "duration": 0.45})

        if not state.tracking_enabled:
            set_status(
                f"已定位，精確度約 {accuracy:.0f} 公尺。" if accuracy is not None else "已定位到目前位置。",
                "success",
                "my_location",
            )
            refresh_metrics_and_controls()
            return
        if accuracy is not None and accuracy > 80:
            set_status("GPS 訊號較弱，正在等待更準確的位置。", "warn", "gps_off")
            refresh_metrics_and_controls()
            return

        targets = loop_targets()
        reached_any = False
        reached_threshold = max(WAYPOINT_REACHED_M, min(accuracy or 0, 45))
        while state.next_target_index < len(targets):
            target = targets[state.next_target_index]
            if haversine_meters(coordinate, target) > reached_threshold:
                break
            reached_index = state.next_target_index
            state.next_target_index += 1
            reached_any = True
            if len(state.waypoints) >= 2 and reached_index == len(state.waypoints):
                ui.notify("已完成環狀路線！", color="positive", icon="emoji_events")
            else:
                ui.notify(f"已抵達路線點 {waypoint_label(reached_index)}", color="positive", icon="flag")

        if reached_any:
            draw_route_layers()
            waypoint_list.refresh()
            persist_state()
            if state.next_target_index < len(targets):
                await recompute_route(prefer_current_start=True)
            else:
                set_status("環狀路線完成，做得好！", "success", "emoji_events")
                refresh_metrics_and_controls()
            return

        off_route_distance = closest_distance_m(coordinate, state.route_points)
        threshold = reroute_threshold_m() + min(accuracy or 0, 30)
        if (
            state.route_points
            and off_route_distance > threshold
            and now - state.last_reroute_at >= reroute_interval_s()
        ):
            state.last_reroute_at = now
            set_status(f"偏離路線約 {off_route_distance:.0f} 公尺，正在重算。", "warn", "wrong_location")
            await recompute_route(prefer_current_start=True)
        else:
            refresh_metrics_and_controls()

    def reroute_threshold_m() -> float:
        return {"walking": 45.0, "running": 40.0, "cycling": 60.0}[state.profile]

    def reroute_interval_s() -> float:
        return {"walking": 5.0, "running": 4.0, "cycling": 6.0}[state.profile]

    def handle_location_error(event: Any) -> None:
        message = "定位權限遭拒或目前無法使用。"
        if isinstance(event.args, dict) and event.args.get("message"):
            message = str(event.args["message"])
        state.tracking_enabled = False
        refresh_metrics_and_controls()
        set_status(f"目前還連不上 GPS（{message}）。確認定位權限與 HTTPS 後，再試一次就好。", "error", "location_off")

    def pause_follow_on_manual_map_action(_: Any) -> None:
        if state.center_on_next_fix or not state.tracking_enabled or not state.follow_user_position:
            return
        state.follow_user_position = False
        set_status("已暫停自動跟隨；按右上角定位按鈕即可恢復。", "info", "pan_tool")

    async def search_location() -> None:
        nonlocal selected_search_result
        query = str(search_input.value or "").strip()
        if len(query) < 2:
            set_status("請輸入至少兩個字來搜尋地點。", "warn", "search")
            return
        search_button.props(add="loading")
        set_status("正在搜尋地點…", "info", "search")
        try:
            results = await run.io_bound(search_locations, query)
        except (GeocodingError, ValueError):
            set_status("地點搜尋暫時無法使用，仍可直接拖曳並點選地圖。", "warn", "search_off")
            return
        finally:
            search_button.props(remove="loading")
        search_result_lookup.clear()
        search_result_lookup.update({str(index): result for index, result in enumerate(results)})
        if not results:
            search_results.set_visibility(False)
            add_search_button.set_visibility(False)
            set_status("找不到符合的地點，試試更完整的名稱。", "warn", "search_off")
            return
        search_results.set_value(None)
        search_results.options = {
            str(index): result.display_name for index, result in enumerate(results)
        }
        search_results.update()
        search_results.set_value("0")
        selected_search_result = results[0]
        search_results.set_visibility(True)
        add_search_button.set_visibility(True)
        leaflet_map.run_map_method("setView", (results[0].latitude, results[0].longitude), 15)
        set_status(f"找到 {len(results)} 個地點，選擇後可加為路線點。", "success", "location_on")

    def select_search_result(event: events.ValueChangeEventArguments) -> None:
        nonlocal selected_search_result
        selected_search_result = search_result_lookup.get(str(event.value))
        if selected_search_result is None:
            return
        leaflet_map.run_map_method(
            "setView",
            (selected_search_result.latitude, selected_search_result.longitude),
            15,
        )

    async def add_selected_search_result() -> None:
        if selected_search_result is None:
            return
        await add_waypoint((selected_search_result.latitude, selected_search_result.longitude))

    async def import_gpx_file(event: events.UploadEventArguments) -> None:
        if event.file.size() > MAX_IMPORT_BYTES:
            set_status("GPX 檔案超過 2 MB，請先簡化軌跡。", "error", "upload_file")
            gpx_upload.reset()
            return
        try:
            raw = await event.file.read()
            imported_points = deserialize_gpx(raw)
        except (UnicodeError, ValueError):
            set_status("這份 GPX 目前讀不起來。請確認檔案完整，再重新選一次。", "error", "upload_file")
            gpx_upload.reset()
            return
        anchors = reduce_coordinates(imported_points, limit=39)
        if len(anchors) >= 2 and haversine_meters(anchors[0], anchors[-1]) <= WAYPOINT_REACHED_M:
            anchors.pop()
        if len(anchors) < 2:
            set_status("GPX 至少需要兩個不同位置。", "warn", "upload_file")
            gpx_upload.reset()
            return
        state.waypoints = anchors
        state.next_target_index = 0
        set_status(f"已匯入 {len(imported_points):,} 個軌跡點，整理成 {len(anchors)} 個規劃點。", "success", "upload_file")
        gpx_upload.reset()
        await recompute_route(fit_after=True)

    def export_gpx() -> None:
        points = state.route_points or loop_targets()
        if not points:
            set_status("先規劃路線才能匯出 GPX。", "warn", "download")
            return
        timestamp = datetime.now().strftime("%Y%m%d-%H%M")
        payload = serialize_gpx(points, name=f"LoopTrack {PROFILE_LABELS[state.profile]}")
        ui.download(payload, filename=f"looptrack-{timestamp}.gpx", media_type="application/gpx+xml")
        set_status("GPX 已準備下載，可匯入手錶或其他運動 App。", "success", "download_done")

    async def share_route() -> None:
        if not state.waypoints:
            return
        try:
            token = encode_share_route(state.waypoints, state.profile)
        except ValueError as exc:
            set_status(str(exc), "warn", "share")
            return
        base_url = await ui.run_javascript("return `${location.origin}${location.pathname}`", timeout=3)
        share_url = f"{base_url}?route={token}"
        script = f"""
            return (async () => {{
              const data = {{title: 'LoopTrack 路線', text: '一起走這條環狀路線', url: {json.dumps(share_url)}}};
              if (navigator.share) {{
                try {{ await navigator.share(data); return 'shared'; }}
                catch (error) {{ if (error.name === 'AbortError') return 'cancelled'; }}
              }}
              if (navigator.clipboard) {{ await navigator.clipboard.writeText(data.url); return 'copied'; }}
              return 'unsupported';
            }})()
        """
        try:
            result = await ui.run_javascript(script, timeout=12)
        except TimeoutError:
            result = "unsupported"
        if result == "shared":
            set_status("分享面板已開啟。", "success", "share")
        elif result == "copied":
            set_status("路線連結已複製，可以貼給朋友。", "success", "link")
        elif result != "cancelled":
            set_status("此瀏覽器無法自動分享，請改用 GPX 匯出。", "warn", "share")

    def export_json() -> None:
        payload_box.value = serialize_waypoints(state.waypoints)
        set_status("JSON 已產生，可複製備份。", "success", "data_object")

    async def import_json() -> None:
        try:
            imported = deserialize_waypoints(payload_box.value or "")
        except ValueError:
            set_status("這段 JSON 格式還差一點。檢查括號與座標後，再試一次。", "error", "data_object")
            return
        if len(imported) > 40:
            set_status("JSON 路線最多支援 40 個規劃點。", "warn", "data_object")
            return
        state.waypoints = imported
        state.next_target_index = 0
        set_status(f"已匯入 {len(imported)} 個路線點。", "success", "data_object")
        await recompute_route(fit_after=True)

    @ui.refreshable
    def waypoint_list() -> None:
        if not state.waypoints:
            ui.label("尚未加入路線點\n搜尋地點或直接點一下地圖").classes("empty-state whitespace-pre-line")
            return
        with ui.column().classes("waypoint-list w-full gap-2"):
            for index, (lat, lon) in enumerate(state.waypoints):
                with ui.row().classes("waypoint-row items-center no-wrap gap-2"):
                    ui.label(waypoint_label(index)).classes("waypoint-badge")
                    with ui.column().classes("gap-0 min-w-0 grow"):
                        title = "起點／終點" if index == 0 else f"路線點 {waypoint_label(index)}"
                        ui.label(title).classes("text-xs font-bold")
                        ui.label(f"{lat:.5f}, {lon:.5f}").classes("waypoint-coord truncate")
                    up = ui.button(icon="arrow_upward", on_click=lambda _, i=index: move_waypoint(i, -1), color=None).props(f"round flat aria-label='將路線點 {waypoint_label(index)} 往前移'").classes("mini-btn")
                    up.set_enabled(index > 0)
                    down = ui.button(icon="arrow_downward", on_click=lambda _, i=index: move_waypoint(i, 1), color=None).props(f"round flat aria-label='將路線點 {waypoint_label(index)} 往後移'").classes("mini-btn")
                    down.set_enabled(index < len(state.waypoints) - 1)
                    ui.button(icon="close", on_click=lambda _, i=index: remove_waypoint(i), color=None).props(f"round flat aria-label='移除路線點 {waypoint_label(index)}'").classes("mini-btn danger-action")

    with ui.element("header").classes("site-header"):
        with ui.row().classes("brand-lockup no-wrap"):
            with ui.element("div").classes("brand-mark").props('aria-hidden="true"'):
                ui.icon("route", size="25px")
            with ui.column().classes("gap-0 min-w-0"):
                ui.label("LOOPTRACK").classes("brand-name")
                ui.label("環狀路線規劃器").classes("brand-descriptor")
        with ui.element("div").classes("header-chip").props('aria-label="GPS 位置只留在目前裝置"'):
            ui.element("span").classes("header-chip-dot").props('aria-hidden="true"')
            ui.label("位置資料留在裝置上").classes("chip-copy")

    with ui.column().classes("app-shell gap-0"):
        with ui.element("section").classes("hero").props('aria-labelledby="hero-title"'):
            with ui.column().classes("gap-0"):
                ui.label("為散步、跑步與單車而做").classes("eyebrow")
                ui.html('把出發的地方，<br><span class="title-accent">變成剛好的那一圈。</span>').classes("page-title").props('id="hero-title"')
                ui.label("不用猜回程，也不用在好幾個 App 之間切換。找一個起點、畫出想走的方向，LoopTrack 會替你接成可導航的環狀路線。 ").classes("page-subtitle")
            with ui.element("aside").classes("hero-note").props('aria-label="三步完成路線"'):
                ui.label("一圈，三個簡單步驟").classes("hero-note-title")
                with ui.element("div").classes("step-list"):
                    for number, copy in (
                        ("01", "選擇健走、跑步或單車"),
                        ("02", "搜尋地點，點地圖安排方向"),
                        ("03", "開始 GPS，或分享與匯出"),
                    ):
                        with ui.element("div").classes("step-row"):
                            ui.label(number).classes("step-number")
                            ui.label(copy).classes("step-copy")

        with ui.element("section").props('id="planner" aria-labelledby="planner-title"').classes("w-full"):
            with ui.element("div").classes("section-heading"):
                with ui.column().classes("gap-1"):
                    ui.label("開始規劃").classes("eyebrow")
                    ui.label("現在，畫一圈。 ").classes("section-title-large").props('id="planner-title"')
                ui.label("先搜尋熟悉的地點，或直接點一下地圖。加入兩個點後，就會自動接成一圈。 ").classes("section-helper")

            with ui.element("div").classes("workspace"):
                with ui.column().classes("surface map-card gap-0"):
                    with ui.column().classes("map-toolbar w-full gap-2"):
                        with ui.row().classes("w-full items-center no-wrap gap-2"):
                            search_input = ui.input(placeholder="搜尋地點、地標或地址").props("outlined clearable aria-label='搜尋地點、地標或地址'").classes("search-field grow")
                            search_input.on("keydown.enter", search_location, args=[])
                            search_button = ui.button(icon="search", on_click=search_location, color=None).props("round unelevated aria-label='搜尋地點'").classes("map-action")
                        with ui.row().classes("w-full items-center no-wrap gap-2"):
                            search_results = ui.select(
                                options={},
                                label="搜尋結果",
                                on_change=select_search_result,
                            ).props("outlined options-dense").classes("grow")
                            search_results.set_visibility(False)
                            add_search_button = ui.button("加為路線點", icon="add_location_alt", on_click=add_selected_search_result, color=None).props("unelevated no-caps").classes("secondary-action")
                            add_search_button.set_visibility(False)
                    with ui.element("div").classes("map-shell"):
                        leaflet_map = ui.leaflet(
                            center=state.waypoints[0] if state.waypoints else DEFAULT_CENTER,
                            zoom=15,
                            options={"zoomControl": False, "preferCanvas": True},
                        ).classes("route-map")
                        if leaflet_map.layers:
                            leaflet_map.remove_layer(leaflet_map.layers[0])
                        leaflet_map.tile_layer(
                            url_template="https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                            options={
                                "attribution": '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> · <a href="https://www.openstreetmap.org/fixthemap">修正地圖</a>',
                                "maxZoom": 19,
                            },
                        )
                        with ui.column().classes("map-actions"):
                            center_button = ui.button(icon="my_location", on_click=center_map_on_me, color=None).props("round unelevated aria-label='定位到目前位置'").classes("map-action")
                            fit_button = ui.button(icon="fit_screen", on_click=fit_route, color=None).props("round unelevated aria-label='顯示完整路線'").classes("map-action")
                            zoom_in_button = ui.button(icon="add", on_click=lambda: leaflet_map.run_map_method("zoomIn"), color=None).props("round unelevated aria-label='放大地圖'").classes("map-action")
                            zoom_out_button = ui.button(icon="remove", on_click=lambda: leaflet_map.run_map_method("zoomOut"), color=None).props("round unelevated aria-label='縮小地圖'").classes("map-action")
                        ui.label("點一下地圖加入路線點 · 拖曳可瀏覽").classes("map-hint")

                    leaflet_map.on("map-click", add_waypoint_from_click)
                    leaflet_map.on("map-dragstart", pause_follow_on_manual_map_action)
                    leaflet_map.on("map-zoomstart", pause_follow_on_manual_map_action)
                    leaflet_map.on("map-locationfound", handle_location_update)
                    leaflet_map.on("map-locationerror", handle_location_error)

                with ui.column().classes("side-stack w-full"):
                    with ui.column().classes("surface panel overview-panel w-full gap-3"):
                        with ui.row().classes("w-full items-center justify-between"):
                            with ui.column().classes("gap-0"):
                                ui.label("路線總覽").classes("section-title")
                                progress_label = ui.label("尚未開始").classes("section-kicker")
                            route_spinner = ui.spinner("dots", size="24px").classes("route-spinner")
                            route_spinner.set_visibility(False)
                        with ui.element("div").classes("metrics-grid"):
                            with ui.column().classes("metric gap-0"):
                                distance_value = ui.label("—").classes("metric-value")
                                ui.label("總距離").classes("metric-label")
                            with ui.column().classes("metric gap-0"):
                                duration_value = ui.label("—").classes("metric-value")
                                ui.label("預估時間").classes("metric-label")
                            with ui.column().classes("metric gap-0"):
                                detail_value = ui.label("—").classes("metric-value")
                                detail_caption = ui.label("預估配速").classes("metric-label")
                        status_bar = ui.row().classes(f"status-bar status-{initial_tone}").props('role="status" aria-live="polite"')
                        with status_bar:
                            status_icon = ui.icon("info", size="19px")
                            status_label = ui.label(initial_status).classes("grow")
                        profile_toggle = ui.toggle(PROFILE_LABELS, value=state.profile, on_change=set_profile).props("no-caps spread unelevated toggle-color=mint toggle-text-color=dark").classes("profile-toggle")
                        tracking_button = ui.button("開始 GPS 導航", icon="navigation", on_click=toggle_tracking, color=None).props("unelevated no-caps").classes("primary-action")
                        with ui.row().classes("tool-row w-full gap-2 no-wrap"):
                            undo_button = ui.button("復原", icon="undo", on_click=undo_waypoint, color=None).props("outline no-caps").classes("secondary-action")
                            clear_button = ui.button("清空", icon="delete_sweep", on_click=lambda: clear_dialog.open(), color=None).props("outline no-caps").classes("secondary-action danger-action")

                    with ui.column().classes("surface panel w-full gap-3"):
                        with ui.row().classes("w-full items-center justify-between"):
                            with ui.column().classes("gap-0"):
                                ui.label("路線點").classes("section-title")
                                ui.label("可調整順序或移除單點").classes("section-kicker")
                            waypoint_count_label = ui.label("0 個點").classes("section-kicker")
                        insert_position = ui.select(
                            options={"append": "加到最後"},
                            value="append",
                            label="下一個點加入位置",
                        ).props("outlined options-dense").classes("w-full")
                        waypoint_list()

                    with ui.column().classes("surface panel w-full gap-3"):
                        with ui.column().classes("gap-0"):
                            ui.label("帶走這條路線").classes("section-title")
                            ui.label("分享給朋友，或交給手錶與運動 App").classes("section-kicker")
                        with ui.row().classes("tool-row w-full gap-2 no-wrap"):
                            share_button = ui.button("分享連結", icon="ios_share", on_click=share_route, color=None).props("outline no-caps").classes("secondary-action")
                            gpx_export_button = ui.button("下載 GPX", icon="download", on_click=export_gpx, color=None).props("outline no-caps").classes("secondary-action")
                        gpx_upload = ui.upload(
                            label="匯入 GPX 路線",
                            auto_upload=True,
                            max_file_size=MAX_IMPORT_BYTES,
                            on_upload=import_gpx_file,
                            on_rejected=lambda: set_status("只接受 2 MB 以下的 GPX 檔案。", "warn", "upload_file"),
                        ).props("accept=.gpx flat bordered color=secondary text-color=dark").classes("w-full")

                        with ui.expansion("進階：JSON 備份").classes("utility-expansion w-full"):
                            payload_box = ui.textarea(
                                value="",
                                placeholder="匯出後可複製，或貼上 JSON 再匯入",
                            ).props("outlined autogrow").classes("w-full mt-2")
                            with ui.row().classes("w-full gap-2"):
                                ui.button("匯出 JSON", on_click=export_json, color=None).props("flat no-caps").classes("secondary-action")
                                ui.button("匯入 JSON", on_click=import_json, color=None).props("flat no-caps").classes("secondary-action")

                        with ui.element("div").classes("trust-note"):
                            ui.icon("verified_user", size="18px")
                            ui.label("GPS 位置只用於目前工作階段，不會存進 LoopTrack。 ")

        ui.label("LoopTrack 使用 OpenStreetMap 與公開路由服務。規劃座標只在計算路線時送出；GPS 即時位置不會被保存。 ").classes("footer-note")

    with ui.dialog() as clear_dialog, ui.card().classes("p-5 gap-3"):
        ui.label("清空整條路線？").classes("text-lg font-bold")
        ui.label("所有規劃點都會移除。若還沒準備好，可以先取消。 ").classes("text-sm text-grey-7")
        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("取消", on_click=clear_dialog.close, color=None).props("flat no-caps").classes("secondary-action")
            ui.button("確認清空", on_click=clear_waypoints, color="negative").props("unelevated no-caps")

    refresh_metrics_and_controls()
    draw_route_layers()
    set_status(initial_status, initial_tone)

    async def initialize_route() -> None:
        if state.waypoints:
            await recompute_route(fit_after=True)

    ui.timer(0.15, initialize_route, once=True)


ui.run(
    title="LoopTrack · 環狀路線規劃",
    port=APP_PORT,
    reload=False,
    show=False,
    storage_secret=os.environ.get("LOOPTRACK_STORAGE_SECRET", "looptrack-local-storage-secret"),
)
