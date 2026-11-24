import os
import json
import secrets
from functools import wraps

import click

from flask import (
    Flask,
    jsonify,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from database import init_db, query_all, query_one, execute
from optimizer import optimize_routes


# ==================================================
# FLASK CONFIGURATION
# ==================================================

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    secrets.token_hex(32)
)

init_db()
from logistics_lab_single import logistics_lab_bp
app.register_blueprint(logistics_lab_bp)
# Keep the latest optimization result available to the dashboard, including
# after the manager refreshes the page or navigates to another section.
execute(
    """
    CREATE TABLE IF NOT EXISTS optimization_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        total_distance_km REAL NOT NULL DEFAULT 0,
        estimated_cost REAL NOT NULL DEFAULT 0,
        deliveries_assigned INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )
    """
)


# ==================================================
# GLOBAL TEMPLATE VARIABLES
# ==================================================

@app.context_processor
def inject_template_context():
    """
    Make user information available in every Jinja template.
    """

    name = session.get("name") or "User"

    return {
        "user_name": name,
        "user_email": session.get("email", ""),
        "user_role": session.get("role", ""),
        "current_user_id": session.get("user_id"),
        "is_logged_in": bool(session.get("user_id"))
    }


# ==================================================
# AUTHENTICATION HELPERS
# ==================================================

def login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))

        return view(*args, **kwargs)

    return wrapped_view


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if not session.get("user_id"):
                return redirect(url_for("login"))

            if session.get("role") not in roles:
                flash(
                    "You do not have permission to access this page.",
                    "error"
                )
                return redirect(url_for("index"))

            return view(*args, **kwargs)

        return wrapped_view

    return decorator


def api_login_required(view):
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({
                "success": False,
                "error": "Please log in."
            }), 401

        return view(*args, **kwargs)

    return wrapped_view


def api_role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapped_view(*args, **kwargs):
            if not session.get("user_id"):
                return jsonify({
                    "success": False,
                    "error": "Please log in."
                }), 401

            if session.get("role") not in roles:
                return jsonify({
                    "success": False,
                    "error": "Permission denied."
                }), 403

            return view(*args, **kwargs)

        return wrapped_view

    return decorator


def json_error(message, status=400):
    return jsonify({
        "success": False,
        "error": message
    }), status


# ==================================================
# HOME PAGE
# ==================================================

@app.route("/", endpoint="home")
@app.route("/", endpoint="index")
def homepage():

    if session.get("user_id"):

        if session.get("role") == "manager":
            return redirect(url_for("manager_dashboard"))

        if session.get("role") == "driver":
            return redirect(url_for("driver_dashboard"))

    return render_template("index.html")


# ==================================================
# REGISTER
# ==================================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "GET":
        return render_template("register.html")

    name = (request.form.get("name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    password = request.form.get("password") or ""

    if not name or not email or not password:
        flash("Please complete all required fields.", "error")
        return redirect(url_for("register"))

    existing_user = query_one(
        "SELECT id FROM users WHERE LOWER(email) = LOWER(?)",
        (email,)
    )

    if existing_user:
        flash("Email is already registered.", "error")
        return redirect(url_for("register"))

    password_hash = generate_password_hash(password)

    execute(
        """
        INSERT INTO users (
            name,
            email,
            password_hash,
            role
        )
        VALUES (?, ?, ?, ?)
        """,
        (
            name,
            email,
            password_hash,
            "driver"
        )
    )

    flash(
        "Registration successful. Please log in.",
        "success"
    )

    return redirect(url_for("login"))


# ==================================================
# LOGIN
# ==================================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "GET":
        return render_template("login.html")

    email = (
        request.form.get("email") or ""
    ).strip().lower()

    password = request.form.get("password") or ""

    if not email or not password:
        flash("Enter your email and password.", "error")
        return redirect(url_for("login"))

    user = query_one(
        """
        SELECT *
        FROM users
        WHERE LOWER(email) = LOWER(?)
        """,
        (email,)
    )

    if not user or not check_password_hash(
        user["password_hash"],
        password
    ):
        flash("Invalid email or password.", "error")
        return redirect(url_for("login"))

    session.clear()

    session["user_id"] = user["id"]
    session["name"] = user["name"]
    session["email"] = user["email"]
    session["role"] = user["role"]

    if user["role"] == "manager":
        return redirect(url_for("manager_dashboard"))

    if user["role"] == "driver":
        return redirect(url_for("driver_dashboard"))

    session.clear()

    flash("Your account has an invalid role.", "error")
    return redirect(url_for("login"))


# ==================================================
# LOGOUT
# ==================================================

@app.route("/logout")
def logout():

    session.clear()

    flash("You have been logged out.", "success")

    return redirect(url_for("home"))


# ==================================================
# MANAGER DASHBOARD
# ==================================================

@app.route("/manager")
@login_required
@role_required("manager")
def manager_dashboard():

    return render_template(
        "manager.html",
        user_name=session.get("name", "Manager"),
        user_email=session.get("email", ""),
        user_role=session.get("role", "manager")
    )


# ==================================================
# DRIVER DASHBOARD
# ==================================================

@app.route("/driver")
@login_required
@role_required("driver")
def driver_dashboard():

    return render_template(
        "driver.html",
        user_name=session.get("name", "Driver"),
        user_email=session.get("email", ""),
        user_role=session.get("role", "driver")
    )


# ==================================================
# MANAGER OVERVIEW API
# ==================================================

@app.route("/api/manager/overview")
@api_login_required
@api_role_required("manager")
def manager_overview():

    delivery_stats = query_one(
        """
        SELECT
            COUNT(*) AS total,
            SUM(
                CASE WHEN status = 'Pending'
                THEN 1 ELSE 0 END
            ) AS pending,
            SUM(
                CASE WHEN status = 'Assigned'
                THEN 1 ELSE 0 END
            ) AS assigned,
            SUM(
                CASE WHEN status = 'In Transit'
                THEN 1 ELSE 0 END
            ) AS in_transit,
            SUM(
                CASE WHEN status = 'Delivered'
                THEN 1 ELSE 0 END
            ) AS delivered
        FROM deliveries
        """
    ) or {}

    vehicle_stats = query_one(
        """
        SELECT COUNT(*) AS total
        FROM vehicles
        """
    ) or {}

    driver_stats = query_one(
        """
        SELECT COUNT(*) AS total
        FROM users
        WHERE role = 'driver'
        """
    ) or {}

    latest_run = query_one(
        """
        SELECT
            total_distance_km,
            estimated_cost,
            deliveries_assigned,
            created_at
        FROM optimization_runs
        ORDER BY id DESC
        LIMIT 1
        """
    )

    return jsonify({
        "deliveries": delivery_stats,
        "vehicles": vehicle_stats,
        "drivers": driver_stats,
        "latest_run": latest_run
    })


# ==================================================
# GET DELIVERIES
# ==================================================


# ==================================================
# GET DELIVERIES
# ==================================================

# ==================================================
# GET DELIVERIES
# ==================================================

# ==================================================
# GET DELIVERIES
# ==================================================

@app.route("/api/deliveries", methods=["GET"])
@api_login_required
def get_deliveries():

    role = session.get("role")
    user_id = session.get("user_id")

    if role == "driver":

        # Return ONLY deliveries assigned to the logged-in driver.
        deliveries = query_all(
            """
            SELECT
                d.*,
                v.vehicle_code,
                u.name AS driver_name
            FROM deliveries d
            LEFT JOIN vehicles v
                ON v.id = d.vehicle_id
            LEFT JOIN users u
                ON u.id = d.driver_id
            WHERE d.driver_id = ?
            ORDER BY
                CASE
                    WHEN d.stop_order IS NULL THEN 1
                    ELSE 0
                END,
                d.stop_order ASC,
                d.id ASC
            """,
            (user_id,)
        )

        return jsonify(deliveries)

    elif role == "manager":

        # Managers can view all deliveries.
        deliveries = query_all(
            """
            SELECT
                d.*,
                v.vehicle_code,
                u.name AS driver_name
            FROM deliveries d
            LEFT JOIN vehicles v
                ON v.id = d.vehicle_id
            LEFT JOIN users u
                ON u.id = d.driver_id
            ORDER BY
                CASE
                    WHEN d.stop_order IS NULL THEN 1
                    ELSE 0
                END,
                d.stop_order ASC,
                d.id ASC
            """
        )

        return jsonify(deliveries)

    return json_error("Permission denied.", 403)

# ==================================================
# CREATE DELIVERY
# ==================================================


# ==================================================
# CREATE DELIVERY
# ==================================================

@app.route("/api/deliveries", methods=["POST"])
@api_login_required
@api_role_required("manager")
def create_delivery():
    from datetime import datetime

    data = request.get_json(silent=True) or request.form

    # Validate the fields actually present in the delivery form.
    required_fields = [
        "customer_name",
        "address",
        "latitude",
        "longitude",
        "weight_kg"
    ]

    for field in required_fields:
        if data.get(field) in (None, ""):
            return json_error(
                f"{field.replace('_', ' ').title()} is required."
            )

    # Validate numeric values.
    try:
        latitude = float(data.get("latitude"))
        longitude = float(data.get("longitude"))
        weight = float(data.get("weight_kg"))

    except (TypeError, ValueError):
        return json_error(
            "Latitude, longitude and weight must be numeric."
        )

    if not -90 <= latitude <= 90:
        return json_error("Latitude must be between -90 and 90.")

    if not -180 <= longitude <= 180:
        return json_error("Longitude must be between -180 and 180.")

    if weight <= 0:
        return json_error("Weight must be greater than zero.")

    # Generate an order code if the form does not provide one.
    order_code = (
        data.get("order_code") or ""
    ).strip()

    if not order_code:
        while True:
            order_code = (
                "ORD-"
                + datetime.now().strftime("%Y%m%d")
                + "-"
                + secrets.token_hex(3).upper()
            )

            existing = query_one(
                "SELECT id FROM deliveries WHERE order_code = ?",
                (order_code,)
            )

            if not existing:
                break

    # Check for duplicate manually supplied order codes.
    else:
        existing = query_one(
            "SELECT id FROM deliveries WHERE order_code = ?",
            (order_code,)
        )

        if existing:
            return json_error(
                "This order code already exists. Please try again."
            )

    priority = (data.get("priority") or "Normal").strip()

    if priority not in ("Normal", "High", "Urgent", "Low"):
        priority = "Normal"

    # Save the delivery to SQLite.
    execute(
        """
        INSERT INTO deliveries (
            order_code,
            customer_name,
            address,
            latitude,
            longitude,
            weight_kg,
            priority,
            status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending')
        """,
        (
            order_code,
            data.get("customer_name").strip(),
            data.get("address").strip(),
            latitude,
            longitude,
            weight,
            priority
        )
    )

    return jsonify({
        "success": True,
        "message": "Delivery added successfully.",
        "order_code": order_code
    }), 201



# ==================================================
# UPDATE DELIVERY
# ==================================================

@app.route(
    "/api/deliveries/<int:delivery_id>",
    methods=["PATCH", "PUT"]
)
@api_login_required
@api_role_required("manager")
def update_delivery(delivery_id):

    data = request.get_json(silent=True) or {}

    allowed_fields = {
        "order_code",
        "customer_name",
        "address",
        "latitude",
        "longitude",
        "weight_kg",
        "priority",
        "status"
    }

    updates = {
        key: value
        for key, value in data.items()
        if key in allowed_fields
    }

    if not updates:
        return json_error("No valid fields provided.")

    for field in ("latitude", "longitude", "weight_kg"):

        if field not in updates:
            continue

        try:
            updates[field] = float(updates[field])

        except (TypeError, ValueError):
            return json_error(f"Invalid {field}.")

    if (
        "latitude" in updates
        and not -90 <= updates["latitude"] <= 90
    ):
        return json_error("Invalid latitude.")

    if (
        "longitude" in updates
        and not -180 <= updates["longitude"] <= 180
    ):
        return json_error("Invalid longitude.")

    if (
        "weight_kg" in updates
        and updates["weight_kg"] <= 0
    ):
        return json_error("Weight must be greater than zero.")

    fields = ", ".join(
        f"{field} = ?" for field in updates
    )

    values = list(updates.values())
    values.append(delivery_id)

    execute(
        f"""
        UPDATE deliveries
        SET {fields}
        WHERE id = ?
        """,
        tuple(values)
    )

    return jsonify({
        "success": True,
        "message": "Delivery updated successfully."
    })


# ==================================================
# DELETE DELIVERY
# ==================================================

@app.route(
    "/api/deliveries/<int:delivery_id>",
    methods=["DELETE"]
)
@api_login_required
@api_role_required("manager")
def delete_delivery(delivery_id):

    execute(
        "DELETE FROM deliveries WHERE id = ?",
        (delivery_id,)
    )

    return jsonify({
        "success": True,
        "message": "Delivery deleted successfully."
    })


# ==================================================
# ASSIGN DELIVERY
# ==================================================

@app.route(
    "/api/deliveries/<int:delivery_id>/assign",
    methods=["PATCH", "POST"]
)
@api_login_required
@api_role_required("manager")
def assign_delivery(delivery_id):

    data = request.get_json(silent=True) or {}

    driver_id = data.get("driver_id")
    vehicle_id = data.get("vehicle_id")

    if vehicle_id:

        vehicle = query_one(
            """
            SELECT id, driver_id
            FROM vehicles
            WHERE id = ?
            """,
            (vehicle_id,)
        )

        if not vehicle:
            return json_error("Vehicle not found.", 404)

        if not vehicle["driver_id"]:
            return json_error(
                "Assign a driver to this vehicle first."
            )

        if (
            driver_id
            and str(driver_id) != str(vehicle["driver_id"])
        ):
            return json_error(
                "The selected vehicle belongs to another driver."
            )

        driver_id = vehicle["driver_id"]

    execute(
        """
        UPDATE deliveries
        SET driver_id = ?,
            vehicle_id = ?,
            status = 'Assigned'
        WHERE id = ?
        """,
        (
            driver_id or None,
            vehicle_id or None,
            delivery_id
        )
    )

    return jsonify({
        "success": True,
        "message": "Delivery assigned successfully."
    })


    # ==================================================
# GET REGISTERED DRIVERS
# ==================================================

@app.route("/api/drivers", methods=["GET"])
@api_login_required
@api_role_required("manager")
def get_drivers():

    drivers = query_all(
        """
        SELECT id, name, email, created_at
        FROM users
        WHERE role = 'driver'
        ORDER BY id DESC
        """
    )

    return jsonify(drivers)


# ==================================================
# GET VEHICLES
# ==================================================

@app.route("/api/vehicles", methods=["GET"])
@api_login_required
@api_role_required("manager")
def get_vehicles():

    vehicles = query_all(
        """
        SELECT
            v.*,
            u.name AS driver_name
        FROM vehicles v
        LEFT JOIN users u
            ON u.id = v.driver_id
        ORDER BY v.id
        """
    )

    return jsonify(vehicles)


# ==================================================
# CREATE VEHICLE
# ==================================================

@app.route("/api/vehicles", methods=["POST"])
@api_login_required
@api_role_required("manager")
def create_vehicle():

    data = request.get_json(silent=True) or {}

    try:
        capacity = float(data.get("capacity_kg", 0))
        cost_per_km = float(data.get("cost_per_km", 0))

    except (TypeError, ValueError):
        return json_error(
            "Capacity and cost must be numeric."
        )

    if capacity <= 0:
        return json_error("Capacity must be greater than zero.")

    if cost_per_km < 0:
        return json_error("Cost cannot be negative.")

    execute(
        """
        INSERT INTO vehicles (
            vehicle_code,
            vehicle_type,
            capacity_kg,
            cost_per_km,
            driver_id,
            available
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            data.get("vehicle_code"),
            data.get("vehicle_type", "Van"),
            capacity,
            cost_per_km,
            data.get("driver_id") or None,
            data.get("available", 1)
        )
    )

    return jsonify({
        "success": True,
        "message": "Vehicle created successfully."
    }), 201


# ==================================================
# UPDATE VEHICLE
# ==================================================

@app.route(
    "/api/vehicles/<int:vehicle_id>",
    methods=["PATCH", "PUT"]
)
@api_login_required
@api_role_required("manager")
def update_vehicle(vehicle_id):

    data = request.get_json(silent=True) or {}

    allowed_fields = {
        "vehicle_code",
        "vehicle_type",
        "capacity_kg",
        "cost_per_km",
        "driver_id",
        "available"
    }

    updates = {
        key: value
        for key, value in data.items()
        if key in allowed_fields
    }

    if not updates:
        return json_error("No valid vehicle fields provided.")

    for field in ("capacity_kg", "cost_per_km"):

        if field not in updates:
            continue

        try:
            updates[field] = float(updates[field])

        except (TypeError, ValueError):
            return json_error(f"Invalid {field}.")

    if (
        "capacity_kg" in updates
        and updates["capacity_kg"] <= 0
    ):
        return json_error("Capacity must be positive.")

    if (
        "cost_per_km" in updates
        and updates["cost_per_km"] < 0
    ):
        return json_error("Cost cannot be negative.")

    fields = ", ".join(
        f"{field} = ?" for field in updates
    )

    values = list(updates.values())
    values.append(vehicle_id)

    execute(
        f"""
        UPDATE vehicles
        SET {fields}
        WHERE id = ?
        """,
        tuple(values)
    )

    return jsonify({
        "success": True,
        "message": "Vehicle updated successfully."
    })


# ==================================================
# DELETE VEHICLE
# ==================================================

@app.route(
    "/api/vehicles/<int:vehicle_id>",
    methods=["DELETE"]
)
@api_login_required
@api_role_required("manager")
def delete_vehicle(vehicle_id):

    execute(
        "DELETE FROM vehicles WHERE id = ?",
        (vehicle_id,)
    )

    return jsonify({
        "success": True,
        "message": "Vehicle deleted successfully."
    })


# ==================================================
# GET DRIVERS
# ==================================================

@app.route("/api/driver/deliveries", methods=["GET"])
@api_login_required
def get_driver_deliveries():
    if session.get("role") != "driver":
        return json_error("Driver access required.", 403)

    driver_id = session.get("user_id")

    if not driver_id:
        return json_error("Please log in again.", 401)

    deliveries = query_all(
        """
        SELECT d.*, v.vehicle_code
        FROM deliveries AS d
        LEFT JOIN vehicles AS v ON v.id = d.vehicle_id
        WHERE d.driver_id = ?
        ORDER BY
            CASE WHEN d.stop_order IS NULL THEN 1 ELSE 0 END,
            d.stop_order ASC,
            d.id ASC
        """,
        (driver_id,)
    )

    return jsonify(deliveries)

# ==================================================
# ROUTE OPTIMIZATION
# ==================================================

@app.route("/api/optimize", methods=["POST"])
@api_login_required
@api_role_required("manager")
def optimize():

    data = request.get_json(silent=True) or {}

    try:
        depot = {
            "latitude": float(
                data.get("depot_lat", 18.5204)
            ),
            "longitude": float(
                data.get("depot_lon", 73.8567)
            ),
            "name": "Depot / Warehouse"
        }

    except (TypeError, ValueError):
        return json_error("Invalid depot coordinates.")

    if not -90 <= depot["latitude"] <= 90:
        return json_error("Invalid depot latitude.")

    if not -180 <= depot["longitude"] <= 180:
        return json_error("Invalid depot longitude.")

    deliveries = query_all(
        """
        SELECT *
        FROM deliveries
        WHERE status IN ('Pending', 'Assigned')
        ORDER BY id
        """
    )

    vehicles = query_all(
        """
        SELECT
            v.*,
            u.name AS driver_name
        FROM vehicles v
        JOIN users u
            ON u.id = v.driver_id
        WHERE u.role = 'driver'
          AND COALESCE(v.available, 1) = 1
          AND NOT EXISTS (
              SELECT 1
              FROM deliveries d
              WHERE d.vehicle_id = v.id
                AND d.status = 'In Transit'
          )
        ORDER BY v.id
        """
    )

    try:
        result = optimize_routes(
            depot,
            deliveries,
            vehicles
        )

    except Exception:
        app.logger.exception("Route optimization failed")

        return json_error(
            "Route optimization failed. Check the server console.",
            500
        )

    routes = result.get("routes", [])
    unassigned = result.get("unassigned", [])

    # Reset assignments for deliveries in this optimization run.
    for delivery in deliveries:

        execute(
            """
            UPDATE deliveries
            SET driver_id = NULL,
                vehicle_id = NULL,
                stop_order = NULL,
                status = 'Pending'
            WHERE id = ?
            """,
            (delivery["id"],)
        )

    # Save the optimized route for each vehicle.
    for route in routes:

        vehicle = route.get("vehicle") or {}

        driver_id = route.get("driver_id")
        vehicle_id = (
            route.get("vehicle_id")
            or vehicle.get("id")
        )

        for stop in route.get("stops", []):

            delivery_id = stop.get("id")

            if delivery_id is None:
                continue

            execute(
                """
                UPDATE deliveries
                SET driver_id = ?,
                    vehicle_id = ?,
                    stop_order = ?,
                    status = 'Assigned'
                WHERE id = ?
                """,
                (
                    driver_id,
                    vehicle_id,
                    stop.get("stop_order"),
                    delivery_id
                )
            )

    total_distance_km = float(result.get("total_distance_km") or 0)
    estimated_cost = float(result.get("estimated_cost") or 0)
    deliveries_assigned = sum(
        len(route.get("stops", []))
        for route in routes
    )

    # Save the latest result so the manager overview can display its distance
    # and cost after refresh/navigation, instead of always showing 0 km.
    execute(
        """
        INSERT INTO optimization_runs (
            total_distance_km,
            estimated_cost,
            deliveries_assigned
        )
        VALUES (?, ?, ?)
        """,
        (
            total_distance_km,
            estimated_cost,
            deliveries_assigned
        )
    )

    return jsonify({
        "success": True,
        "routes": routes,
        "unassigned": unassigned,
        "total_distance_km": total_distance_km,
        "estimated_cost": estimated_cost,
        "deliveries_assigned": deliveries_assigned,
        "distance_source": result.get(
            "distance_source"
        ),
        "message": (
            f"Optimization completed. "
            f"{len(routes)} route(s) generated."
        )
    })


# ==================================================
# DRIVER OVERVIEW
# ==================================================

@app.route("/api/driver/overview")
@api_login_required
@api_role_required("driver")
def driver_overview():

    driver_id = session["user_id"]

    stats = query_one(
        """
        SELECT
            COUNT(*) AS total,
            SUM(
                CASE WHEN status = 'Assigned'
                THEN 1 ELSE 0 END
            ) AS assigned,
            SUM(
                CASE WHEN status = 'In Transit'
                THEN 1 ELSE 0 END
            ) AS in_transit,
            SUM(
                CASE WHEN status = 'Delivered'
                THEN 1 ELSE 0 END
            ) AS delivered,
            SUM(
                CASE WHEN status = 'Issue'
                THEN 1 ELSE 0 END
            ) AS issues
        FROM deliveries
        WHERE driver_id = ?
        """,
        (driver_id,)
    ) or {}

    vehicle = query_one(
        """
        SELECT vehicle_code, vehicle_type
        FROM vehicles
        WHERE driver_id = ?
        ORDER BY id
        LIMIT 1
        """,
        (driver_id,)
    ) or {}

    return jsonify({
        "stats": stats,
        "vehicle": vehicle,
        "driver": {
            "id": driver_id,
            "name": session.get("name")
        }
    })


# ==================================================
# DRIVER DELIVERY STATUS
# ==================================================

@app.route(
    "/api/driver/deliveries/<int:delivery_id>",
    methods=["PATCH"]
)
@api_login_required
@api_role_required("driver")
def driver_update_delivery(delivery_id):

    data = request.get_json(silent=True) or {}

    status = data.get("status")

    allowed_statuses = {
        "In Transit",
        "Delivered",
        "Issue"
    }

    if status not in allowed_statuses:
        return json_error("Invalid delivery status.")

    delivery = query_one(
        """
        SELECT id
        FROM deliveries
        WHERE id = ?
          AND driver_id = ?
        """,
        (
            delivery_id,
            session["user_id"]
        )
    )

    if not delivery:
        return json_error(
            "Delivery not found for this driver.",
            404
        )

    execute(
        """
        UPDATE deliveries
        SET status = ?
        WHERE id = ?
          AND driver_id = ?
        """,
        (
            status,
            delivery_id,
            session["user_id"]
        )
    )

    return jsonify({
        "success": True,
        "message": "Delivery status updated.",
        "delivery_id": delivery_id,
        "status": status
    })


# ==================================================
# CREATE MANAGER CLI COMMAND
# ==================================================

@app.cli.command("create-manager")
@click.option("--name", prompt=True)
@click.option("--email", prompt=True)
@click.password_option()
def create_manager(name, email, password):
    """Create a manager account."""

    email = email.strip().lower()

    existing = query_one(
        """
        SELECT id
        FROM users
        WHERE LOWER(email) = LOWER(?)
        """,
        (email,)
    )

    if existing:
        click.echo(
            "An account with this email already exists."
        )
        return

    execute(
        """
        INSERT INTO users (
            name,
            email,
            password_hash,
            role
        )
        VALUES (?, ?, ?, 'manager')
        """,
        (
            name.strip(),
            email,
            generate_password_hash(password)
        )
    )

    click.echo(
        "Manager account created successfully."
    )


# ==================================================
# RUN APPLICATION
# ==================================================

if __name__ == "__main__":
    app.run(debug=True)