/* Harborlight Canonical Pantry Workflows UI (PR-01 through PR-14)
 * Enhances the 5 primary views (Home, Households & Visits, Food & Donations,
 * Volunteers, Reports) with live canonical API panels, printable records,
 * and accessible plain-language controls.
 */
(function () {
  "use strict";

  function esc(val) {
    return String(val == null ? "" : val).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  async function apiJson(url, opts) {
    const o = Object.assign({ credentials: "same-origin" }, opts || {});
    const method = String(o.method || "GET").toUpperCase();
    if (["POST", "PUT", "PATCH", "DELETE"].indexOf(method) !== -1) {
      const h = Object.assign({}, o.headers || {});
      if (typeof window.__hlGetCsrfToken === "function") {
        const tok = window.__hlGetCsrfToken();
        if (tok && !h["X-CSRF-Token"]) h["X-CSRF-Token"] = tok;
      }
      o.headers = h;
    }
    const res = await fetch(url, o);
    const data = await res.json().catch(function () { return {}; });
    if (!res.ok) {
      throw new Error(data.detail || "Request failed (" + res.status + ")");
    }
    return data;
  }

  function currentView() {
    const h = (window.location.hash || "#home").replace(/^#\/?/, "").split("?")[0].trim().toLowerCase();
    return h || "home";
  }

  function ensureContainer(id) {
    const main = document.getElementById("content");
    if (!main) return null;
    let el = document.getElementById(id);
    if (!el) {
      el = document.createElement("section");
      el.id = id;
      el.className = "panel pantry-workflow-panel";
      el.setAttribute("aria-live", "polite");
      main.appendChild(el);
    }
    return el;
  }

  async function renderHomePriorities() {
    const box = ensureContainer("pantry-director-home-panel");
    if (!box) return;
    box.innerHTML = '<div class="panel-head"><h2>Today\'s Priorities (Live Ledger)</h2><span class="muted">Loading…</span></div>';
    try {
      const data = await apiJson("/api/pantry/director-home");
      const sys = data.system_status || {};
      const ps = data.pantry_status || {};
      const priorities = data.priorities || [];
      const listHtml = priorities.length
        ? '<ul class="pantry-priority-list">' + priorities.map(function (p) {
            return '<li class="pantry-priority-item pantry-sev-' + esc(p.severity) + '"><span>' + esc(p.title) + '</span><a class="secondary" href="#' + esc(p.target_view) + '">' + esc(p.action_label) + '</a></li>';
          }).join("") + "</ul>"
        : '<p class="muted">No urgent food-safety, donation, or low-stock blockers right now.</p>';
      box.innerHTML =
        '<div class="panel-head"><h2>Today\'s Priorities (Live Ledger)</h2>' +
        '<span class="muted">' + esc(sys.label || "Connected") + " · " + esc(ps.label || "") + "</span></div>" +
        listHtml;
    } catch (err) {
      box.innerHTML = '<div class="panel-head"><h2>Today\'s Priorities</h2><span class="muted">Status unavailable (' + esc(err.message) + ")</span></div>";
    }
  }

  async function renderGuidedCheckin() {
    const box = ensureContainer("pantry-guided-checkin-panel");
    if (!box) return;
    box.innerHTML =
      '<div class="panel-head"><h2>Guided Household Check-In &amp; Distribution</h2><span class="muted">One-step visit + canonical stock deduction</span></div>' +
      '<div class="pantry-form-grid">' +
      '  <div><label for="pantry-hh-search">1. Find existing household</label><input id="pantry-hh-search" type="search" placeholder="Type name or code…"><select id="pantry-hh-select" aria-label="Select household"></select></div>' +
      '  <div><label for="pantry-item-select">2. Select food item</label><select id="pantry-item-select" aria-label="Select food item"></select></div>' +
      '  <div><label for="pantry-qty-input">3. Quantity provided</label><input id="pantry-qty-input" type="number" min="1" value="1"></div>' +
      '  <div class="pantry-form-actions"><button type="button" id="pantry-confirm-dist-btn">Confirm Visit &amp; Distribution</button></div>' +
      "</div>" +
      '<div id="pantry-dist-feedback" class="muted" role="status" aria-live="polite"></div>';

    const hhSelect = document.getElementById("pantry-hh-select");
    const itemSelect = document.getElementById("pantry-item-select");
    const feedback = document.getElementById("pantry-dist-feedback");

    async function loadHouseholds(q) {
      try {
        const res = await apiJson("/api/pantry/households/search?q=" + encodeURIComponent(q || ""));
        const rows = res.households || [];
        hhSelect.innerHTML = rows.length
          ? rows.map(function (h) { return '<option value="' + esc(h.id) + '">' + esc(h.primary_name) + " (" + esc(h.household_code) + ", size " + esc(h.household_size) + ")</option>"; }).join("")
          : '<option value="">No households found — register above first</option>';
      } catch (_e) {
        hhSelect.innerHTML = '<option value="">Unable to load households</option>';
      }
    }

    async function loadItems() {
      try {
        const res = await apiJson("/api/food-inventory/items");
        const rows = (res.items || []).filter(function (i) { return (i.available_quantity || 0) > 0; });
        itemSelect.innerHTML = rows.length
          ? rows.map(function (i) { return '<option value="' + esc(i.id) + '">' + esc(i.name) + " (" + esc(i.available_quantity) + " " + esc(i.unit) + " available)</option>"; }).join("")
          : '<option value="">No available food items in canonical ledger</option>';
      } catch (_e) {
        itemSelect.innerHTML = '<option value="">Unable to load inventory</option>';
      }
    }

    document.getElementById("pantry-hh-search").addEventListener("input", function (e) {
      loadHouseholds(e.target.value);
    });
    document.getElementById("pantry-confirm-dist-btn").addEventListener("click", async function () {
      const hhId = parseInt(hhSelect.value, 10);
      const itemId = parseInt(itemSelect.value, 10);
      const qty = parseInt(document.getElementById("pantry-qty-input").value, 10) || 1;
      if (!hhId || !itemId) {
        feedback.textContent = "Please select both a household and an available food item.";
        return;
      }
      feedback.textContent = "Saving visit and updating canonical inventory…";
      try {
        const res = await apiJson("/api/pantry/checkin-distribution", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            household_id: hhId,
            visit_mode: "walk_in",
            idempotency_key: "ui-" + hhId + "-" + itemId + "-" + Date.now(),
            items: [{ item_id: itemId, quantity_requested: qty, quantity_provided: qty }],
          }),
        });
        feedback.textContent = "Saved! Visit #" + res.visit_id + " completed and inventory updated once.";
        loadItems();
      } catch (err) {
        feedback.textContent = "Could not complete distribution: " + err.message;
      }
    });

    loadHouseholds("");
    loadItems();
  }

  async function renderFoodSafetyAndRestock() {
    // Removed redundant Food Safety & Restock Watch panel; Inventory uses guided Expiring Soon tab.
    document.getElementById("pantry-safety-restock-panel")?.remove();
    return;
  }

  async function _legacyRenderFoodSafetyAndRestock() {
    const box = ensureContainer("pantry-safety-restock-panel");
    if (!box) return;
    box.innerHTML = '<div class="panel-head"><h2>Food Safety, Needs Attention &amp; Restock Watch</h2><span class="muted">Loading…</span></div>';
    try {
      const [attn, restock] = await Promise.all([
        apiJson("/api/food-inventory/needs-attention"),
        apiJson("/api/food-inventory/restock-watch"),
      ]);
      const restockItems = restock.items || [];
      const restockHtml = restockItems.length
        ? '<table class="pantry-table"><thead><tr><th>Item</th><th>Available</th><th>Target</th><th>Suggested Request</th></tr></thead><tbody>' +
          restockItems.map(function (i) {
            return "<tr><td>" + esc(i.name) + "</td><td>" + esc(i.available_quantity) + " " + esc(i.unit) + "</td><td>" + esc(i.minimum_target) + "</td><td><strong>" + esc(i.suggested_quantity) + " " + esc(i.unit) + "</strong></td></tr>";
          }).join("") + "</tbody></table>"
        : '<p class="muted">All tracked items are currently above minimum stock targets.</p>';

      box.innerHTML =
        '<div class="panel-head"><h2>Food Safety, Needs Attention &amp; Restock Watch</h2>' +
        '<button type="button" class="secondary no-print" id="pantry-print-needs-btn">Print Most Needed Items</button></div>' +
        '<div class="pantry-badges">' +
        '  <span class="pantry-badge">Expired: ' + esc((attn.expired || []).length) + "</span>" +
        '  <span class="pantry-badge">Near Expiry (7d): ' + esc((attn.near_expiry || []).length) + "</span>" +
        '  <span class="pantry-badge">Quarantined: ' + esc((attn.quarantined || []).length) + "</span>" +
        '  <span class="pantry-badge">Recalled: ' + esc((attn.recalled || []).length) + "</span>" +
        '  <span class="pantry-badge">Low Stock: ' + esc((attn.low_stock || []).length) + "</span>" +
        "</div>" +
        restockHtml;

      document.getElementById("pantry-print-needs-btn").addEventListener("click", function () {
        window.print();
      });
    } catch (err) {
      box.innerHTML = '<div class="panel-head"><h2>Food Safety &amp; Restock Watch</h2><span class="muted">Unavailable (' + esc(err.message) + ")</span></div>";
    }
  }

  async function renderVolunteerTasks() {
    document.getElementById("pantry-volunteer-tasks-panel")?.remove();
    return;
  }

  async function _legacyRenderVolunteerTasks() {
    const box = ensureContainer("pantry-volunteer-tasks-panel");
    if (!box) return;
    box.innerHTML = '<div class="panel-head"><h2>Today\'s Volunteer Task Checklist</h2><span class="muted">Loading…</span></div>';
    async function refresh() {
      try {
        const data = await apiJson("/api/pantry/volunteers/today");
        const tasks = data.tasks || [];
        const rows = tasks.length
          ? '<ul class="pantry-priority-list">' + tasks.map(function (t) {
              return '<li class="pantry-priority-item"><span><strong>' + esc(t.title) + "</strong>" +
                (t.assigned_to ? " · " + esc(t.assigned_to) : "") + " (" + esc(t.status) + ")</span>" +
                '<button type="button" class="secondary pantry-task-toggle" data-id="' + esc(t.id) + '" data-next="' + (t.status === "completed" ? "pending" : "completed") + '">' +
                (t.status === "completed" ? "Reopen" : "Mark Complete") + "</button></li>";
            }).join("") + "</ul>"
          : '<p class="muted">No volunteer tasks listed for today yet.</p>';
        box.innerHTML =
          '<div class="panel-head"><h2>Today\'s Volunteer Task Checklist</h2><span class="muted">' + esc(data.date) + "</span></div>" +
          '<div class="pantry-form-grid no-print">' +
          '  <input id="pantry-task-title" type="text" placeholder="Add a daily task (e.g., Sort produce donations)…">' +
          '  <input id="pantry-task-assignee" type="text" placeholder="Volunteer name (optional)…">' +
          '  <button type="button" id="pantry-add-task-btn">Add Task</button>' +
          "</div>" +
          rows;
        document.getElementById("pantry-add-task-btn").addEventListener("click", async function () {
          const titleInput = document.getElementById("pantry-task-title");
          const title = titleInput.value.trim();
          const assignee = document.getElementById("pantry-task-assignee").value.trim();
          if (!title) {
            titleInput.focus();
            const toastEl = document.getElementById("toast");
            if (toastEl) {
              toastEl.textContent = "Type a daily task first, then tap Add Task.";
              toastEl.className = "toast show";
              setTimeout(() => { toastEl.className = ""; }, 2800);
            }
            return;
          }
          await apiJson("/api/pantry/volunteers/tasks", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: title, assigned_to: assignee }),
          });
          refresh();
        });
        box.querySelectorAll(".pantry-task-toggle").forEach(function (btn) {
          btn.addEventListener("click", async function () {
            await apiJson("/api/pantry/volunteers/tasks/" + btn.getAttribute("data-id"), {
              method: "PATCH",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ status: btn.getAttribute("data-next"), issue_note: "" }),
            });
            refresh();
          });
        });
      } catch (err) {
        box.innerHTML = '<div class="panel-head"><h2>Today\'s Volunteer Task Checklist</h2><span class="muted">Unavailable (' + esc(err.message) + ")</span></div>";
      }
    }
    refresh();
  }

  async function renderReportsSummaryAndCloseout() {
    const box = ensureContainer("pantry-reconciled-report-panel");
    if (!box) return;
    box.innerHTML = '<div class="panel-head"><h2>Reconciled Daily Summary &amp; Closeout</h2><span class="muted">Loading…</span></div>';
    try {
      const data = await apiJson("/api/pantry/reports/daily-summary");
      const s = data.summary || {};
      const dr = data.date_range || {};
      box.innerHTML =
        '<div class="panel-head"><h2>Reconciled Daily Summary &amp; Closeout</h2>' +
        '<div class="no-print" style="display:flex;gap:8px;"><button type="button" class="secondary" id="pantry-closeout-btn">Record End-of-Day Closeout</button><button type="button" id="pantry-print-report-btn">Print Report</button></div></div>' +
        '<p class="muted">Date range: ' + esc(dr.start_date) + " to " + esc(dr.end_date) + " · Generated: " + esc(data.generated_at) + " · Reconciled to canonical ledger</p>" +
        '<div class="pantry-badges">' +
        '  <span class="pantry-badge">Visits: ' + esc(s.household_visits || 0) + "</span>" +
        '  <span class="pantry-badge">Unique Households: ' + esc(s.unique_households_served || 0) + "</span>" +
        '  <span class="pantry-badge">Units Received: ' + esc(s.units_received || 0) + "</span>" +
        '  <span class="pantry-badge">Units Distributed: ' + esc(s.units_distributed || 0) + "</span>" +
        '  <span class="pantry-badge">Donations Posted: ' + esc(s.donations_posted || 0) + "</span>" +
        "</div>" +
        '<div id="pantry-closeout-status" class="muted" role="status" aria-live="polite"></div>';

      document.getElementById("pantry-print-report-btn").addEventListener("click", function () {
        window.print();
      });
      document.getElementById("pantry-closeout-btn").addEventListener("click", async function () {
        const statusEl = document.getElementById("pantry-closeout-status");
        try {
          const res = await apiJson("/api/pantry/distributions/closeout", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ prepared_units: s.units_distributed || 0, notes: "Closed via Director Reports" }),
          });
          statusEl.textContent = res.already_closed
            ? "Today's distribution was already closed out (no duplicate stock deduction)."
            : "End-of-day closeout recorded cleanly (0 duplicate stock deductions).";
        } catch (err) {
          statusEl.textContent = "Closeout error: " + err.message;
        }
      });
    } catch (err) {
      box.innerHTML = '<div class="panel-head"><h2>Reconciled Daily Summary</h2><span class="muted">Unavailable (' + esc(err.message) + ")</span></div>";
    }
  }

  let _lastRenderedKey = "";
  function enhanceActiveView() {
    const main = document.getElementById("content");
    if (!main || main.querySelector(".loading")) return;
    const v = currentView();
    const key = v + ":" + main.children.length;
    if (key === _lastRenderedKey && main.querySelector(".pantry-workflow-panel")) return;
    _lastRenderedKey = key;
    if (v === "home") return;
    else if (v === "distribution") renderGuidedCheckin();
    else if (v === "inventory") renderFoodSafetyAndRestock();
    else if (v === "volunteers") renderVolunteerTasks();
    else if (v === "reports") renderReportsSummaryAndCloseout();
  }

  function boot() {
    const main = document.getElementById("content");
    if (main) {
      const obs = new MutationObserver(function () { enhanceActiveView(); });
      obs.observe(main, { childList: true });
    }
    window.addEventListener("hashchange", function () {
      _lastRenderedKey = "";
      setTimeout(enhanceActiveView, 150);
    });
    setTimeout(enhanceActiveView, 400);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
