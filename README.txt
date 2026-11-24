RouteOptiX — Smart Delivery Route & Logistics Optimization
Flask + SQLite | Manager workspace + Driver workspace

SETUP
1. Keep a backup of your current project folder and SQLite database.
2. Extract this project to a folder, for example D:\RouteOptiX.
3. Open that folder in VS Code (the folder containing app.py).
4. In the VS Code terminal run:
      python -m pip install -r requirements.txt
5. Create a manager account once:
      python -m flask --app app create-manager
   Enter the manager name, email, and a password of at least 8 characters.
6. Start the application:
      python app.py
7. Open http://127.0.0.1:5000

DATABASE
- SQLite is built into Python; no MySQL server is required.
- Default database: instance/routeoptix.db
- If a routeoptix.db already exists in the project root and there is no instance/routeoptix.db,
  the application reuses the root database.
- You can set ROUTEOPTIX_DB_PATH to use a specific database file.
- Never delete your existing .db file unless you intentionally want to erase its records.
- The app creates missing tables and adds compatible missing columns at startup. If your older
  database uses a substantially different schema, keep a backup and use a fresh database file.

WORKFLOW
1. Register a driver account through Create account.
2. Log in as manager (manager account is created through the CLI command above).
3. Open Fleet & Drivers, add a vehicle, and assign an unassigned driver to it.
4. Open Deliveries, create deliveries with customer, address, latitude, longitude, weight and priority.
5. Manually choose a vehicle and click Assign, or use Route optimization to assign all eligible
   Pending/Assigned deliveries across available vehicles with assigned drivers.
6. The driver logs in and sees deliveries assigned to their account. They can start a delivery,
   report an issue, or mark an in-transit delivery delivered.
7. Manager metrics/statuses refresh automatically while the dashboard is open.

AVAILABLE OPERATIONS
Manager: create/edit/delete eligible deliveries, manually assign/reassign vehicles, change status,
add/edit/delete vehicles, assign drivers, toggle vehicle availability, optimize routes, and view analytics.
Driver: view assigned deliveries, view map and planned stop sequence, start delivery, report an issue,
and mark an in-transit delivery delivered.

ROUTE MODEL LIMITATION
The optimizer uses Haversine straight-line distances, nearest-neighbour stop ordering, and a 2-opt
improvement heuristic with capacity and priority rules. This is not a road-network routing engine;
actual road distances, traffic and ETAs require a road-routing provider.

TROUBLESHOOTING
- If 'flask' is not recognized, use `python -m flask --app app create-manager`.
- If Flask is missing, run `python -m pip install -r requirements.txt`.
- If port 5000 is already in use, stop the other server with Ctrl+C before starting this project.
- Keep this terminal open while using the local website.
