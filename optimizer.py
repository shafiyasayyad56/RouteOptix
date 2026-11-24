"""
RouteOptiX - Driver-Wise Delivery Route Optimizer

Public interface:
    optimize_routes(depot, deliveries, vehicles)

Features:
- Independent route for each eligible driver/vehicle.
- Vehicle-capacity validation.
- Priority-aware delivery allocation.
- Nearest-neighbour stop ordering.
- 2-opt route improvement.
- OSRM road-distance estimates with straight-line fallback.
- Clear stop sequence and route instructions.
"""

from math import radians, sin, cos, sqrt, atan2
from urllib.request import urlopen
from urllib.parse import quote
import json


OSRM_TABLE_URL = "https://router.project-osrm.org/table/v1/driving/"
REQUEST_TIMEOUT_SECONDS = 7
MAX_OSRM_POINTS = 90


# --------------------------------------------------
# BASIC VALIDATION
# --------------------------------------------------

def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _identifier(value):
    if value is None or value == "":
        return None
    return str(value)


def _is_available(value):
    if value is None:
        return True

    if isinstance(value, str):
        return value.strip().lower() not in {
            "0", "false", "no", "unavailable", "inactive"
        }

    return bool(value)


def _valid_point(point):
    try:
        latitude = float(point["latitude"])
        longitude = float(point["longitude"])

        return (
            -90 <= latitude <= 90
            and -180 <= longitude <= 180
        )
    except (KeyError, TypeError, ValueError):
        return False


def _priority(value):
    priorities = {
        "urgent": 0,
        "high": 1,
        "normal": 2,
        "medium": 2,
        "low": 3
    }

    return priorities.get(
        str(value or "Normal").strip().lower(),
        2
    )


def _vehicle_label(vehicle):
    return str(
        vehicle.get("vehicle_code")
        or vehicle.get("name")
        or f"Vehicle {vehicle.get('id', '')}"
    ).strip()


def _driver_label(vehicle):
    return str(
        vehicle.get("driver_name")
        or vehicle.get("driver_full_name")
        or vehicle.get("driver_email")
        or (
            f"Driver #{vehicle.get('driver_id')}"
            if vehicle.get("driver_id")
            else "Unassigned driver"
        )
    ).strip()


def _order_label(order, fallback="Delivery"):
    return str(
        order.get("order_code")
        or order.get("customer_name")
        or order.get("address")
        or fallback
    )


# --------------------------------------------------
# DISTANCE CALCULATION
# --------------------------------------------------

def haversine_km(point_a, point_b):
    """Calculate straight-line distance in kilometres."""

    lat1 = radians(float(point_a["latitude"]))
    lon1 = radians(float(point_a["longitude"]))

    lat2 = radians(float(point_b["latitude"]))
    lon2 = radians(float(point_b["longitude"]))

    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1

    value = (
        sin(delta_lat / 2) ** 2
        + cos(lat1)
        * cos(lat2)
        * sin(delta_lon / 2) ** 2
    )

    return 6371.0088 * 2 * atan2(
        sqrt(max(0.0, value)),
        sqrt(max(0.0, 1.0 - value))
    )


def _road_distance_matrix(points):
    """Retrieve a driving-distance matrix from OSRM."""

    if (
        not points
        or len(points) > MAX_OSRM_POINTS
        or not all(_valid_point(point) for point in points)
    ):
        return None

    coordinates = ";".join(
        f'{float(point["longitude"]):.6f},'
        f'{float(point["latitude"]):.6f}'
        for point in points
    )

    url = (
        OSRM_TABLE_URL
        + quote(coordinates, safe=";,.-")
        + "?annotations=distance"
    )

    try:
        with urlopen(
            url,
            timeout=REQUEST_TIMEOUT_SECONDS
        ) as response:
            payload = json.loads(
                response.read().decode("utf-8")
            )

        distances = payload.get("distances")

        if (
            payload.get("code") != "Ok"
            or not distances
            or len(distances) != len(points)
        ):
            return None

        matrix = []

        for row in distances:
            if len(row) != len(points):
                return None

            matrix.append([
                float(distance) / 1000.0
                if distance is not None
                else None
                for distance in row
            ])

        # Approximate unreachable pairs using straight-line distance.
        for i in range(len(points)):
            for j in range(len(points)):
                if matrix[i][j] is None:
                    matrix[i][j] = (
                        haversine_km(points[i], points[j]) * 1.25
                    )

        return matrix

    except Exception:
        return None


def _build_distance_matrix(points):
    road_matrix = _road_distance_matrix(points)

    if road_matrix is not None:
        return road_matrix, "OSRM road-distance estimate"

    matrix = [
        [
            haversine_km(point_a, point_b)
            for point_b in points
        ]
        for point_a in points
    ]

    return (
        matrix,
        "Straight-line distance estimate (OSRM unavailable)"
    )


# --------------------------------------------------
# ROUTE OPTIMIZATION ALGORITHMS
# --------------------------------------------------

def _route_distance(route, matrix, depot_index=0):
    """
    Calculate the complete round-trip distance:

    Depot -> Stops -> Depot
    """

    if not route:
        return 0.0

    total = matrix[depot_index][route[0]]

    for first, second in zip(route, route[1:]):
        total += matrix[first][second]

    total += matrix[route[-1]][depot_index]

    return total


def _nearest_neighbour(route_indices, matrix, depot_index=0):
    """Order stops by repeatedly selecting the nearest remaining stop."""

    remaining = list(route_indices)
    ordered = []
    current = depot_index

    while remaining:
        next_stop = min(
            remaining,
            key=lambda index: matrix[current][index]
        )

        ordered.append(next_stop)
        remaining.remove(next_stop)
        current = next_stop

    return ordered


def _two_opt(route, matrix, depot_index=0):
    """Improve the stop sequence by reversing route segments."""

    best = list(route)

    if len(best) < 3:
        return best

    best_distance = _route_distance(best, matrix, depot_index)

    improved = True

    while improved:
        improved = False

        for i in range(len(best) - 1):
            for j in range(i + 1, len(best)):
                candidate = (
                    best[:i]
                    + list(reversed(best[i:j + 1]))
                    + best[j + 1:]
                )

                candidate_distance = _route_distance(
                    candidate,
                    matrix,
                    depot_index
                )

                if candidate_distance < best_distance - 1e-8:
                    best = candidate
                    best_distance = candidate_distance
                    improved = True
                    break

            if improved:
                break

    return best


def _best_insertion(route, delivery_index, matrix, depot_index=0):
    """
    Find the position that adds the least distance to a round-trip route.
    """

    best_position = 0
    best_delta = float("inf")

    for position in range(len(route) + 1):
        previous = (
            depot_index
            if position == 0
            else route[position - 1]
        )

        following = (
            depot_index
            if position == len(route)
            else route[position]
        )

        delta = (
            matrix[previous][delivery_index]
            + matrix[delivery_index][following]
            - matrix[previous][following]
        )

        if delta < best_delta:
            best_position = position
            best_delta = delta

    return best_position, max(0.0, best_delta)


# --------------------------------------------------
# MAIN OPTIMIZATION FUNCTION
# --------------------------------------------------

def optimize_routes(depot, deliveries, vehicles):
    """
    Create separate optimized delivery routes for eligible vehicles.

    Expected delivery fields:
        id, latitude, longitude, weight_kg, priority

    Expected vehicle fields:
        id, driver_id, capacity_kg, cost_per_km, available

    Returns:
        routes
        unassigned
        total_distance_km
        estimated_cost
        distance_source
    """

    depot = dict(depot or {})

    if not _valid_point(depot):
        raise ValueError(
            "Depot must contain valid numeric latitude and longitude."
        )

    depot.setdefault("name", "Depot / Warehouse")

    # --------------------------------------------------
    # VALIDATE DELIVERIES
    # --------------------------------------------------

    valid_deliveries = []
    unassigned = []
    seen_delivery_ids = set()

    for original in deliveries or []:
        order = dict(original)

        order_id = _identifier(order.get("id"))

        weight = _number(
            order.get("weight_kg", 1),
            -1
        )

        order["weight_kg"] = weight
        order["priority"] = str(
            order.get("priority") or "Normal"
        ).title()

        if (
            not _valid_point(order)
            or weight <= 0
        ):
            unassigned.append(order)
            continue

        # Avoid processing the same database delivery twice.
        if order_id is not None:
            if order_id in seen_delivery_ids:
                continue

            seen_delivery_ids.add(order_id)

        valid_deliveries.append(order)

    # --------------------------------------------------
    # VALIDATE VEHICLES
    # --------------------------------------------------

    eligible_vehicles = []
    seen_vehicle_ids = set()

    for original in vehicles or []:
        vehicle = dict(original)

        vehicle_id = _identifier(vehicle.get("id"))
        driver_id = _identifier(vehicle.get("driver_id"))

        capacity = _number(
            vehicle.get("capacity_kg"),
            0
        )

        cost_per_km = _number(
            vehicle.get("cost_per_km"),
            0
        )

        if vehicle_id is None or vehicle_id in seen_vehicle_ids:
            continue

        if (
            driver_id is None
            or not _is_available(vehicle.get("available", 1))
            or capacity <= 0
            or cost_per_km < 0
        ):
            continue

        vehicle["capacity_kg"] = capacity
        vehicle["cost_per_km"] = cost_per_km
        vehicle["available"] = True

        eligible_vehicles.append(vehicle)
        seen_vehicle_ids.add(vehicle_id)

    # No valid deliveries or no eligible vehicles.
    if not valid_deliveries or not eligible_vehicles:
        unassigned.extend(valid_deliveries)

        return {
            "routes": [],
            "unassigned": unassigned,
            "total_distance_km": 0.0,
            "estimated_cost": 0.0,
            "distance_source": "not calculated"
        }

    # --------------------------------------------------
    # PREPARE DISTANCE MATRIX
    # --------------------------------------------------

    points = [depot] + valid_deliveries

    matrix, distance_source = _build_distance_matrix(points)

    # Matrix index 0 represents the depot.
    # Delivery i is stored at matrix index i + 1.

    routes_by_vehicle = {
        _identifier(vehicle["id"]): []
        for vehicle in eligible_vehicles
    }

    loads_by_vehicle = {
        _identifier(vehicle["id"]): 0.0
        for vehicle in eligible_vehicles
    }

    vehicle_by_id = {
        _identifier(vehicle["id"]): vehicle
        for vehicle in eligible_vehicles
    }

    vehicles_by_driver = {}

    for vehicle in eligible_vehicles:
        driver_id = _identifier(vehicle.get("driver_id"))

        vehicles_by_driver.setdefault(
            driver_id,
            []
        ).append(vehicle)

    # --------------------------------------------------
    # ALLOCATION ORDER
    # --------------------------------------------------

    allocation_order = sorted(
        range(len(valid_deliveries)),
        key=lambda index: (
            _priority(valid_deliveries[index].get("priority")),
            -valid_deliveries[index]["weight_kg"]
        )
    )

    assigned_positions = set()

    # --------------------------------------------------
    # KEEP VALID EXISTING ASSIGNMENTS
    # --------------------------------------------------

    for delivery_position in allocation_order:
        order = valid_deliveries[delivery_position]

        assigned_vehicle_id = _identifier(
            order.get("vehicle_id")
        )

        assigned_driver_id = _identifier(
            order.get("driver_id")
        )

        if (
            assigned_vehicle_id is None
            and assigned_driver_id is None
        ):
            continue

        target_vehicle = None

        if assigned_vehicle_id is not None:
            target_vehicle = vehicle_by_id.get(
                assigned_vehicle_id
            )

            # Do not assign a delivery to a vehicle belonging
            # to a different driver.
            if (
                target_vehicle is not None
                and assigned_driver_id is not None
                and _identifier(target_vehicle.get("driver_id"))
                != assigned_driver_id
            ):
                target_vehicle = None

        elif assigned_driver_id is not None:
            candidates = vehicles_by_driver.get(
                assigned_driver_id,
                []
            )

            candidates = [
                vehicle
                for vehicle in candidates
                if (
                    loads_by_vehicle[_identifier(vehicle["id"])]
                    + order["weight_kg"]
                    <= vehicle["capacity_kg"] + 1e-9
                )
            ]

            if candidates:
                target_vehicle = min(
                    candidates,
                    key=lambda vehicle: (
                        len(
                            routes_by_vehicle[
                                _identifier(vehicle["id"])
                            ]
                        ),
                        _vehicle_label(vehicle).lower()
                    )
                )

        if target_vehicle is None:
            unassigned.append(order)
            assigned_positions.add(delivery_position)
            continue

        vehicle_id = _identifier(target_vehicle["id"])
        weight = order["weight_kg"]

        if (
            loads_by_vehicle[vehicle_id] + weight
            > target_vehicle["capacity_kg"] + 1e-9
        ):
            unassigned.append(order)
        else:
            routes_by_vehicle[vehicle_id].append(
                delivery_position + 1
            )

            loads_by_vehicle[vehicle_id] += weight

        assigned_positions.add(delivery_position)

    # --------------------------------------------------
    # AUTOMATICALLY DISTRIBUTE UNASSIGNED ORDERS
    # --------------------------------------------------

    for delivery_position in allocation_order:
        if delivery_position in assigned_positions:
            continue

        order = valid_deliveries[delivery_position]
        matrix_index = delivery_position + 1
        weight = order["weight_kg"]

        choices = []

        for vehicle in eligible_vehicles:
            vehicle_id = _identifier(vehicle["id"])

            current_load = loads_by_vehicle[vehicle_id]

            if (
                current_load + weight
                > vehicle["capacity_kg"] + 1e-9
            ):
                continue

            current_route = routes_by_vehicle[vehicle_id]

            _, added_distance = _best_insertion(
                current_route,
                matrix_index,
                matrix
            )

            added_cost = (
                added_distance * vehicle["cost_per_km"]
            )

            choices.append((
                len(current_route),
                added_cost,
                added_distance,
                _vehicle_label(vehicle).lower(),
                vehicle_id
            ))

        if not choices:
            unassigned.append(order)
            continue

        # Prefer fewer stops first, then lower incremental cost.
        chosen_vehicle_id = min(choices)[-1]

        routes_by_vehicle[chosen_vehicle_id].append(
            matrix_index
        )

        loads_by_vehicle[chosen_vehicle_id] += weight

    # --------------------------------------------------
    # OPTIMIZE EACH DRIVER'S ROUTE INDEPENDENTLY
    # --------------------------------------------------

    routes = []

    for vehicle in eligible_vehicles:
        vehicle_id = _identifier(vehicle["id"])

        assigned_indices = routes_by_vehicle[vehicle_id]

        if not assigned_indices:
            continue

        # Find a good initial order and improve it.
        ordered_indices = _nearest_neighbour(
            assigned_indices,
            matrix
        )

        ordered_indices = _two_opt(
            ordered_indices,
            matrix
        )

        ordered_stops = []

        for stop_number, matrix_index in enumerate(
            ordered_indices,
            start=1
        ):
            order = dict(
                valid_deliveries[matrix_index - 1]
            )

            order["stop_order"] = stop_number
            order["route_stop_number"] = stop_number
            order["route_step"] = f"Stop {stop_number}"

            order["previous_stop"] = (
                "Depot / Warehouse"
                if stop_number == 1
                else _order_label(
                    ordered_stops[-1],
                    f"Stop {stop_number - 1}"
                )
            )

            if stop_number < len(ordered_indices):
                next_order = valid_deliveries[
                    ordered_indices[stop_number] - 1
                ]

                order["next_stop"] = _order_label(
                    next_order,
                    f"Stop {stop_number + 1}"
                )
            else:
                order["next_stop"] = (
                    "Return to Depot / Warehouse"
                )

            ordered_stops.append(order)

        distance = _route_distance(
            ordered_indices,
            matrix
        )

        cost = distance * vehicle["cost_per_km"]
        capacity = vehicle["capacity_kg"]
        load = loads_by_vehicle[vehicle_id]

        driver_name = _driver_label(vehicle)
        vehicle_code = _vehicle_label(vehicle)

        route_sequence = [
            "Depot / Warehouse"
        ]

        for stop_number, stop in enumerate(
            ordered_stops,
            start=1
        ):
            route_sequence.append(
                f"Stop {stop_number}: "
                f"{_order_label(stop, f'Delivery {stop_number}')}"
            )

        route_sequence.append(
            "Return to Depot / Warehouse"
        )

        route_instructions = [
            {
                "step": 0,
                "type": "start",
                "label": "Start at Depot / Warehouse",
                "location": depot
            }
        ]

        for stop_number, stop in enumerate(
            ordered_stops,
            start=1
        ):
            route_instructions.append({
                "step": stop_number,
                "type": "delivery",
                "label": (
                    f"Stop {stop_number}: "
                    f"{stop.get('customer_name') or stop.get('order_code') or f'Delivery {stop_number}'}"
                ),
                "address": stop.get("address", ""),
                "latitude": stop.get("latitude"),
                "longitude": stop.get("longitude"),
                "delivery_id": stop.get("id")
            })

        route_instructions.append({
            "step": len(ordered_stops) + 1,
            "type": "return",
            "label": "Return to Depot / Warehouse",
            "location": depot
        })

        routes.append({
            "vehicle": vehicle,
            "vehicle_id": vehicle.get("id"),
            "vehicle_code": vehicle_code,
            "driver_id": vehicle.get("driver_id"),
            "driver_name": driver_name,
            "route_name": f"{driver_name} - {vehicle_code}",
            "stops": ordered_stops,
            "stop_count": len(ordered_stops),
            "load_kg": round(load, 2),
            "capacity_kg": round(capacity, 2),
            "capacity_utilization_percent": (
                round((load / capacity) * 100, 1)
                if capacity
                else 0.0
            ),
            "distance_km": round(distance, 2),
            "estimated_cost": round(cost, 2),
            "distance_source": distance_source,
            "route_sequence": route_sequence,
            "route_instructions": route_instructions,
            "return_to_depot": True
        })

    # Keep the manager's route cards in a predictable order.
    routes.sort(
        key=lambda route: (
            route["driver_name"].lower(),
            route["vehicle_code"].lower()
        )
    )

    return {
        "routes": routes,
        "unassigned": unassigned,
        "total_distance_km": round(
            sum(route["distance_km"] for route in routes),
            2
        ),
        "estimated_cost": round(
            sum(route["estimated_cost"] for route in routes),
            2
        ),
        "distance_source": distance_source
    }