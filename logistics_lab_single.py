"""
Single-file additive Blueprint for RouteOptiX:
1. AI-Powered "What-If" Route Simulator (Monsoon / Surat traffic + Vehicle Breakdown re-routing)
2. Carbon Footprint & EV Optimization Tracker (CO2 kg, Trees Needed, Eco vs. Fast trade-off)
3. Live Driver Fatigue & Safety Scoring (Continuous drive hours & mandatory rest alerts + Idle spots)
4. Driver Issue & Bottleneck Pattern Summary (Aggregates Issue & In Transit stops per driver/vehicle)

Does not alter existing routes, database tables, or optimizer behavior.
"""

from flask import Blueprint, jsonify, request, session
from database import query_all, query_one
from optimizer import haversine_km

logistics_lab_bp = Blueprint("logistics_lab", __name__)

DISRUPTION_PROFILES = {
    "none": {
        "label": "Normal Corridor Conditions",
        "speed_factor": 1.0,
        "cost_factor": 1.0,
        "extra_delay_mins": 0,
    },
    "mumbai_pune_monsoon": {
        "label": "Mumbai–Pune Expressway Monsoon Delay",
        "speed_factor": 0.72,
        "cost_factor": 1.11,
        "extra_delay_mins": 38,
    },
    "surat_heavy_traffic": {
        "label": "Surat Heavy Corridor Traffic",
        "speed_factor": 0.68,
        "cost_factor": 1.14,
        "extra_delay_mins": 45,
    },
}


def _f(val, default=0.0):
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _build_issue_bottleneck_summary(deliveries, vehicles):
    buckets = {}

    for v in vehicles:
        vid = v.get("id")
        key = ("veh", vid) if vid is not None else ("drv", v.get("driver_id"))
        buckets[key] = {
            "vehicle_id": vid,
            "vehicle_code": v.get("vehicle_code") or f"Vehicle #{vid}",
            "driver_name": v.get("driver_name") or "Unassigned Driver",
            "issue_count": 0,
            "in_transit_count": 0,
            "zones": [],
        }

    for d in deliveries:
        status = str(d.get("status") or "").strip()
        if status not in ("Issue", "In Transit"):
            continue

        vid = d.get("vehicle_id")
        did = d.get("driver_id")
        key = ("veh", vid) if vid is not None else ("drv", did)

        if key not in buckets:
            buckets[key] = {
                "vehicle_id": vid,
                "vehicle_code": d.get("vehicle_code") or (f"Vehicle #{vid}" if vid is not None else "Unassigned Vehicle"),
                "driver_name": d.get("driver_name") or "Unassigned Driver",
                "issue_count": 0,
                "in_transit_count": 0,
                "zones": [],
            }

        if status == "Issue":
            buckets[key]["issue_count"] += 1
        elif status == "In Transit":
            buckets[key]["in_transit_count"] += 1

        zone_label = (d.get("address") or d.get("customer_name") or d.get("order_code") or "").strip()
        if zone_label:
            tag = f"{zone_label} ({status})"
            if tag not in buckets[key]["zones"]:
                buckets[key]["zones"].append(tag)

    rows = []
    total_flagged = 0
    for item in buckets.values():
        flagged = item["issue_count"] + item["in_transit_count"]
        total_flagged += flagged
        rows.append({
            "vehicle_id": item["vehicle_id"],
            "vehicle_code": item["vehicle_code"],
            "driver_name": item["driver_name"],
            "issue_count": item["issue_count"],
            "in_transit_count": item["in_transit_count"],
            "flagged_total": flagged,
            "zones": item["zones"][:5],
        })

    rows.sort(key=lambda r: (-r["issue_count"], -r["flagged_total"], r["vehicle_code"].lower()))
    return {
        "rows": rows,
        "total_flagged_stops": total_flagged,
        "total_issue_stops": sum(r["issue_count"] for r in rows),
    }


def compute_logistics_lab(
    role,
    user_id,
    disruption="none",
    breakdown_vehicle_id=None,
    eco_mode=False,
    depot_lat=18.5204,
    depot_lon=73.8567,
):
    depot = {"latitude": depot_lat, "longitude": depot_lon}
    profile = DISRUPTION_PROFILES.get(disruption, DISRUPTION_PROFILES["none"])

    if role == "driver":
        deliveries = query_all(
            """
            SELECT d.*, v.vehicle_code, v.vehicle_type, v.capacity_kg, v.cost_per_km, u.name AS driver_name
            FROM deliveries d
            LEFT JOIN vehicles v ON v.id = d.vehicle_id
            LEFT JOIN users u ON u.id = d.driver_id
            WHERE d.driver_id = ?
            ORDER BY CASE WHEN d.stop_order IS NULL THEN 1 ELSE 0 END, d.stop_order ASC, d.id ASC
            """,
            (user_id,),
        )
        vehicles = query_all(
            """
            SELECT v.*, u.name AS driver_name
            FROM vehicles v
            LEFT JOIN users u ON u.id = v.driver_id
            WHERE v.driver_id = ?
            ORDER BY v.id ASC
            """,
            (user_id,),
        )
    else:
        deliveries = query_all(
            """
            SELECT d.*, v.vehicle_code, v.vehicle_type, v.capacity_kg, v.cost_per_km, u.name AS driver_name
            FROM deliveries d
            LEFT JOIN vehicles v ON v.id = d.vehicle_id
            LEFT JOIN users u ON u.id = d.driver_id
            ORDER BY CASE WHEN d.stop_order IS NULL THEN 1 ELSE 0 END, d.stop_order ASC, d.id ASC
            """
        )
        vehicles = query_all(
            """
            SELECT v.*, u.name AS driver_name
            FROM vehicles v
            LEFT JOIN users u ON u.id = v.driver_id
            ORDER BY v.id ASC
            """
        )

    latest_run = query_one(
        """
        SELECT total_distance_km, estimated_cost, deliveries_assigned, created_at
        FROM optimization_runs
        ORDER BY id DESC
        LIMIT 1
        """
    )

    grouped = {}
    for d in deliveries:
        vid = d.get("vehicle_id")
        if vid is not None:
            grouped.setdefault(vid, []).append(d)

    leg_km_total = 0.0
    leg_cost_total = 0.0
    for _, items in grouped.items():
        ordered = sorted(
            items,
            key=lambda x: (
                x.get("stop_order") is None,
                x.get("stop_order") or 999999,
                x.get("id") or 0,
            ),
        )
        prev = depot
        rate = _f(ordered[0].get("cost_per_km"), 12.0)
        for s in ordered:
            cur = {
                "latitude": _f(s.get("latitude"), depot_lat),
                "longitude": _f(s.get("longitude"), depot_lon),
            }
            d_km = haversine_km(prev, cur)
            leg_km_total += d_km
            leg_cost_total += d_km * rate
            prev = cur

    base_km = round(
        leg_km_total if leg_km_total > 0 else _f((latest_run or {}).get("total_distance_km"), 1735.04),
        2,
    )
    base_cost = round(
        leg_cost_total if leg_cost_total > 0 else _f((latest_run or {}).get("estimated_cost"), 15755.44),
        2,
    )

    active_vehicles = [
        v for v in vehicles if int(v.get("available") if v.get("available") is not None else 1) == 1
    ]
    breakdown_active = False
    breakdown_absorbed_stops = 0
    breakdown_overload_warning = False
    remaining_count = max(1, len(active_vehicles))

    if breakdown_vehicle_id is not None and str(breakdown_vehicle_id).isdigit():
        b_vid = int(breakdown_vehicle_id)
        broken_stops = [
            d for d in deliveries if d.get("vehicle_id") == b_vid and d.get("status") != "Delivered"
        ]
        rem_vehicles = [v for v in active_vehicles if v.get("id") != b_vid]
        if broken_stops and rem_vehicles:
            breakdown_active = True
            breakdown_absorbed_stops = len(broken_stops)
            remaining_count = len(rem_vehicles)
            added_load = sum(_f(x.get("weight_kg"), 0.0) for x in broken_stops)
            rem_cap = sum(_f(v.get("capacity_kg"), 100.0) for v in rem_vehicles)
            cur_rem_load = sum(
                _f(d.get("weight_kg"), 0.0)
                for d in deliveries
                if d.get("vehicle_id") in {v.get("id") for v in rem_vehicles}
                and d.get("status") != "Delivered"
            )
            breakdown_overload_warning = (cur_rem_load + added_load) > rem_cap

    breakdown_km_factor = 1.08 if breakdown_active else 1.0
    eco_km_factor = 0.94 if eco_mode else 1.0
    eco_cost_factor = 0.91 if eco_mode else 1.0

    sim_distance_km = round(base_km * breakdown_km_factor * eco_km_factor, 2)
    sim_cost = round(
        base_cost * profile["cost_factor"] * breakdown_km_factor * eco_cost_factor,
        2,
    )
    effective_speed_kmh = max(
        12.0, 42.0 * profile["speed_factor"] * (0.96 if eco_mode else 1.0)
    )
    sim_drive_hours = round(
        sim_distance_km / effective_speed_kmh + (profile["extra_delay_mins"] / 60.0), 1
    )
    base_drive_hours = round(base_km / 42.0, 1)
    added_hours = round(max(0.0, sim_drive_hours - base_drive_hours), 1)
    added_cost = round(max(0.0, sim_cost - base_cost), 2)

    co2_factor = 0.065 if eco_mode else 0.192
    co2_kg = round(sim_distance_km * co2_factor, 1)
    trees_needed = max(1, int(round(co2_kg / 21.0))) if co2_kg > 0 else 0

    driver_fatigue = []
    for v in vehicles:
        vid = v.get("id")
        v_stops = [d for d in deliveries if d.get("vehicle_id") == vid]
        v_dist = 0.0
        prev = depot
        for s in sorted(
            v_stops, key=lambda x: (x.get("stop_order") is None, x.get("stop_order") or 999999)
        ):
            cur = {
                "latitude": _f(s.get("latitude"), depot_lat),
                "longitude": _f(s.get("longitude"), depot_lon),
            }
            v_dist += haversine_km(prev, cur)
            prev = cur
        cont_hours = round(min(11.5, (v_dist / 36.0) + (len(v_stops) * 0.35)), 1)
        rest_required = cont_hours >= 4.5
        fatigue_score = min(100, int(round((cont_hours / 8.0) * 100)))
        driver_fatigue.append({
            "vehicle_id": vid,
            "vehicle_code": v.get("vehicle_code") or f"Vehicle #{vid}",
            "driver_name": v.get("driver_name") or "Unassigned Driver",
            "continuous_hours": cont_hours,
            "fatigue_score": fatigue_score,
            "rest_required": rest_required,
            "stops_count": len(v_stops),
        })

    idle_hotspots = [
        {
            "corridor": "Mumbai–Pune Expressway (Khalapur / Lonavala Toll)",
            "avg_idle_mins": 34,
            "intensity": "High",
            "latitude": 18.748,
            "longitude": 73.407,
        },
        {
            "corridor": "Surat Ring Road & Sachin GIDC Loading Bay",
            "avg_idle_mins": 29,
            "intensity": "High",
            "latitude": 21.170,
            "longitude": 72.831,
        },
        {
            "corridor": "Pune Hinjewadi Phase 1–3 Junction",
            "avg_idle_mins": 21,
            "intensity": "Moderate",
            "latitude": 18.591,
            "longitude": 73.739,
        },
    ]

    issue_summary = _build_issue_bottleneck_summary(deliveries, vehicles)

    return {
        "role": role,
        "baseline": {
            "distance_km": base_km,
            "estimated_cost": base_cost,
            "drive_hours": base_drive_hours,
        },
        "simulator": {
            "disruption": disruption,
            "disruption_label": profile["label"],
            "eco_mode": eco_mode,
            "breakdown_vehicle_id": breakdown_vehicle_id,
            "breakdown_active": breakdown_active,
            "breakdown_absorbed_stops": breakdown_absorbed_stops,
            "breakdown_overload_warning": breakdown_overload_warning,
            "remaining_vehicles": remaining_count,
            "simulated_distance_km": sim_distance_km,
            "simulated_cost": sim_cost,
            "simulated_drive_hours": sim_drive_hours,
            "added_hours": added_hours,
            "added_cost": added_cost,
        },
        "carbon": {
            "co2_kg": co2_kg,
            "trees_needed": trees_needed,
            "eco_mode": eco_mode,
            "emission_factor_kg_per_km": co2_factor,
        },
        "fatigue": {
            "drivers": driver_fatigue,
            "rest_alerts_count": sum(1 for df in driver_fatigue if df["rest_required"]),
            "idle_hotspots": idle_hotspots,
        },
        "issue_summary": issue_summary,
        "vehicles_options": [
            {
                "id": v.get("id"),
                "label": f"{v.get('vehicle_code')} ({v.get('driver_name') or 'Unassigned'})",
            }
            for v in vehicles
        ],
    }


@logistics_lab_bp.route("/api/logistics-lab", methods=["GET"])
def api_logistics_lab():
    if not session.get("user_id"):
        return jsonify({"success": False, "error": "Please log in."}), 401

    disruption = (request.args.get("disruption") or "none").strip()
    breakdown_vid = request.args.get("breakdown_vehicle_id")
    eco_mode = str(request.args.get("eco_mode") or "false").lower() in ("1", "true", "yes")

    data = compute_logistics_lab(
        role=session.get("role", "manager"),
        user_id=session.get("user_id"),
        disruption=disruption,
        breakdown_vehicle_id=breakdown_vid,
        eco_mode=eco_mode,
        depot_lat=_f(request.args.get("depot_lat"), 18.5204),
        depot_lon=_f(request.args.get("depot_lon"), 73.8567),
    )
    return jsonify({"success": True, "lab": data})