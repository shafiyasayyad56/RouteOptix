(() => {
  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

  const escapeHtml = value =>
    String(value ?? "").replace(/[&<>"']/g, char => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    }[char]));

  const money = value =>
    Number(value || 0).toLocaleString("en-IN", {
      maximumFractionDigits: 2
    });

  const number = value => {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : 0;
  };

  const depotDefault = {
    latitude: 18.5204,
    longitude: 73.8567,
    name: "Warehouse / Depot"
  };

  const routeColors = [
    "#2563eb",
    "#059669",
    "#7c3aed",
    "#d97706",
    "#db2777",
    "#0891b2",
    "#dc2626",
    "#4f46e5"
  ];

  const manager = document.body.dataset.role === "manager";
  const driver = document.body.dataset.role === "driver";

  let deliveriesCache = [];
  let vehiclesCache = [];
  let driversCache = [];
  let managerMap;
  let optimizationMap;
  let driverMap;

  let latestRoutes = [];
  let latestDepot = { ...depotDefault };

  const todayLabel = $("#todayLabel");

  if (todayLabel) {
    todayLabel.textContent = new Date().toLocaleDateString("en-IN", {
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric"
    });
  }

  // --------------------------------------------------
  // API AND NOTIFICATIONS
  // --------------------------------------------------

  async function api(url, options = {}) {
    const response = await fetch(url, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {})
      }
    });

    let data = {};

    try {
      data = await response.json();
    } catch (_) {}

    if (!response.ok) {
      throw new Error(
        data.error || data.message || "Request failed. Please try again."
      );
    }

    return data;
  }

  function notice(
    message,
    type = "success",
    target = manager ? "#appNotice" : "#driverNotice"
  ) {
    const element = $(target);

    if (!element) return;

    element.textContent = message;
    element.className = `app-notice ${type}`;
    element.hidden = false;

    window.clearTimeout(element._hideTimer);

    element._hideTimer = window.setTimeout(() => {
      element.hidden = true;
    }, 5500);
  }

  function statusClass(status) {
    return `status-${String(status || "Pending").replaceAll(" ", "-")}`;
  }

  function statusBadge(status) {
    return `
      <span class="status-badge ${statusClass(status)}">
        ${escapeHtml(status || "Pending")}
      </span>
    `;
  }

  function priorityBadge(priority) {
    const value = priority || "Normal";

    return `
      <span class="priority-pill priority-${escapeHtml(value)}">
        ${escapeHtml(value)}
      </span>
    `;
  }

  // --------------------------------------------------
  // MAP INITIALIZATION
  // --------------------------------------------------

  function initMaps() {
    if (!window.L) return;

    const createMap = id => {
      const element = document.getElementById(id);

      if (!element) return null;

      const map = L.map(element).setView(
        [depotDefault.latitude, depotDefault.longitude],
        12
      );

      L.tileLayer(
        "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png",
        {
          maxZoom: 19,
          attribution: "&copy; OpenStreetMap contributors"
        }
      ).addTo(map);

      return map;
    };

    if (manager) {
      managerMap = createMap("managerMap");
      optimizationMap = createMap("optimizationMap");
    }

    if (driver) {
      driverMap = createMap("driverMap");
    }
  }

  function mapRefresh(map) {
    if (map) {
      window.setTimeout(() => map.invalidateSize(), 100);
    }
  }

  function clearRouteLayers(map) {
    if (!map || !window.L) return;

    map.eachLayer(layer => {
      if (
        layer instanceof L.Marker ||
        layer instanceof L.Polyline ||
        layer instanceof L.CircleMarker
      ) {
        map.removeLayer(layer);
      }
    });
  }

  function validPoint(latitude, longitude) {
    const lat = Number(latitude);
    const lon = Number(longitude);

    return (
      Number.isFinite(lat) &&
      Number.isFinite(lon) &&
      lat >= -90 &&
      lat <= 90 &&
      lon >= -180 &&
      lon <= 180
    );
  }

  function pointFor(row) {
    if (!validPoint(row.latitude, row.longitude)) {
      return null;
    }

    return [Number(row.latitude), Number(row.longitude)];
  }

  function numberedIcon(numberValue, color) {
    return L.divIcon({
      className: "route-number-marker-wrapper",
      html: `
        <div style="
          width:30px;
          height:30px;
          border-radius:50%;
          background:${color};
          border:3px solid white;
          box-shadow:0 2px 8px rgba(0,0,0,.3);
          display:flex;
          align-items:center;
          justify-content:center;
          color:white;
          font-size:12px;
          font-weight:800;
        ">${escapeHtml(numberValue)}</div>
      `,
      iconSize: [30, 30],
      iconAnchor: [15, 15]
    });
  }

  function depotIcon() {
    return L.divIcon({
      className: "route-depot-marker-wrapper",
      html: `
        <div style="
          width:38px;
          height:38px;
          border-radius:12px;
          background:#111827;
          border:3px solid white;
          box-shadow:0 3px 10px rgba(0,0,0,.3);
          display:flex;
          align-items:center;
          justify-content:center;
          color:white;
          font-size:17px;
        ">
          <i class="fa-solid fa-warehouse"></i>
        </div>
      `,
      iconSize: [38, 38],
      iconAnchor: [19, 19]
    });
  }

  function addDepotMarker(map, depot) {
    if (!map || !validPoint(depot.latitude, depot.longitude)) return;

    L.marker(
      [Number(depot.latitude), Number(depot.longitude)],
      { icon: depotIcon(), zIndexOffset: 1000 }
    )
      .bindPopup(`
        <strong>Starting point</strong><br>
        ${escapeHtml(depot.name || "Warehouse / Depot")}<br>
        <small>Routes start and finish here.</small>
      `)
      .addTo(map);
  }

  // --------------------------------------------------
  // GENERAL DELIVERY MAP
  // --------------------------------------------------

  function drawLocations(map, rows, includeLines = false) {
    if (!map || !window.L) return;

    clearRouteLayers(map);

    const points = [];

    const orderedRows = [...rows].sort((a, b) => {
      const aOrder = Number(a.stop_order || 999999);
      const bOrder = Number(b.stop_order || 999999);

      return aOrder - bOrder || Number(a.id) - Number(b.id);
    });

    orderedRows.forEach((row, index) => {
      const point = pointFor(row);

      if (!point) return;

      points.push(point);

      const stopNumber = row.stop_order || index + 1;

      L.marker(point, {
        icon: numberedIcon(
          stopNumber,
          row.status === "Delivered" ? "#059669" : routeColors[0]
        )
      })
        .bindPopup(`
          <strong>Stop ${escapeHtml(stopNumber)}: ${escapeHtml(row.order_code)}</strong><br>
          ${escapeHtml(row.customer_name)}<br>
          ${escapeHtml(row.address)}<br>
          <strong>Status:</strong> ${escapeHtml(row.status)}
        `)
        .addTo(map);
    });

    if (includeLines && points.length > 0) {
      const depot = [
        depotDefault.latitude,
        depotDefault.longitude
      ];

      const path = [depot, ...points, depot];

      L.polyline(path, {
        color: routeColors[0],
        weight: 4,
        opacity: 0.8,
        dashArray: "7 7"
      }).addTo(map);

      points.push(depot);
    }

    if (points.length) {
      map.fitBounds(points, {
        padding: [30, 30],
        maxZoom: 14
      });
    } else {
      map.setView(
        [depotDefault.latitude, depotDefault.longitude],
        12
      );
    }
  }

  // --------------------------------------------------
  // DRIVER-WISE OPTIMIZATION MAP
  // --------------------------------------------------

  function drawOptimizationRoutes(routes) {
    if (!optimizationMap || !window.L) return;

    clearRouteLayers(optimizationMap);

    const allPoints = [];

    const depot = {
      latitude: number($("#depotLat")?.value ?? latestDepot.latitude),
      longitude: number($("#depotLon")?.value ?? latestDepot.longitude),
      name: "Warehouse / Depot"
    };

    latestDepot = depot;

    addDepotMarker(optimizationMap, depot);

    if (validPoint(depot.latitude, depot.longitude)) {
      allPoints.push([depot.latitude, depot.longitude]);
    }

    routes.forEach((route, routeIndex) => {
      const color = routeColors[routeIndex % routeColors.length];
      const stops = [...(route.stops || [])].sort(
        (a, b) => number(a.stop_order) - number(b.stop_order)
      );

      const points = [];

      stops.forEach((stop, stopIndex) => {
        const point = pointFor(stop);

        if (!point) return;

        points.push(point);
        allPoints.push(point);

        L.marker(point, {
          icon: numberedIcon(stop.stop_order || stopIndex + 1, color)
        })
          .bindPopup(`
            <strong>${escapeHtml(route.driver_name || "Driver")}</strong><br>
            Vehicle: ${escapeHtml(route.vehicle_code || "Not specified")}<br>
            Stop ${escapeHtml(stop.stop_order || stopIndex + 1)}:
            ${escapeHtml(stop.order_code)}<br>
            ${escapeHtml(stop.customer_name)}<br>
            ${escapeHtml(stop.address)}
          `)
          .addTo(optimizationMap);
      });

      if (points.length > 0) {
        const routePath = [
          [depot.latitude, depot.longitude],
          ...points,
          [depot.latitude, depot.longitude]
        ];

        L.polyline(routePath, {
          color,
          weight: 5,
          opacity: 0.85
        })
          .bindPopup(`
            <strong>${escapeHtml(route.driver_name || "Driver route")}</strong><br>
            Vehicle: ${escapeHtml(route.vehicle_code || "Not specified")}<br>
            Deliveries: ${stops.length}<br>
            Distance: ${money(route.distance_km)} km
          `)
          .addTo(optimizationMap);
      }
    });

    if (allPoints.length) {
      optimizationMap.fitBounds(allPoints, {
        padding: [40, 40],
        maxZoom: 14
      });
    } else {
      optimizationMap.setView(
        [depot.latitude, depot.longitude],
        12
      );
    }
  }

  // --------------------------------------------------
  // NAVIGATION
  // --------------------------------------------------

  function switchSection(name) {
    $$(".app-section").forEach(section => {
      section.classList.toggle(
        "active",
        section.id === `section-${name}`
      );
    });

    $$(".side-link[data-section]").forEach(button => {
      button.classList.toggle(
        "active",
        button.dataset.section === name
      );
    });

    const labels = {
      overview: "Overview",
      deliveries: "Deliveries",
      optimization: "Route optimization",
      fleet: "Fleet & drivers",
      analytics: "Analytics",
      "driver-overview": "My route",
      "driver-deliveries": "My deliveries"
    };

    const titles = {
      overview: "Delivery overview",
      deliveries: "Delivery management",
      optimization: "Route optimization",
      fleet: "Fleet & drivers",
      analytics: "Delivery analytics",
      "driver-overview": "Your delivery route",
      "driver-deliveries": "My deliveries"
    };

    if ($("#breadcrumbCurrent")) {
      $("#breadcrumbCurrent").textContent = labels[name] || "Workspace";
    }

    if ($("#pageTitle")) {
      $("#pageTitle").textContent = titles[name] || "Workspace";
    }

    if ($("#driverPageTitle")) {
      $("#driverPageTitle").textContent = titles[name] || "My route";
    }

    $("#sidebar")?.classList.remove("open");

    mapRefresh(managerMap);
    mapRefresh(optimizationMap);
    mapRefresh(driverMap);

    if (manager && name === "deliveries") loadDeliveries();
    if (manager && name === "fleet") loadFleet();
    if (manager && name === "analytics") loadAnalytics();

    if (driver && name.startsWith("driver-")) {
      loadDriverData();
    }
  }

  // --------------------------------------------------
  // DELIVERY TABLES
  // --------------------------------------------------

  async function loadDeliveries() {
    try {
      deliveriesCache = await api("/api/deliveries");

      renderDeliveries(deliveriesCache);
      renderRecent(deliveriesCache.slice(0, 8));
      drawLocations(managerMap, deliveriesCache);
    } catch (error) {
      notice(error.message, "error");
    }
  }

  function renderRecent(rows) {
    const tbody = $("#recentDeliveries");

    if (!tbody) return;

    if (!rows.length) {
      tbody.innerHTML = `
        <tr>
          <td colspan="5" class="empty-cell">
            No deliveries yet. Add your first order to begin.
          </td>
        </tr>
      `;
      return;
    }

    tbody.innerHTML = rows.map(row => `
      <tr>
        <td><span class="order-code">${escapeHtml(row.order_code)}</span></td>
        <td>${escapeHtml(row.customer_name)}</td>
        <td>${priorityBadge(row.priority)}</td>
        <td>
          ${escapeHtml(row.driver_name || "Unassigned")}<br>
          <small>${escapeHtml(row.vehicle_code || "No vehicle")}</small>
        </td>
        <td>${statusBadge(row.status)}</td>
      </tr>
    `).join("");
  }

  function renderDeliveries(rows) {
    const tbody = $("#deliveriesTable");

    if (!tbody) return;

    const term = ($("#deliverySearch")?.value || "").toLowerCase();

    const filtered = rows.filter(row =>
      [
        row.order_code,
        row.customer_name,
        row.address,
        row.priority,
        row.status,
        row.driver_name,
        row.vehicle_code
      ].some(value =>
        String(value || "").toLowerCase().includes(term)
      )
    );

    if (!filtered.length) {
      tbody.innerHTML = `
        <tr>
          <td colspan="7" class="empty-cell">
            No matching deliveries. Add a delivery to get started.
          </td>
        </tr>
      `;
      return;
    }

    tbody.innerHTML = filtered.map(row => {
      const vehicleOptions = vehiclesCache
        .filter(v => v.available && v.driver_id)
        .map(v => `
          <option value="${v.id}"
            ${Number(row.vehicle_id) === Number(v.id) ? "selected" : ""}>
            ${escapeHtml(v.vehicle_code)} — ${escapeHtml(v.driver_name || "Driver assigned")}
          </option>
        `)
        .join("");

      const editable = ["Pending", "Assigned"].includes(row.status);

      const assignment = editable
        ? `
          <div class="delivery-assignment">
            <select class="delivery-vehicle-select"
              aria-label="Vehicle for ${escapeHtml(row.order_code)}">
              <option value="">Choose vehicle</option>
              ${vehicleOptions}
            </select>
            <button class="btn btn-primary btn-sm assign-delivery"
              data-id="${row.id}">
              ${row.status === "Assigned" ? "Reassign" : "Assign"}
            </button>
          </div>
        `
        : '<span class="muted-small">Locked after dispatch</span>';

      const allowedStatuses = {
        Pending: ["Pending"],
        Assigned: ["Assigned", "Pending", "In Transit", "Issue"],
        "In Transit": ["In Transit", "Delivered", "Issue"],
        Delivered: ["Delivered"],
        Issue: ["Issue", "Pending", "Assigned"]
      }[row.status] || [row.status];

      const statusOptions = allowedStatuses.map(status => `
        <option value="${status}" ${row.status === status ? "selected" : ""}>
          ${status}
        </option>
      `).join("");

      const editButton = editable
        ? `<button class="btn btn-outline btn-sm edit-delivery" data-id="${row.id}">Edit</button>`
        : "";

      const deleteButton = ["Pending", "Assigned", "Issue"].includes(row.status)
        ? `
          <button class="icon-button delete-delivery"
            data-id="${row.id}" title="Delete delivery">
            <i class="fa-regular fa-trash-can"></i>
          </button>
        `
        : "";

      return `
        <tr>
          <td><span class="order-code">${escapeHtml(row.order_code)}</span></td>
          <td>
            <strong>${escapeHtml(row.customer_name)}</strong><br>
            <small>${escapeHtml(row.address)}</small>
          </td>
          <td>${money(row.weight_kg)} kg</td>
          <td>${priorityBadge(row.priority)}</td>
          <td>
            ${escapeHtml(row.driver_name || "Unassigned")}<br>
            <small>${escapeHtml(row.vehicle_code || "No vehicle")}</small>
          </td>
          <td>
            <select class="manager-status-select" data-id="${row.id}"
              aria-label="Change status for ${escapeHtml(row.order_code)}">
              ${statusOptions}
            </select><br>
            ${statusBadge(row.status)}
          </td>
          <td>
            <div class="delivery-row-actions">
              ${assignment}
              ${editButton}
              ${deleteButton}
            </div>
          </td>
        </tr>
      `;
    }).join("");
  }

  // --------------------------------------------------
  // OVERVIEW
  // --------------------------------------------------

  async function loadOverview() {
    try {
      const data = await api("/api/manager/overview");

      // Support both the existing frontend response format and
      // the alternative format used by the previously supplied app.py.
      const counts = data.counts || data.deliveries || {};
      const vehicles = data.vehicles || {};
      const run = data.latest_run || data.latestRun || null;

      if ($("#metricTotal")) {
        $("#metricTotal").textContent =
          number(counts.total);
      }

      if ($("#metricPending")) {
        $("#metricPending").textContent =
          number(counts.pending);
      }

      if ($("#metricVehicles")) {
        $("#metricVehicles").textContent =
          number(vehicles.available ?? vehicles.total);
      }

      if ($("#metricVehicleCaption")) {
        $("#metricVehicleCaption").textContent =
          `${number(vehicles.total)} registered vehicles`;
      }

      if ($("#metricDistance")) {
        $("#metricDistance").textContent =
          run ? money(run.total_distance_km) : "0";
      }

      if ($("#summaryDistance")) {
        $("#summaryDistance").textContent =
          run ? money(run.total_distance_km) : "0";
      }

      if ($("#summaryCost")) {
        $("#summaryCost").textContent =
          run ? money(run.estimated_cost) : "0";
      }

      if ($("#summaryAssigned")) {
        $("#summaryAssigned").textContent =
          run ? number(run.deliveries_assigned) : "0";
      }

      if ($("#analyticsCost")) {
        $("#analyticsCost").textContent =
          run ? money(run.estimated_cost) : "0";
      }

      if ($("#analyticsTotal")) {
        $("#analyticsTotal").textContent =
          number(counts.total);
      }

      if ($("#analyticsDelivered")) {
        $("#analyticsDelivered").textContent =
          number(counts.delivered);
      }

      if ($("#analyticsRate")) {
        $("#analyticsRate").textContent = counts.total
          ? Math.round(number(counts.delivered) / number(counts.total) * 100)
          : 0;
      }

      const statuses = [
        { name: "Pending", count: number(counts.pending) },
        { name: "Assigned", count: number(counts.assigned) },
        { name: "In Transit", count: number(counts.in_transit) },
        { name: "Delivered", count: number(counts.delivered) },
        { name: "Issue", count: number(counts.issue) }
      ];

      if ($("#statusBreakdown")) {
        $("#statusBreakdown").innerHTML = statuses.map(item => `
          <div>
            <strong>${item.count}</strong>
            <span>${item.name}</span>
          </div>
        `).join("");
      }
    } catch (error) {
      notice(error.message, "error");
    }
  }

  // --------------------------------------------------
  // FLEET
  // --------------------------------------------------

  async function loadFleet() {
    try {
      [vehiclesCache, driversCache] = await Promise.all([
        api("/api/vehicles"),
        api("/api/drivers")
      ]);

      const tbody = $("#vehiclesTable");

      if (tbody) {
        tbody.innerHTML = vehiclesCache.length
          ? vehiclesCache.map(v => {
              const driverOptions = `
                <option value="">Unassigned</option>
                ${driversCache.map(d => `
                  <option value="${d.id}"
                    ${Number(v.driver_id) === Number(d.id) ? "selected" : ""}>
                    ${escapeHtml(d.name)}
                  </option>
                `).join("")}
              `;

              return `
                <tr>
                  <td><span class="order-code">${escapeHtml(v.vehicle_code)}</span></td>
                  <td>${escapeHtml(v.vehicle_type)}</td>
                  <td>
                    ${money(v.capacity_kg)} kg<br>
                    <small>${money(v.current_load_kg)} kg assigned</small>
                  </td>
                  <td>₹${money(v.cost_per_km)}</td>
                  <td>
                    <div class="fleet-driver-edit">
                      <select class="fleet-driver-select" data-id="${v.id}">
                        ${driverOptions}
                      </select>
                      <button class="btn btn-outline btn-sm save-driver" data-id="${v.id}">
                        Save
                      </button>
                    </div>
                    <small>${escapeHtml(v.driver_email || "")}</small>
                  </td>
                  <td>
                    <button class="status-badge ${
                      v.available ? "status-Delivered" : "status-Issue"
                    } vehicle-toggle"
                      data-id="${v.id}"
                      data-available="${v.available ? 1 : 0}">
                      ${v.available ? "Available" : "Unavailable"}
                    </button>
                  </td>
                  <td>
                    <button class="btn btn-outline btn-sm edit-vehicle" data-id="${v.id}">Edit</button>
                    <button class="icon-button delete-vehicle" data-id="${v.id}">
                      <i class="fa-regular fa-trash-can"></i>
                    </button>
                  </td>
                </tr>
              `;
            }).join("")
          : `
            <tr>
              <td colspan="7" class="empty-cell">
                No vehicles registered yet. Add a vehicle and assign a driver.
              </td>
            </tr>
          `;
      }

      const select = $("#vehicleDriverSelect");

      if (select) {
        select.innerHTML = `
          <option value="">Unassigned</option>
          ${driversCache.map(d => `
            <option value="${d.id}">
              ${escapeHtml(d.name)} — ${escapeHtml(d.email)}
            </option>
          `).join("")}
        `;
      }

      renderDeliveries(deliveriesCache);

      const list = $("#driversList");

      if (list) {
        list.innerHTML = driversCache.length
          ? driversCache.map(d => {
              const vehicle = vehiclesCache.find(
                v => Number(v.driver_id) === Number(d.id)
              );

              return `
                <div class="driver-item">
                  <span class="driver-avatar-small">
                    ${escapeHtml((d.name || "?").slice(0, 1).toUpperCase())}
                  </span>
                  <div>
                    <strong>${escapeHtml(d.name)}</strong>
                    <small>
                      ${escapeHtml(d.email)} ·
                      ${vehicle
                        ? `Assigned to ${escapeHtml(vehicle.vehicle_code)}`
                        : "No vehicle assigned"}
                    </small>
                  </div>
                </div>
              `;
            }).join("")
          : '<div class="empty-cell">No driver accounts yet.</div>';
      }
    } catch (error) {
      notice(error.message, "error");
    }
  }

  async function loadAnalytics() {
    await loadOverview();
  }

  async function toggleVehicle(id, available) {
    try {
      const result = await api(`/api/vehicles/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ available: !available })
      });

      notice(result.message || "Vehicle availability updated.");

      await loadFleet();
      await loadOverview();
    } catch (error) {
      notice(error.message, "error");
    }
  }

  // --------------------------------------------------
  // DELIVERY CRUD
  // --------------------------------------------------

  let editingDeliveryId = null;

  async function createDelivery(event) {
    event.preventDefault();

    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form).entries());

    const id = data.delivery_id;
    delete data.delivery_id;

    try {
      const result = id
        ? await api(`/api/deliveries/${id}`, {
            method: "PATCH",
            body: JSON.stringify(data)
          })
        : await api("/api/deliveries", {
            method: "POST",
            body: JSON.stringify(data)
          });

      form.reset();
      form.hidden = true;
      editingDeliveryId = null;

      if ($("#deliverySubmitLabel")) {
        $("#deliverySubmitLabel").textContent = "Save delivery";
      }

      notice(result.message || (id ? "Delivery updated." : "Delivery added."));

      await Promise.all([
        loadDeliveries(),
        loadOverview(),
        loadFleet()
      ]);
    } catch (error) {
      notice(error.message, "error");
    }
  }

  async function createVehicle(event) {
    event.preventDefault();

    const form = event.currentTarget;
    const data = Object.fromEntries(new FormData(form).entries());

    try {
      const result = await api("/api/vehicles", {
        method: "POST",
        body: JSON.stringify(data)
      });

      form.reset();

      const typeField = form.querySelector('[name="vehicle_type"]');
      const costField = form.querySelector('[name="cost_per_km"]');

      if (typeField) typeField.value = "Delivery Van";
      if (costField) costField.value = "12";

      notice(result.message || "Vehicle added successfully.");

      await loadFleet();
      await loadOverview();
    } catch (error) {
      notice(error.message, "error");
    }
  }

  async function assignDelivery(id, button) {
    const row = button.closest("tr");
    const select = row?.querySelector(".delivery-vehicle-select");

    if (!select?.value) {
      notice("Choose a vehicle before clicking Assign.", "error");
      return;
    }

    button.disabled = true;

    try {
      const result = await api(`/api/deliveries/${id}/assign`, {
        method: "POST",
        body: JSON.stringify({ vehicle_id: select.value })
      });

      notice(result.message || "Delivery assigned.");

      await Promise.all([
        loadDeliveries(),
        loadOverview(),
        loadFleet()
      ]);
    } catch (error) {
      notice(error.message, "error");
    } finally {
      button.disabled = false;
    }
  }

  async function deleteDelivery(id) {
    if (!confirm("Delete this pending delivery?")) return;

    try {
      const result = await api(`/api/deliveries/${id}`, {
        method: "DELETE"
      });

      notice(result.message || "Delivery deleted.");

      await Promise.all([
        loadDeliveries(),
        loadOverview()
      ]);
    } catch (error) {
      notice(error.message, "error");
    }
  }

  async function changeManagerStatus(id, status) {
    const previous = deliveriesCache.find(
      row => Number(row.id) === Number(id)
    );

    if (
      previous &&
      previous.status !== status &&
      !confirm(`Change ${previous.order_code} from ${previous.status} to ${status}?`)
    ) {
      await loadDeliveries();
      return;
    }

    try {
      const result = await api(`/api/deliveries/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status })
      });

      notice(result.message || "Delivery status updated.");

      await Promise.all([
        loadDeliveries(),
        loadOverview(),
        loadFleet()
      ]);
    } catch (error) {
      notice(error.message, "error");
      await loadDeliveries();
    }
  }

  function startEditDelivery(id) {
    const row = deliveriesCache.find(
      item => Number(item.id) === Number(id)
    );

    if (!row) return;

    const form = $("#deliveryForm");

    if (!form) return;

    form.elements.delivery_id.value = row.id;

    [
      "order_code",
      "customer_name",
      "address",
      "latitude",
      "longitude",
      "weight_kg",
      "priority"
    ].forEach(key => {
      if (form.elements[key]) {
        form.elements[key].value = row[key] ?? "";
      }
    });

    form.hidden = false;
    editingDeliveryId = row.id;

    if ($("#deliverySubmitLabel")) {
      $("#deliverySubmitLabel").textContent = "Save changes";
    }

    form.scrollIntoView({
      behavior: "smooth",
      block: "center"
    });

    form.elements.customer_name?.focus();
  }

  async function saveVehicleDriver(id) {
    const select = document.querySelector(
      `.fleet-driver-select[data-id="${id}"]`
    );

    if (!select) return;

    try {
      const result = await api(`/api/vehicles/${id}`, {
        method: "PATCH",
        body: JSON.stringify({
          driver_id: select.value || null
        })
      });

      notice(result.message || "Driver assignment updated.");

      await Promise.all([
        loadFleet(),
        loadDeliveries(),
        loadOverview()
      ]);
    } catch (error) {
      notice(error.message, "error");
      await loadFleet();
    }
  }

  async function editVehicle(id) {
    const vehicle = vehiclesCache.find(
      item => Number(item.id) === Number(id)
    );

    if (!vehicle) return;

    const type = prompt("Vehicle type:", vehicle.vehicle_type);
    if (type === null) return;

    const capacity = prompt("Capacity in kg:", vehicle.capacity_kg);
    if (capacity === null) return;

    const cost = prompt("Operating cost per km (₹):", vehicle.cost_per_km);
    if (cost === null) return;

    try {
      const result = await api(`/api/vehicles/${id}`, {
        method: "PATCH",
        body: JSON.stringify({
          vehicle_type: type,
          capacity_kg: capacity,
          cost_per_km: cost
        })
      });

      notice(result.message || "Vehicle updated.");

      await loadFleet();
    } catch (error) {
      notice(error.message, "error");
    }
  }

  async function deleteVehicle(id) {
    const vehicle = vehiclesCache.find(
      item => Number(item.id) === Number(id)
    );

    if (
      !vehicle ||
      !confirm(`Delete vehicle ${vehicle.vehicle_code}?`)
    ) {
      return;
    }

    try {
      const result = await api(`/api/vehicles/${id}`, {
        method: "DELETE"
      });

      notice(result.message || "Vehicle deleted.");

      await Promise.all([
        loadFleet(),
        loadDeliveries(),
        loadOverview()
      ]);
    } catch (error) {
      notice(error.message, "error");
    }
  }

  // --------------------------------------------------
  // OPTIMIZATION RESULTS
  // --------------------------------------------------

  function renderRouteCard(route, index) {
    const color = routeColors[index % routeColors.length];

    const stops = [...(route.stops || [])].sort(
      (a, b) => number(a.stop_order) - number(b.stop_order)
    );

    const driverName = route.driver_name || route.driver || "Unassigned driver";
    const vehicleCode = route.vehicle_code || route.vehicle?.vehicle_code || "Vehicle not specified";

    const stopRows = stops.map((stop, stopIndex) => {
      const stopNumber = stop.stop_order || stopIndex + 1;

      return `
        <div style="
          display:flex;
          align-items:flex-start;
          gap:12px;
          padding:12px 0;
          border-bottom:1px solid #e5e7eb;
        ">
          <span style="
            flex:0 0 29px;
            width:29px;
            height:29px;
            border-radius:50%;
            background:${color};
            color:white;
            display:flex;
            align-items:center;
            justify-content:center;
            font-weight:800;
            font-size:12px;
          ">${stopNumber}</span>

          <div style="flex:1;min-width:0">
            <strong>${escapeHtml(stop.order_code || `Delivery ${stopNumber}`)}</strong>
            <div>${escapeHtml(stop.customer_name || "Customer")}</div>
            <small style="color:#64748b;display:block;margin-top:3px">
              ${escapeHtml(stop.address || "Address not available")}
            </small>
            <small style="color:#64748b">
              ${money(stop.weight_kg)} kg · ${escapeHtml(stop.priority || "Normal")} priority
            </small>
          </div>

          <div>${statusBadge(stop.status || "Assigned")}</div>
        </div>
      `;
    }).join("");

    return `
      <article class="route-result-card" style="
        border-left:4px solid ${color};
        padding:18px;
        margin-bottom:16px;
        border-radius:12px;
      ">
        <div style="
          display:flex;
          justify-content:space-between;
          gap:12px;
          align-items:flex-start;
          flex-wrap:wrap;
        ">
          <div>
            <div style="
              display:flex;
              align-items:center;
              gap:9px;
              flex-wrap:wrap;
            ">
              <span style="
                display:inline-block;
                width:11px;
                height:11px;
                border-radius:50%;
                background:${color};
              "></span>

              <strong>${escapeHtml(driverName)}</strong>
            </div>

            <div style="margin-top:6px;color:#64748b">
              <i class="fa-solid fa-truck"></i>
              ${escapeHtml(vehicleCode)}
            </div>
          </div>

          <span style="
            padding:6px 10px;
            border-radius:8px;
            background:#f1f5f9;
            font-size:12px;
            font-weight:700;
          ">${stops.length} deliveries</span>
        </div>

        <div style="
          display:grid;
          grid-template-columns:repeat(auto-fit,minmax(120px,1fr));
          gap:10px;
          margin:18px 0;
        ">
          <div style="padding:12px;background:#f8fafc;border-radius:9px">
            <small style="color:#64748b">Total distance</small>
            <div style="font-weight:800;margin-top:4px">
              ${money(route.distance_km)} km
            </div>
          </div>

          <div style="padding:12px;background:#f8fafc;border-radius:9px">
            <small style="color:#64748b">Estimated cost</small>
            <div style="font-weight:800;margin-top:4px">
              ₹${money(route.estimated_cost)}
            </div>
          </div>

          <div style="padding:12px;background:#f8fafc;border-radius:9px">
            <small style="color:#64748b">Vehicle load</small>
            <div style="font-weight:800;margin-top:4px">
              ${money(route.load_kg)} / ${money(route.capacity_kg)} kg
            </div>
          </div>
        </div>

        <div style="font-size:13px;font-weight:800;margin-bottom:8px">
          <i class="fa-solid fa-route" style="color:${color}"></i>
          OPTIMIZED DELIVERY SEQUENCE
        </div>

        <div style="
          padding:12px;
          border-radius:10px;
          background:#f8fafc;
          margin-bottom:12px;
          font-size:13px;
          font-weight:700;
        ">
          <i class="fa-solid fa-warehouse"></i>
          Warehouse
          <span style="color:#94a3b8"> → </span>
          ${stops.length} stop${stops.length === 1 ? "" : "s"}
          <span style="color:#94a3b8"> → </span>
          Return to warehouse
        </div>

        <div>
          ${stopRows || '<p class="empty-cell">No deliveries assigned to this route.</p>'}
        </div>

        <div style="
          margin-top:14px;
          font-size:13px;
          color:#475569;
          font-weight:700;
        ">
          <i class="fa-solid fa-warehouse"></i>
          Start and finish: Warehouse / Depot
        </div>
      </article>
    `;
  }

  async function optimize() {
    const button = $("#optimizeButton");

    if (!button) return;

    button.disabled = true;

    button.innerHTML = `
      <i class="fa-solid fa-spinner fa-spin"></i>
      Calculating routes…
    `;

    try {
      const depotLat = number(
        $("#depotLat")?.value ?? depotDefault.latitude
      );

      const depotLon = number(
        $("#depotLon")?.value ?? depotDefault.longitude
      );

      if (!validPoint(depotLat, depotLon)) {
        throw new Error("Enter valid warehouse latitude and longitude.");
      }

      latestDepot = {
        latitude: depotLat,
        longitude: depotLon,
        name: "Warehouse / Depot"
      };

      const result = await api("/api/optimize", {
        method: "POST",
        body: JSON.stringify({
          depot_lat: depotLat,
          depot_lon: depotLon
        })
      });

      const routes = result.routes || [];
      const unassigned = result.unassigned || [];

      latestRoutes = routes;

      const totalStops = routes.reduce(
        (sum, route) => sum + (route.stops || []).length,
        0
      );

      if ($("#resultDistance")) {
        $("#resultDistance").textContent = money(result.total_distance_km);
      }

      if ($("#resultCost")) {
        $("#resultCost").textContent = money(result.estimated_cost);
      }

      if ($("#resultStops")) {
        $("#resultStops").textContent = totalStops;
      }

      if ($("#resultUnassigned")) {
        $("#resultUnassigned").textContent = unassigned.length;
      }

      if ($("#optimizationStatus")) {
        $("#optimizationStatus").textContent = unassigned.length
          ? "Partially assigned"
          : "Plan created";

        $("#optimizationStatus").className =
          `status-pill ${unassigned.length ? "status-neutral" : "status-green"}`;
      }

      const target = $("#optimizationResults");

      if (target) {
        let html = "";

        if (routes.length) {
          html += `
            <div style="margin-bottom:18px">
              <h3 style="margin-bottom:6px">Driver-wise optimized routes</h3>
              <p style="color:#64748b;font-size:13px">
                Each driver has an independent delivery sequence.
                Follow the numbered stops for that driver's route.
              </p>
            </div>
          `;

          html += routes.map(renderRouteCard).join("");
        }

        if (unassigned.length) {
          const names = unassigned.map(item => {
            if (typeof item === "string") return item;
            return item.order_code || item.customer_name || `Delivery ${item.id ?? ""}`;
          });

          html += `
            <div class="app-notice error">
              <strong>Unassigned deliveries</strong><br>
              ${names.map(escapeHtml).join(", ")}
              <br><small>Check vehicle availability, driver assignments, and vehicle capacity.</small>
            </div>
          `;
        }

        if (!routes.length && !unassigned.length) {
          html = `
            <div class="empty-state">
              <i class="fa-solid fa-circle-exclamation"></i>
              <strong>No deliveries available to optimize</strong>
              <span>Add pending deliveries and ensure vehicles have drivers assigned.</span>
            </div>
          `;
        }

        target.innerHTML = html;
      }

      drawOptimizationRoutes(routes);

      notice(
        result.message ||
        `Optimization complete: ${totalStops} stops across ${routes.length} driver route(s).`
      );

      await Promise.all([
        loadDeliveries(),
        loadOverview(),
        loadFleet()
      ]);
    } catch (error) {
      notice(error.message, "error");
    } finally {
      button.disabled = false;
      button.innerHTML = `
        <i class="fa-solid fa-route"></i>
        Optimize deliveries
      `;
    }
  }

  // --------------------------------------------------
  // DRIVER DASHBOARD
  // --------------------------------------------------


async function loadDriverData() {
    try {
        const [stats, rows] = await Promise.all([
            api("/api/driver/overview"),
            api("/api/deliveries")
        ]);

        // The API must return only this logged-in driver's deliveries.
        if (!Array.isArray(rows)) {
            throw new Error("Unable to load your assigned deliveries.");
        }

        deliveriesCache = rows;

        const driverStats = stats.stats || stats;

        if ($("#driverAssigned")) {
            $("#driverAssigned").textContent = number(driverStats.assigned);
        }

        if ($("#driverInTransit")) {
            $("#driverInTransit").textContent = number(driverStats.in_transit);
        }

        if ($("#driverDelivered")) {
            $("#driverDelivered").textContent = number(driverStats.delivered);
        }

        if ($("#driverVehicle")) {
            $("#driverVehicle").textContent =
                stats.vehicle?.vehicle_code ||
                rows.find(row => row.vehicle_code)?.vehicle_code ||
                "Not assigned";
        }

        const orderedRows = [...rows].sort((a, b) => {
            const orderA = a.stop_order == null
                ? 999999
                : Number(a.stop_order);

            const orderB = b.stop_order == null
                ? 999999
                : Number(b.stop_order);

            return orderA - orderB || Number(a.id) - Number(b.id);
        });

        renderDriverStops(orderedRows);
        drawDriverRoute(orderedRows);

    } catch (error) {
        notice(error.message, "error", "#driverNotice");
    }
}

function drawDriverRoute(rows) {
    if (!driverMap || !window.L) return;

    // Clear previous route markers and lines.
    clearRouteLayers(driverMap);

    const depot = [
        depotDefault.latitude,
        depotDefault.longitude
    ];

    // Display only upcoming deliveries.
    // Delivered and Cancelled deliveries will not appear on the map.
    const upcomingRows = [...rows]
        .filter(row => {
            const status = String(row.status || "")
                .toLowerCase()
                .trim();

            return (
                status !== "delivered" &&
                status !== "cancelled" &&
                pointFor(row) !== null
            );
        })
        .sort((a, b) => {
            const orderA = a.stop_order == null
                ? 999999
                : Number(a.stop_order);

            const orderB = b.stop_order == null
                ? 999999
                : Number(b.stop_order);

            return orderA - orderB || Number(a.id) - Number(b.id);
        });

    // If no upcoming deliveries exist, show only the warehouse.
    if (upcomingRows.length === 0) {
        addDepotMarker(driverMap, {
            latitude: depot[0],
            longitude: depot[1],
            name: "Warehouse / Depot"
        });

        driverMap.setView(depot, 12);
        mapRefresh(driverMap);

        return;
    }

    // Display the warehouse marker.
    addDepotMarker(driverMap, {
        latitude: depot[0],
        longitude: depot[1],
        name: "Warehouse / Depot"
    });

    const deliveryPoints = [];

    upcomingRows.forEach((row, index) => {
        const point = pointFor(row);

        if (!point) return;

        deliveryPoints.push(point);

        const stopNumber = row.stop_order ?? index + 1;

        L.marker(point, {
            icon: numberedIcon(stopNumber, "#2563eb")
        })
        .bindPopup(`
            <strong>Upcoming Delivery - Stop ${escapeHtml(stopNumber)}</strong><br>
            Order: ${escapeHtml(row.order_code || "N/A")}<br>
            Customer: ${escapeHtml(row.customer_name || "N/A")}<br>
            Address: ${escapeHtml(row.address || "N/A")}<br>
            Status: ${escapeHtml(row.status || "Assigned")}
        `)
        .addTo(driverMap);
    });

    // Connect only upcoming deliveries in their assigned sequence.
    const routePoints = [
        depot,
        ...deliveryPoints,
        depot
    ];

    L.polyline(routePoints, {
        color: "#2563eb",
        weight: 5,
        opacity: 0.9
    })
    .bindPopup("Your upcoming delivery route")
    .addTo(driverMap);

    driverMap.fitBounds(routePoints, {
        padding: [40, 40],
        maxZoom: 15
    });

    mapRefresh(driverMap);
}


  function renderDriverStops(rows) {
    const html = rows.length
      ? rows.map((row, index) => {
          const stopNumber = row.stop_order || index + 1;

          let options = '<option value="" selected>Update status</option>';

          if (row.status === "Assigned" || row.status === "Issue") {
            options += `
              <option value="In Transit">Start delivery</option>
              <option value="Issue">Report issue</option>
            `;
          }

          if (row.status === "In Transit") {
            options += `
              <option value="Delivered">Mark delivered</option>
              <option value="Issue">Report issue</option>
            `;
          }

          const action = row.status === "Delivered"
            ? '<span class="status-badge status-Delivered">Completed</span>'
            : `
              <select class="driver-status-select"
                data-id="${row.id}"
                aria-label="Update ${escapeHtml(row.order_code)} status">
                ${options}
              </select>
            `;

          return `
            <article class="driver-stop">
              <span class="stop-number">${stopNumber}</span>

              <div class="stop-main">
                <h3>
                  ${escapeHtml(row.order_code)} ·
                  ${escapeHtml(row.customer_name)}
                </h3>

                <p>${escapeHtml(row.address)}</p>

                <div class="stop-meta">
                  <span>
                    <i class="fa-solid fa-weight-hanging"></i>
                    ${money(row.weight_kg)} kg
                  </span>

                  ${priorityBadge(row.priority)}
                  ${statusBadge(row.status)}
                </div>
              </div>

              <div class="stop-actions">${action}</div>
            </article>
          `;
        }).join("")
      : `
        <div class="empty-state">
          <i class="fa-solid fa-box-open"></i>
          <strong>No deliveries assigned yet</strong>
          <span>Your manager must assign a vehicle and optimize the delivery route.</span>
        </div>
      `;

    if ($("#driverStops")) {
      $("#driverStops").innerHTML = html;
    }

    if ($("#driverAllDeliveries")) {
      $("#driverAllDeliveries").innerHTML = html;
    }
  }

  async function updateDriverDelivery(id, status) {
    if (!status) return;

    try {
      const result = await api(`/api/driver/deliveries/${id}`, {
        method: "PATCH",
        body: JSON.stringify({ status })
      });

      notice(
        result.message || "Delivery status updated.",
        "success",
        "#driverNotice"
      );

      await loadDriverData();
    } catch (error) {
      notice(error.message, "error", "#driverNotice");
    }
  }

  // --------------------------------------------------
  // EVENT LISTENERS
  // --------------------------------------------------

  $$(".side-link[data-section]").forEach(button => {
    button.addEventListener("click", () => {
      switchSection(button.dataset.section);
    });
  });

  $$("[data-go-section]").forEach(button => {
    button.addEventListener("click", () => {
      switchSection(button.dataset.goSection);
    });
  });

  $("#mobileMenu")?.addEventListener("click", () => {
    $("#sidebar")?.classList.toggle("open");
  });

  $("#quickAddDelivery")?.addEventListener("click", () => {
    switchSection("deliveries");

    const form = $("#deliveryForm");

    if (form) {
      form.hidden = false;
      form.querySelector("input")?.focus();
    }
  });

  $("#showDeliveryForm")?.addEventListener("click", () => {
    const form = $("#deliveryForm");

    if (!form) return;

    form.hidden = !form.hidden;

    if (!form.hidden) {
      form.querySelector("input")?.focus();
    }
  });

  $("#cancelDeliveryForm")?.addEventListener("click", () => {
    $("#deliveryForm")?.reset();

    if ($("#deliveryForm")) {
      $("#deliveryForm").hidden = true;
    }

    editingDeliveryId = null;

    if ($("#deliverySubmitLabel")) {
      $("#deliverySubmitLabel").textContent = "Save delivery";
    }
  });

  $("#deliveryForm")?.addEventListener("submit", createDelivery);
  $("#vehicleForm")?.addEventListener("submit", createVehicle);
  $("#optimizeButton")?.addEventListener("click", optimize);

  $("#deliverySearch")?.addEventListener("input", () => {
    renderDeliveries(deliveriesCache);
  });

  $("#deliveriesTable")?.addEventListener("click", event => {
    const assignButton = event.target.closest(".assign-delivery");
    const deleteButton = event.target.closest(".delete-delivery");
    const editButton = event.target.closest(".edit-delivery");

    if (assignButton) {
      assignDelivery(assignButton.dataset.id, assignButton);
    } else if (deleteButton) {
      deleteDelivery(deleteButton.dataset.id);
    } else if (editButton) {
      startEditDelivery(editButton.dataset.id);
    }
  });

  $("#deliveriesTable")?.addEventListener("change", event => {
    if (event.target.matches(".manager-status-select")) {
      changeManagerStatus(
        event.target.dataset.id,
        event.target.value
      );
    }
  });

  $("#refreshFleet")?.addEventListener("click", loadFleet);

  $("#vehiclesTable")?.addEventListener("click", event => {
    const toggle = event.target.closest(".vehicle-toggle");
    const saveDriver = event.target.closest(".save-driver");
    const edit = event.target.closest(".edit-vehicle");
    const remove = event.target.closest(".delete-vehicle");

    if (toggle) {
      toggleVehicle(
        toggle.dataset.id,
        toggle.dataset.available === "1"
      );
    } else if (saveDriver) {
      saveVehicleDriver(saveDriver.dataset.id);
    } else if (edit) {
      editVehicle(edit.dataset.id);
    } else if (remove) {
      deleteVehicle(remove.dataset.id);
    }
  });

  $("#refreshDriver")?.addEventListener("click", loadDriverData);

  document.addEventListener("change", event => {
    if (event.target.matches(".driver-status-select")) {
      updateDriverDelivery(
        event.target.dataset.id,
        event.target.value
      );
    }
  });

  // --------------------------------------------------
  // STARTUP
  // --------------------------------------------------

  if (manager || driver) {
    initMaps();

    if (manager) {
      loadOverview();
      loadDeliveries();
      loadFleet();

      window.setInterval(() => {
        if (!document.hidden) {
          loadOverview();
          loadDeliveries();
          loadFleet();
        }
      }, 15000);
    }

    if (driver) {
      loadDriverData();

      window.setInterval(() => {
        if (!document.hidden) {
          loadDriverData();
        }
      }, 12000);
    }
  }
})();