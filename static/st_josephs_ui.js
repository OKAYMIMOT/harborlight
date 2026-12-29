/* St. Joseph's Food Pantry — Browser UI Workflows (PR-21 & PR-22)
 * Wires all /api/st-josephs/* endpoints into the Harborlight workspace
 * using the existing modal, toast, and card design system.
 */
(function () {
  "use strict";

  const API = "/api/st-josephs";

  async function sjFetch(path, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    const isMutation = ["POST", "PUT", "PATCH", "DELETE"].includes(method);
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    if (isMutation && typeof window.__hlGetCsrfToken === "function") {
      const tok = window.__hlGetCsrfToken();
      if (tok && !headers["X-CSRF-Token"]) headers["X-CSRF-Token"] = tok;
    }
    const idemKey = isMutation && method !== "DELETE"
      ? (headers["Idempotency-Key"] || ("sj-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10)))
      : null;
    if (idemKey) headers["Idempotency-Key"] = idemKey;
    const fullApiPath = "/st-josephs" + path;
    try {
      const res = await fetch(`${API}${path}`, Object.assign({ credentials: "same-origin" }, options, { headers }));
      const data = await res.json().catch(() => ({}));
      if (res.status === 403 && !options._csrfRetried && String(data.detail || "").toLowerCase().includes("csrf") && typeof window.__hlRefreshCsrfToken === "function") {
        const fresh = await window.__hlRefreshCsrfToken();
        if (fresh) {
          return sjFetch(path, Object.assign({}, options, { _csrfRetried: true, headers: Object.assign({}, options.headers || {}, { "X-CSRF-Token": fresh }) }));
        }
      }
      if (!res.ok) {
        throw new Error(data.detail || `Request failed (${res.status})`);
      }
      if (method === "GET") window.HarborlightOffline?.cacheRead?.(fullApiPath, data);
      return data;
    } catch (err) {
      const transient = err instanceof TypeError || /network|failed to fetch|timeout/i.test(String(err?.message || ""));
      if (transient && method === "GET") {
        const cached = window.HarborlightOffline?.getCachedRead?.(fullApiPath);
        if (cached !== null && cached !== undefined) return cached;
      }
      if (transient && isMutation && window.HarborlightOffline && idemKey) {
        window.HarborlightOffline.enqueue(fullApiPath, method, options.body || "{}", idemKey);
        return { ok: true, queued_offline: true };
      }
      throw err;
    }
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.className = "toast show";
    clearTimeout(el._sjTimer);
    el._sjTimer = setTimeout(() => { el.className = ""; }, 3800);
  }

  function openModal(title, html) {
    const modal = document.getElementById("modal");
    const body = document.getElementById("modal-content");
    if (!modal || !body) return;
    body.innerHTML = `<h2 id="modal-title" style="margin-top:0">${title}</h2>${html}`;
    if (typeof modal.showModal === "function" && !modal.open) {
      modal.showModal();
    }
  }

  function closeModal() {
    const modal = document.getElementById("modal");
    if (modal && modal.open) modal.close();
  }

  async function openStJosephsHub() {
    let home = { priorities: { donations_awaiting_inspection: 0, food_expiring_soon: 0, deliveries_waiting_assignment: 0, todays_visits: 0 } };
    let needs = { needs: [] };
    try {
      home = await sjFetch("/home");
      needs = await sjFetch("/needs");
    } catch (_) {
      // Render hub even if offline/restricted
    }

    const p = home.priorities || {};
    const pantryTitle = window.__hlPantryName || "Food Pantry";
    const html = `
      <div style="display:grid;gap:16px">
        <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:10px">
          <div class="card" style="padding:12px 14px"><div style="font-size:1.4rem;font-weight:800;color:var(--pine)">${p.todays_visits ?? 0}</div><div class="muted" style="font-size:13px">Today's Visits</div></div>
          <div class="card" style="padding:12px 14px"><div style="font-size:1.4rem;font-weight:800;color:var(--pine)">${p.deliveries_waiting_assignment ?? 0}</div><div class="muted" style="font-size:13px">Deliveries Waiting</div></div>
        </div>
        <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:10px">
          <button type="button" id="sj-btn-household" style="min-height:48px">New Household</button>
          <button type="button" id="sj-btn-receive" class="secondary" style="min-height:48px">Receive Food</button>
          <button type="button" id="sj-btn-expense" class="secondary" style="min-height:48px">Record Expense</button>
          <button type="button" id="sj-btn-delivery" class="secondary" style="min-height:48px">Schedule Delivery</button>
        </div>
        <details style="border-top:1px solid var(--border);padding-top:12px">
          <summary class="hl-disclosure"><span class="hl-disclosure-title">More tools &amp; printable forms</span><span class="hl-disclosure-action" aria-hidden="true"><span class="hl-disclosure-closed">Open</span><span class="hl-disclosure-open">Close</span><span class="hl-disclosure-chevron"></span></span></summary>
          <div style="display:grid;grid-template-columns:repeat(2,1fr);gap:8px;margin-top:10px">
            <button type="button" id="sj-btn-neighbor" class="secondary">Neighbor Pickup</button>
            <button type="button" id="sj-btn-bags" class="secondary">General Bags Batch</button>
            <button type="button" id="sj-btn-contact" class="secondary">Org Contact</button>
            <button type="button" id="sj-btn-report" class="secondary">Reconciled Report</button>
            <button type="button" id="sj-btn-lots" class="secondary">Food Safety Lots</button>
            <button type="button" id="sj-btn-eod" class="secondary">End-of-Day Closeout</button>
            <button type="button" id="sj-btn-exp-approvals" class="secondary">Expense Approvals</button>
            <button type="button" id="sj-btn-safeguards" class="secondary">Safeguards &amp; AI</button>
            <button type="button" id="sj-btn-print-needs" class="secondary">Print Needs List</button>
            <button type="button" id="sj-btn-print-proxy" class="secondary">Print Proxy Form</button>
          </div>
        </details>
      </div>
    `;
    openModal(pantryTitle + " — Quick Actions", html);

    document.getElementById("sj-btn-household")?.addEventListener("click", openHouseholdForm);
    document.getElementById("sj-btn-neighbor")?.addEventListener("click", openNeighborPickupForm);
    document.getElementById("sj-btn-delivery")?.addEventListener("click", openDeliveryForm);
    document.getElementById("sj-btn-receive")?.addEventListener("click", openReceiveFoodForm);
    document.getElementById("sj-btn-bags")?.addEventListener("click", openBagsForm);
    document.getElementById("sj-btn-expense")?.addEventListener("click", openExpenseForm);
    document.getElementById("sj-btn-contact")?.addEventListener("click", openContactForm);
    document.getElementById("sj-btn-report")?.addEventListener("click", openReconciledReport);
    document.getElementById("sj-btn-lots")?.addEventListener("click", openFoodSafetyLotsModal);
    document.getElementById("sj-btn-eod")?.addEventListener("click", openEodCloseoutModal);
    document.getElementById("sj-btn-exp-approvals")?.addEventListener("click", openExpenseChangeApprovalModal);
    document.getElementById("sj-btn-safeguards")?.addEventListener("click", openSafeguardsSettingsModal);
    document.getElementById("sj-btn-print-needs")?.addEventListener("click", () => printNeedsList(needs.needs || []));
    document.getElementById("sj-btn-print-proxy")?.addEventListener("click", printNeighborProxyForm);
  }

  function openHouseholdForm() {
    openModal(
      "New Household Intake (County & ZIP)",
      `<form id="sj-hh-form" style="display:grid;gap:8px">
        <label>Primary Contact <input name="primary_contact" required></label>
        <label>County <input name="county" value="San Bernardino" required></label>
        <label>ZIP Code <input name="zip_code" placeholder="92315" required></label>
        <label>Household Size <input name="household_size" type="number" min="1" value="1" required></label>
        <label>Notes <input name="notes"></label>
        <div style="display:flex;gap:8px"><button type="submit">Save Household</button><button type="button" class="secondary" id="sj-back">Back</button></div>
      </form>`
    );
    document.getElementById("sj-back")?.addEventListener("click", openStJosephsHub);
    document.getElementById("sj-hh-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await sjFetch("/households", {
          method: "POST",
          body: JSON.stringify({
            primary_contact: fd.get("primary_contact"),
            county: fd.get("county"),
            zip_code: fd.get("zip_code"),
            household_size: Number(fd.get("household_size")),
            notes: fd.get("notes") || "",
          }),
        });
        showToast(`Saved household #${res.id} (${res.zip_code})`);
        closeModal();
        if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  async function openNeighborPickupForm() {
    let sjHouseholds = [];
    try {
      const res = await sjFetch("/households/search?q=");
      sjHouseholds = Array.isArray(res?.households) ? res.households : [];
    } catch (_) {}
    const hhOptions = sjHouseholds.map((h) =>
      `<option value="${h.id}">${(h.full_name || "Household #" + h.id).replace(/</g, "&lt;")} (Household of ${h.household_size || 1})</option>`
    ).join("");
    const hhFieldHtml = sjHouseholds.length
      ? `<label>Select Household
          <select name="household_id" required>
            <option value="">Choose a homebound household…</option>
            ${hhOptions}
          </select>
        </label>`
      : `<label>Household ID <input name="household_id" type="number" min="1" required></label>`;
    openModal(
      "Authorized Neighbor Pickup",
      `<form id="sj-np-form" style="display:grid;gap:10px">
        ${hhFieldHtml}
        <label>Authorized Helper / Proxy Name <input name="representative_name" placeholder="Name of friend, family member, or neighbor picking up" required></label>
        <label>Authorization Details <input name="authorization_details" placeholder="Signed proxy form or phone confirmation"></label>
        <label>Bags Provided <input name="package_quantity" type="number" min="1" value="1" required></label>
        <p class="muted" style="margin:0;font-size:14px">Note: The helper picking up is never counted as a food recipient — only the homebound household is counted.</p>
        <div style="display:flex;gap:8px"><button type="submit">Verify &amp; Record Pickup</button><button type="button" class="secondary" id="sj-back">Back</button></div>
      </form>`
    );
    document.getElementById("sj-back")?.addEventListener("click", openStJosephsHub);
    document.getElementById("sj-np-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const auth = await sjFetch("/neighbor-authorizations", {
          method: "POST",
          body: JSON.stringify({
            household_id: Number(fd.get("household_id")),
            representative_name: fd.get("representative_name"),
            authorization_details: fd.get("authorization_details") || "",
          }),
        });
        if (auth?.queued_offline) {
          showToast("Offline — neighbor pickup saved locally and will sync when signal returns.");
          closeModal();
          return;
        }
        const pickup = await sjFetch("/neighbor-pickups", {
          method: "POST",
          body: JSON.stringify({
            authorization_id: auth.id,
            package_quantity: Number(fd.get("package_quantity")),
          }),
        });
        showToast(pickup?.queued_offline ? "Offline — neighbor pickup queued for sync." : `Recorded neighbor pickup (Visit #${pickup.visit_id})`);
        closeModal();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  async function openDeliveryForm() {
    let households = [];
    let people = [];
    try {
      const getJson = window.__hlCachedGet || ((p) => fetch("/api" + p, { credentials: "same-origin" }).then((r) => (r.ok ? r.json() : [])));
      const [hRes, pRes] = await Promise.all([
        getJson("/requests").catch(() => []),
        getJson("/people").catch(() => []),
      ]);
      households = Array.isArray(hRes) ? hRes : [];
      people = Array.isArray(pRes) ? pRes : [];
    } catch (_) {}
    const hhOpts = ['<option value="0">Any / Address Only</option>'].concat(
      (households || []).map((h) => `<option value="${h.id}">${h.name} (Family of ${h.household || 1})</option>`)
    ).join("");
    const vols = (people || []).filter((p) => p.status === "Active" && String(p.role || "").toLowerCase() !== "client");
    vols.sort((a, b) => {
      const am = /driver|deliver/i.test(`${a.role} ${a.skills}`) ? 0 : 1;
      const bm = /driver|deliver/i.test(`${b.role} ${b.skills}`) ? 0 : 1;
      return am - bm || String(a.name || "").localeCompare(String(b.name || ""));
    });
    const driverOpts = ['<option value="">Assign later</option>'].concat(
      vols.map((v) => {
        const rec = /driver|deliver/i.test(`${v.role} ${v.skills}`) ? "★ Recommended — " : "";
        const val = v.email || v.name;
        return `<option value="${val}">${rec}${v.name} (${v.role})</option>`;
      })
    ).join("");
    openModal(
      "Assign Home Delivery",
      `<form id="sj-del-form" style="display:grid;gap:12px">
        <label>Household (optional) <select name="household_id">${hhOpts}</select></label>
        <label>Delivery Address <input name="delivery_address" required placeholder="e.g., 412 Main St, Apt 2"></label>
        <label>Drop-off Note (optional) <input name="delivery_instructions" placeholder="e.g., Leave on front porch"></label>
        <label>Choose Volunteer Driver (Recommended first) <select name="assigned_volunteer">${driverOpts}</select></label>
        <label>How many General Household Bags? <input name="package_quantity" type="number" min="1" value="1" required></label>
        <div style="display:flex;gap:10px;margin-top:6px"><button type="submit" style="min-height:50px">Save Delivery</button><button type="button" class="secondary" id="sj-cancel-del" style="min-height:50px">Cancel</button></div>
      </form>`
    );
    document.getElementById("sj-cancel-del")?.addEventListener("click", closeModal);
    document.getElementById("sj-del-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await sjFetch("/deliveries", {
          method: "POST",
          body: JSON.stringify({
            household_id: Number(fd.get("household_id") || 0),
            delivery_address: fd.get("delivery_address"),
            delivery_instructions: fd.get("delivery_instructions") || "",
            assigned_volunteer: fd.get("assigned_volunteer") || "",
            package_quantity: Number(fd.get("package_quantity") || 1),
          }),
        });
        showToast(`Saved delivery #${res.id}!`);
        closeModal();
        if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  function openReceiveFoodForm() {
    openModal(
      "Receive Donated or Purchased Food",
      `<form id="sj-inv-form" style="display:grid;gap:10px">
        <div style="display:flex;gap:8px;align-items:flex-end;flex-wrap:wrap">
          <label style="flex:1;min-width:180px">Barcode (optional)<input id="sj-barcode-input" placeholder="e.g., 0049000006346" autocomplete="off"></label>
          <button type="button" class="secondary" id="sj-barcode-lookup-btn" style="min-height:44px">Lookup Barcode</button>
        </div>
        <div id="sj-barcode-status" class="muted" style="font-size:13px" aria-live="polite"></div>
        <label>Source <select name="source_type"><option value="donated">Donated</option><option value="purchased">Purchased</option><option value="other">Other</option></select></label>
        <label>Donor or Vendor <input name="donor_or_vendor" required></label>
        <label>Item Name <input name="item_name" required></label>
        <label>Quantity <input name="quantity" type="number" min="1" step="0.5" value="10" required></label>
        <label>Use-By / Expiration Date <input name="use_by_date" type="date"></label>
        <label>Best-By Date <input name="best_by_date" type="date"></label>
        <label>Inspection Status <select name="inspection_status"><option value="accepted">Accepted</option><option value="pending">Pending</option><option value="quarantined">Quarantined</option></select></label>
        <div style="display:flex;gap:8px"><button type="submit">Post to Inventory</button><button type="button" class="secondary" id="sj-back">Back</button></div>
      </form>`
    );
    const runBarcodeLookup = async (code) => {
      const clean = String(code || "").trim();
      const st = document.getElementById("sj-barcode-status");
      if (!clean) { if (st) st.textContent = "Enter a barcode number first."; return; }
      if (st) st.textContent = "Looking up barcode…";
      try {
        const res = await sjFetch("/barcode/" + encodeURIComponent(clean));
        const form = document.getElementById("sj-inv-form");
        if (res.found && res.item_name && form?.item_name) {
          form.item_name.value = res.item_name;
          if (st) st.textContent = `Found: ${res.item_name} (${res.source}).`;
        } else {
          if (st) st.textContent = `Barcode ${clean} not in catalog yet — enter item name below.`;
        }
      } catch (err) {
        if (st) st.textContent = err.message;
      }
    };
    document.getElementById("sj-barcode-lookup-btn")?.addEventListener("click", () => {
      runBarcodeLookup(document.getElementById("sj-barcode-input")?.value);
    });
    document.getElementById("sj-back")?.addEventListener("click", openStJosephsHub);
    document.getElementById("sj-inv-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await sjFetch("/inventory/receive", {
          method: "POST",
          body: JSON.stringify({
            source_type: fd.get("source_type"),
            donor_or_vendor: fd.get("donor_or_vendor"),
            item_name: fd.get("item_name"),
            quantity: Number(fd.get("quantity")),
            use_by_date: fd.get("use_by_date") || "",
            best_by_date: fd.get("best_by_date") || "",
            inspection_status: fd.get("inspection_status"),
          }),
        });
        showToast(`Received lot #${res.id} (${res.item_name}) and updated Inventory!`);
        closeModal();
        if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  async function openBagsForm() {
    openModal(
      "Build Weekly General Household Bag",
      `<div class="ui-state state-loading">Loading pantry inventory &amp; weekly bag recipe…</div>`
    );
    try {
      const getJson = window.__hlCachedGet || ((p) => fetch("/api" + p, { credentials: "same-origin" }).then((r) => (r.ok ? r.json() : [])));
      const [plansRes, invRes] = await Promise.all([
        getJson("/st-josephs/rotating-bag-plans").catch(() => ({ plans: [] })),
        getJson("/inventory").catch(() => []),
      ]);
      const plans = Array.isArray(plansRes?.plans) ? plansRes.plans : [];
      const activeWeek = Number(plansRes?.active_week || 1);
      const inventoryItems = (Array.isArray(invRes) ? invRes : [])
        .filter((it) => String(it.name || "").toLowerCase() !== "standard household bag");

      let selectedWeek = activeWeek;
      let currentItems = [];

      function loadWeekItems(wk) {
        const plan = plans.find((p) => Number(p.week_number) === Number(wk));
        const raw = plan ? (plan.items || []) : [];
        currentItems = raw.map((it) => ({
          item_name: String(it.item_name || "").trim(),
          quantity: Math.max(1, Number(it.quantity || 1)),
          unit: String(it.unit || "units").trim() || "units",
        })).filter((it) => it.item_name);
      }

      loadWeekItems(selectedWeek);

      function renderBagBuilder() {
        const invOptions = inventoryItems.map((it) => {
          const qty = Number(it.available_quantity ?? it.quantity ?? 0);
          const unit = it.unit || "units";
          return `<option value="${esc(it.name)}" data-unit="${esc(unit)}">${esc(it.name)} (${qty} ${esc(unit)} in stock)</option>`;
        }).join("");

        const rowsHtml = currentItems.length
          ? currentItems.map((it, idx) => {
              const match = inventoryItems.find((x) => String(x.name || "").toLowerCase() === it.item_name.toLowerCase());
              const stockNote = match
                ? `<span class="muted" style="font-size:13px"> · ${Number(match.available_quantity ?? match.quantity ?? 0)} ${esc(match.unit || it.unit)} in stock</span>`
                : `<span class="muted" style="font-size:13px"> · Custom item</span>`;
              return `<div class="simple-row-card" style="padding:10px 12px;margin-bottom:8px;display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap">
                <div style="flex:1;min-width:160px">
                  <strong>${esc(it.item_name)}</strong>${stockNote}
                </div>
                <div style="display:flex;align-items:center;gap:8px">
                  <label style="display:inline-flex;flex-direction:row;align-items:center;gap:8px;margin:0;font-weight:600;font-size:15px;white-space:nowrap">
                    Qty/bag
                    <input type="number" min="1" max="50" value="${it.quantity}" data-bag-qty="${idx}" style="width:78px;min-height:48px;height:48px;padding:6px 10px">
                  </label>
                  <button type="button" class="danger" data-bag-remove="${idx}" style="min-height:48px;height:48px;padding:6px 14px">Remove</button>
                </div>
              </div>`;
            }).join("")
          : `<div class="ui-state state-empty">No items in this week's bag yet. Pick an item below and tap <strong>+ Add to Bag</strong>.</div>`;

        const weekTabs = [1, 2, 3, 4].map((wk) => {
          const isCur = wk === selectedWeek;
          const isNow = wk === activeWeek;
          const pObj = plans.find((p) => Number(p.week_number) === wk);
          const wkQty = Number(pObj?.bags_on_hand || 0);
          return `<button type="button" class="${isCur ? "" : "secondary"}" data-bag-wk="${wk}" style="min-height:44px;padding:8px 14px">Week ${wk}${isNow ? " · Active" : ""} (${wkQty})</button>`;
        }).join("");

        const curPlanObj = plans.find((p) => Number(p.week_number) === selectedWeek);
        const curWeekQty = Number(curPlanObj?.bags_on_hand || 0);

        openModal(
          "Build Weekly General Household Bag",
          `<div style="display:grid;gap:14px">
            <p class="muted" style="margin:0">Choose the exact items and quantities inside this week's General Household Bag. Whenever a bag is given out at intake, Harborlight automatically deducts each item from pantry inventory.</p>
            <div style="display:flex;gap:8px;flex-wrap:wrap">${weekTabs}</div>
            <div style="display:flex;align-items:center;justify-content:space-between;background:#f4f8f6;border:1px solid rgba(22,66,54,.16);border-radius:10px;padding:10px 14px">
              <span style="font-weight:600;color:#11221d">Week ${selectedWeek} General Bags On Hand</span>
              <strong style="font-size:1.25rem;color:#164236">${curWeekQty} ${curWeekQty === 1 ? "bag" : "bags"}</strong>
            </div>
            <div>
              <strong style="display:block;margin-bottom:8px">Items in Week ${selectedWeek} Bag (${currentItems.length})</strong>
              <div id="sj-bag-items-list">${rowsHtml}</div>
            </div>
            <div style="background:#f4f8f6;border:1.5px solid #cbd9d2;border-radius:12px;padding:12px;display:grid;gap:10px">
              <strong>Add Item from Pantry Inventory</strong>
              <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">
                <label style="flex:1 1 260px;min-width:220px;margin:0">Pantry Item
                  <select id="sj-bag-add-select" style="min-height:48px;height:48px">
                    <option value="">Choose an item from inventory…</option>
                    ${invOptions}
                  </select>
                </label>
                <label style="flex:0 0 96px;margin:0">Qty / Bag
                  <input id="sj-bag-add-qty" type="number" min="1" max="50" value="1" style="min-height:48px;height:48px">
                </label>
                <button type="button" id="sj-bag-add-btn" class="secondary" style="min-height:48px;height:48px">+ Add to Bag</button>
              </div>
            </div>
            <div style="display:flex;gap:10px;flex-wrap:wrap">
              <button type="button" id="sj-bag-save-recipe" style="min-height:48px">Save Week ${selectedWeek} Bag Recipe</button>
            </div>
            <hr style="border:none;border-top:1px solid var(--border);margin:4px 0">
            <form id="sj-bags-pack-form" style="display:grid;gap:10px">
              <strong>Pre-Pack Bags Now (Optional)</strong>
              <p class="muted" style="margin:0;font-size:13.5px">If volunteers already packed bags ahead of time, enter how many below to deduct those items from shelves now.</p>
              <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end">
                <label style="flex:1 1 180px;min-width:150px;margin:0">Number of Bags Packed
                  <input id="sj-pack-count" name="bag_count" type="number" min="1" max="500" value="10" required style="min-height:48px;height:48px">
                </label>
                <button type="submit" class="secondary" style="min-height:48px;height:48px">Pack Bags &amp; Deduct Inventory</button>
              </div>
            </form>
            <div id="sj-bag-feedback" aria-live="polite"></div>
          </div>`
        );

        document.querySelectorAll("[data-bag-wk]").forEach((btn) => {
          btn.addEventListener("click", () => {
            selectedWeek = Number(btn.dataset.bagWk);
            loadWeekItems(selectedWeek);
            renderBagBuilder();
          });
        });

        document.querySelectorAll("[data-bag-qty]").forEach((inp) => {
          inp.addEventListener("change", () => {
            const idx = Number(inp.dataset.bagQty);
            if (currentItems[idx]) {
              currentItems[idx].quantity = Math.max(1, Number(inp.value || 1));
            }
          });
        });

        document.querySelectorAll("[data-bag-remove]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const idx = Number(btn.dataset.bagRemove);
            currentItems.splice(idx, 1);
            renderBagBuilder();
          });
        });

        document.getElementById("sj-bag-add-btn")?.addEventListener("click", () => {
          const sel = document.getElementById("sj-bag-add-select");
          const qtyInp = document.getElementById("sj-bag-add-qty");
          const name = String(sel?.value || "").trim();
          const qty = Math.max(1, Number(qtyInp?.value || 1));
          if (!name) {
            showToast("Please choose an inventory item first.");
            return;
          }
          const opt = sel.options[sel.selectedIndex];
          const unit = opt?.dataset?.unit || "units";
          const existing = currentItems.find((it) => it.item_name.toLowerCase() === name.toLowerCase());
          if (existing) {
            existing.quantity += qty;
          } else {
            currentItems.push({ item_name: name, quantity: qty, unit });
          }
          renderBagBuilder();
        });

        async function saveRecipe() {
          const payload = {
            title: `Week ${selectedWeek} General Bag`,
            core_items: currentItems,
            rotating_items: [],
            notes: `Updated via Weekly Bag Builder`,
          };
          const saved = await sjFetch(`/rotating-bag-plans/${selectedWeek}`, {
            method: "PUT",
            body: JSON.stringify(payload),
          });
          const planIdx = plans.findIndex((p) => Number(p.week_number) === selectedWeek);
          if (planIdx >= 0) {
            plans[planIdx] = Object.assign({}, plans[planIdx], {
              core_items: saved.core_items || currentItems,
              rotating_items: [],
              items: saved.items || currentItems,
            });
          }
          return saved;
        }

        document.getElementById("sj-bag-save-recipe")?.addEventListener("click", async () => {
          const fb = document.getElementById("sj-bag-feedback");
          try {
            await saveRecipe();
            closeModal();
            showToast(`Saved Week ${selectedWeek} General Bag recipe (${currentItems.length} item${currentItems.length === 1 ? "" : "s"}).`);
            if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
          } catch (err) {
            showToast(err.message);
          }
        });

        document.getElementById("sj-bags-pack-form")?.addEventListener("submit", async (e) => {
          e.preventDefault();
          const count = Math.max(1, Number(document.getElementById("sj-pack-count")?.value || 1));
          const fb = document.getElementById("sj-bag-feedback");
          try {
            await saveRecipe();
            const res = await sjFetch(`/rotating-bag-plans/${selectedWeek}/build-bags`, {
              method: "POST",
              body: JSON.stringify({ bag_count: count }),
            });
            closeModal();
            showToast(`Packed ${count} Week ${selectedWeek} bag(s) & updated inventory!`);
            if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
          } catch (err) {
            showToast(err.message);
          }
        });
      }

      renderBagBuilder();
    } catch (err) {
      openModal("Build Weekly General Household Bag", `<div class="ui-state state-error">${esc(err.message || "Could not load weekly bag builder.")}</div>`);
    }
  }

  function openExpenseForm() {
    let receiptDataUrl = "";
    openModal(
      "Record Expense & Receipt",
      `<form id="sj-exp-form" style="display:grid;gap:14px">
        <label>Store / Vendor <input name="vendor" required placeholder="e.g., Local Grocery Market"></label>
        <label>Amount ($) <input name="amount" type="number" min="0.01" step="0.01" required placeholder="0.00"></label>
        <label>Category <select name="category"><option value="Food Purchase">Food Purchase</option><option value="Supplies">Supplies &amp; Bags</option><option value="Utilities">Utilities</option><option value="Other">Other</option></select></label>
        <label>What was bought? (optional) <input name="purpose" placeholder="e.g., Weekly produce and milk"></label>
        <div>
          <span style="display:block;font-weight:700;font-size:14.5px;margin-bottom:8px;color:var(--ink)">Receipt Photo</span>
          <div class="receipt-upload-row">
            <button type="button" class="receipt-upload-btn" id="sj-btn-take-photo">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>
              <span>Take Photo</span>
            </button>
            <button type="button" class="receipt-upload-btn" id="sj-btn-upload-photo">
              <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="17 8 12 3 7 8"/><line x1="12" y1="3" x2="12" y2="15"/></svg>
              <span>Upload Photo</span>
            </button>
          </div>
          <div id="sj-exp-live-cam" style="display:none;margin-top:10px;background:#0d1a16;border-radius:14px;overflow:hidden;border:1px solid var(--border)">
            <video id="sj-exp-video" autoplay playsinline muted style="width:100%;max-height:300px;object-fit:cover;display:none"></video>
            <div id="sj-exp-cam-status" style="color:#e9f2ee;padding:18px;text-align:center;font-size:14.5px">Starting device camera… Allow camera access when prompted.</div>
            <div style="display:flex;gap:10px;padding:12px;background:#132520;justify-content:center;flex-wrap:wrap">
              <button type="button" id="sj-exp-snap-btn" style="min-height:46px;padding:0 20px">Snap Receipt Photo</button>
              <button type="button" class="secondary" id="sj-exp-cam-cancel" style="min-height:46px">Close Camera</button>
            </div>
          </div>
          <input id="sj-exp-camera" type="file" accept="image/*" capture="environment" hidden>
          <input id="sj-exp-upload" type="file" accept="image/*" hidden>
        </div>
        <div id="sj-exp-preview-wrap" class="receipt-preview-card" style="display:none">
          <img id="sj-exp-preview" alt="Receipt preview">
          <div class="receipt-preview-meta">
            <strong id="sj-exp-filename">Receipt attached</strong>
            <span id="sj-exp-ocr-status" class="muted">Saved for Director reference &amp; automatically attached to Expense Reports.</span>
          </div>
          <button type="button" class="secondary" id="sj-exp-clear-photo" style="min-height:44px;padding:8px 14px;font-size:14px">Remove</button>
        </div>
        <label>If no receipt, why? (optional) <input name="no_receipt_reason" placeholder="Leave blank if photo attached"></label>
        <div style="display:flex;gap:10px;margin-top:6px"><button type="submit" style="min-height:50px">Save Expense</button><button type="button" class="secondary" id="sj-cancel-exp" style="min-height:50px">Cancel</button></div>
      </form>`
    );

    let activeStream = null;
    const stopReceiptCamera = () => {
      if (activeStream) {
        activeStream.getTracks().forEach((t) => t.stop());
        activeStream = null;
      }
      const videoEl = document.getElementById("sj-exp-video");
      const liveWrap = document.getElementById("sj-exp-live-cam");
      if (videoEl) {
        videoEl.srcObject = null;
        videoEl.style.display = "none";
      }
      if (liveWrap) liveWrap.style.display = "none";
      if (typeof window.__hlResetMobileZoom === "function") window.__hlResetMobileZoom();
    };

    const modalEl = document.getElementById("modal");
    modalEl?.addEventListener("close", stopReceiptCamera, { once: true });
    document.getElementById("sj-cancel-exp")?.addEventListener("click", () => {
      stopReceiptCamera();
      closeModal();
    });
    document.getElementById("sj-exp-cam-cancel")?.addEventListener("click", stopReceiptCamera);

    const camInput = document.getElementById("sj-exp-camera");
    const upInput = document.getElementById("sj-exp-upload");
    document.getElementById("sj-btn-upload-photo")?.addEventListener("click", () => {
      stopReceiptCamera();
      upInput?.click();
    });

    function attachReceiptDataUrl(dataUrl, displayName) {
      receiptDataUrl = dataUrl;
      const prev = document.getElementById("sj-exp-preview");
      const wrap = document.getElementById("sj-exp-preview-wrap");
      const fname = document.getElementById("sj-exp-filename");
      const ocrStatus = document.getElementById("sj-exp-ocr-status");
      if (prev) prev.src = receiptDataUrl;
      if (fname) fname.textContent = displayName || "Receipt photo attached";
      if (wrap) wrap.style.display = "flex";
      if (ocrStatus) ocrStatus.textContent = "Reading receipt details automatically…";
      if (typeof window.__hlResetMobileZoom === "function") window.__hlResetMobileZoom();
      // Auto-extract receipt fields via backend OCR (pre-fills empty fields for human confirmation)
      const form = document.getElementById("sj-exp-form");
      if (form && navigator.onLine !== false) {
        const mime = (dataUrl.match(/^data:([^;]+);/) || [])[1] || "image/jpeg";
        sjFetch("/ai/receipt-ocr-upload", {
          method: "POST",
          body: JSON.stringify({ filename: displayName || "receipt.jpg", mime_type: mime, image_base64: dataUrl }),
        }).then((ocr) => {
          if (!ocr || ocr.queued_offline) {
            if (ocrStatus) ocrStatus.textContent = "Receipt photo attached — ready to save with this expense.";
            return;
          }
          let filled = [];
          if (ocr.vendor && form.elements.vendor && !form.elements.vendor.value.trim()) {
            form.elements.vendor.value = ocr.vendor;
            filled.push("store");
          }
          if (ocr.total != null && form.elements.amount && !form.elements.amount.value.trim()) {
            form.elements.amount.value = Number(ocr.total).toFixed(2);
            filled.push("amount");
          }
          if (ocr.purchase_date && form.elements.purchase_date) {
            form.elements.purchase_date.value = ocr.purchase_date;
            filled.push("date");
          }
          if (ocr.category && form.elements.category) {
            form.elements.category.value = ocr.category;
          }
          if (ocr.purpose && form.elements.purpose && !form.elements.purpose.value.trim()) {
            form.elements.purpose.value = ocr.purpose;
            filled.push("purpose");
          }
          if (ocrStatus) {
            ocrStatus.textContent = filled.length
              ? `Auto-filled ${filled.join(", ")} from receipt — please review and click Save Expense.`
              : "Receipt photo attached — review details and click Save Expense.";
          }
        }).catch(() => {
          if (ocrStatus) ocrStatus.textContent = "Receipt photo attached — ready to save with this expense.";
        });
      } else if (ocrStatus) {
        ocrStatus.textContent = "Receipt photo attached — ready to save with this expense.";
      }
    }

    document.getElementById("sj-btn-take-photo")?.addEventListener("click", async () => {
      const isTouchMobile =
        (typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches) ||
        /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || "");
      // On phones & tablets, launch the crisp native device camera directly (autofocus, flash, no cramped in-modal video zoom).
      if (isTouchMobile && camInput) {
        stopReceiptCamera();
        camInput.value = "";
        camInput.click();
        return;
      }
      const liveWrap = document.getElementById("sj-exp-live-cam");
      const videoEl = document.getElementById("sj-exp-video");
      const statusEl = document.getElementById("sj-exp-cam-status");
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        camInput?.click();
        return;
      }
      if (liveWrap) liveWrap.style.display = "block";
      if (statusEl) {
        statusEl.style.display = "block";
        statusEl.textContent = "Starting camera… Allow camera access when prompted.";
      }
      try {
        try {
          activeStream = await navigator.mediaDevices.getUserMedia({
            video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } },
            audio: false,
          });
        } catch (_) {
          activeStream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
        }
        if (videoEl) {
          videoEl.srcObject = activeStream;
          await videoEl.play();
          videoEl.style.display = "block";
        }
        if (statusEl) statusEl.style.display = "none";
      } catch (err) {
        stopReceiptCamera();
        showToast("Camera permission denied or no camera found — use Upload Photo instead.");
      }
    });

    document.getElementById("sj-exp-snap-btn")?.addEventListener("click", () => {
      const videoEl = document.getElementById("sj-exp-video");
      if (!videoEl || !videoEl.videoWidth) {
        showToast("Camera is still starting — try again in a second.");
        return;
      }
      const maxW = 1200;
      const scale = videoEl.videoWidth > maxW ? maxW / videoEl.videoWidth : 1;
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(videoEl.videoWidth * scale);
      canvas.height = Math.round(videoEl.videoHeight * scale);
      canvas.getContext("2d").drawImage(videoEl, 0, 0, canvas.width, canvas.height);
      const snappedUrl = canvas.toDataURL("image/jpeg", 0.85);
      stopReceiptCamera();
      const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
      attachReceiptDataUrl(snappedUrl, `receipt-camera-${stamp}.jpg`);
      showToast("Receipt photo snapped!");
    });

    function handleReceiptFile(ev) {
      if (typeof window.__hlResetMobileZoom === "function") window.__hlResetMobileZoom();
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => {
        const img = new Image();
        img.onload = () => {
          const maxW = 1200;
          const scale = img.width > maxW ? maxW / img.width : 1;
          const canvas = document.createElement("canvas");
          canvas.width = Math.round(img.width * scale);
          canvas.height = Math.round(img.height * scale);
          canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
          attachReceiptDataUrl(canvas.toDataURL("image/jpeg", 0.82), file.name || "Receipt photo attached");
        };
        img.src = String(reader.result || "");
      };
      reader.readAsDataURL(file);
    }
    camInput?.addEventListener("change", handleReceiptFile);
    upInput?.addEventListener("change", handleReceiptFile);
    document.getElementById("sj-exp-clear-photo")?.addEventListener("click", () => {
      receiptDataUrl = "";
      if (camInput) camInput.value = "";
      if (upInput) upInput.value = "";
      const wrap = document.getElementById("sj-exp-preview-wrap");
      if (wrap) wrap.style.display = "none";
    });
    document.getElementById("sj-exp-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await sjFetch("/expenses", {
          method: "POST",
          body: JSON.stringify({
            vendor: fd.get("vendor"),
            amount: Number(fd.get("amount")),
            category: fd.get("category"),
            purpose: fd.get("purpose") || "",
            receipt_image_data: receiptDataUrl,
            no_receipt_reason: fd.get("no_receipt_reason") || "",
          }),
        });
        showToast(`Saved $${Number(res.amount || 0).toFixed(2)} expense` + (receiptDataUrl ? " to Receipts Library!" : "!"));
        closeModal();
        if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  function openContactForm() {
    openModal(
      "Add Organization Contact",
      `<form id="sj-con-form" style="display:grid;gap:8px">
        <label>Organization Name <input name="organization_name" required></label>
        <label>Contact Person <input name="contact_name" required></label>
        <label>Category <select name="category"><option value="donor">Donor</option><option value="supplier">Supplier</option><option value="partner">Partner</option><option value="church">Church</option><option value="agency">Agency</option></select></label>
        <label>Email <input name="email" type="email"></label>
        <label>Phone <input name="phone"></label>
        <div style="display:flex;gap:8px"><button type="submit">Save Contact</button><button type="button" class="secondary" id="sj-back">Back</button></div>
      </form>`
    );
    document.getElementById("sj-back")?.addEventListener("click", openStJosephsHub);
    document.getElementById("sj-con-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        const res = await sjFetch("/contacts", {
          method: "POST",
          body: JSON.stringify({
            organization_name: fd.get("organization_name"),
            contact_name: fd.get("contact_name"),
            category: fd.get("category"),
            email: fd.get("email") || "",
            phone: fd.get("phone") || "",
          }),
        });
        showToast(`Saved contact ${res.organization_name}!`);
        closeModal();
        if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  function printNeedsList(items) {
    const w = window.open("", "_blank");
    if (!w) return;
    const rows = items.length
      ? items.map((n) => `<tr><td>${n.item_name}</td><td>${n.shortage}</td><td>${n.priority}</td></tr>`).join("")
      : `<tr><td colspan="3">No active shortages listed.</td></tr>`;
    w.document.write(
      `<!doctype html><html><head><title>${esc(window.__hlPantryName || "Food Pantry")} — Donor Needs List</title></head><body style="font-family:sans-serif;padding:24px">` +
      `<h1>${esc(window.__hlPantryName || "Food Pantry")} — Current Food Needs</h1><p>${esc(window.__hlPantryRegion || "Community Pantry")} · Donor-Safe List (No Household Information)</p>` +
      `<table border="1" cellpadding="8" cellspacing="0" style="border-collapse:collapse;width:100%"><tr><th>Item</th><th>Needed Qty</th><th>Priority</th></tr>${rows}</table>` +
      `<script>window.print();</script></body></html>`
    );
    w.document.close();
  }

  function printNeighborProxyForm() {
    const w = window.open("", "_blank");
    if (!w) return;
    w.document.write(
      `<!doctype html><html><head><title>Authorized Neighbor Pickup Form</title></head><body style="font-family:sans-serif;padding:24px">` +
      `<h1>${esc(window.__hlPantryName || "Food Pantry")} — Authorized Neighbor Pickup Form</h1>` +
      `<p>Receiving Household Name: _______________________________________</p>` +
      `<p>County / ZIP: ___________________________ &nbsp; Household Size: _______</p>` +
      `<p>Authorized Representative Name: __________________________________</p>` +
      `<p>Authorization Expiration Date (if applicable): ______________________</p>` +
      `<p>Household Signature: ________________________ &nbsp; Date: _____________</p>` +
      `<p>Staff Verification: __________________________ &nbsp; Date: _____________</p>` +
      `<script>window.print();</script></body></html>`
    );
    w.document.close();
  }

  async function openReconciledReport() {
    try {
      const rep = await sjFetch("/reports/summary");
      openModal(
        "Reconciled Pantry Report",
        `<div style="display:grid;gap:8px">
          <div class="muted" style="font-size:13px">Partner Certified: <strong>${rep.partner_certified ? "Yes" : "No (awaiting partner sign-off)"}</strong> · Zero-PII Export</div>
          <div><strong>Unique Households Served:</strong> ${rep.households.unique_households}</div>
          <div><strong>Unique People Served:</strong> ${rep.households.unique_people_served ?? rep.households.total_individuals_served}</div>
          <div><strong>Total Visit Events:</strong> ${rep.households.total_visits} (Individual visit-events: ${rep.households.individuals_served_events ?? rep.households.total_individuals_served})</div>
          <div><strong>Total Packages Distributed:</strong> ${rep.households.total_packages_distributed}</div>
          <hr>
          <div><strong>Donated Inventory Received:</strong> ${rep.inventory.donated_qty}</div>
          <div><strong>Purchased Inventory Received:</strong> ${rep.inventory.purchased_qty}</div>
          <div><strong>Current Available Inventory:</strong> ${rep.inventory.current_available_qty}</div>
          <button type="button" id="sj-back" class="secondary">Back</button>
        </div>`
      );
      document.getElementById("sj-back")?.addEventListener("click", openStJosephsHub);
    } catch (err) {
      showToast(err.message);
    }
  }

  function renderPilotBannerAndBuildStamp(me) {
    const build = (me && me.build) || {};
    const safeguards = (me && me.safeguards) || {};
    window.__hlSafeguards = safeguards;
    window.__hlBuildMeta = build;

    // 1. Top pilot banner removed for a clean, uncluttered header
    const existingBanner = document.getElementById("hl-pilot-banner");
    if (existingBanner) existingBanner.remove();

    // 2. Sidebar Build / Commit SHA stamp
    const sideBottom = document.querySelector(".sidebar-bottom");
    if (sideBottom) {
      let stampEl = document.getElementById("hl-build-stamp");
      if (!stampEl) {
        stampEl = document.createElement("div");
        stampEl.id = "hl-build-stamp";
        stampEl.style.cssText = "font-size:11.5px;color:var(--muted);font-family:monospace;margin-top:4px;opacity:.85";
        sideBottom.appendChild(stampEl);
      }
      stampEl.textContent = `Build ${build.version || "dev"} · ${build.commit_sha || "dev"}`;
    }
  }

  async function openFoodSafetyLotsModal(filter = "all") {
    try {
      const data = await sjFetch(`/inventory/lots?filter=${encodeURIComponent(filter)}`);
      const lots = data.lots || [];
      const rowsHtml = lots.length
        ? lots.map((l) => `
          <div class="card" style="padding:10px 12px;display:grid;gap:6px">
            <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap">
              <strong>${esc(l.item_name)} (#${l.id})</strong>
              <span class="pill">${esc(l.inspection_status)} · ${esc(l.expiry_state || "ok")}</span>
            </div>
            <div class="muted" style="font-size:13px">
              Source: ${esc(l.source_type)} (${esc(l.donor_or_vendor)}) · Avail: ${l.available_quantity}/${l.quantity} ${esc(l.unit)}
              ${l.use_by_date ? ` · Use-by: ${esc(l.use_by_date)}` : ""}
              ${l.best_by_date ? ` · Best-by: ${esc(l.best_by_date)}` : ""}
            </div>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              <button type="button" class="secondary" data-lot-action="quarantined" data-lot-id="${l.id}" style="min-height:44px">Quarantine</button>
              <button type="button" class="secondary" data-lot-action="recalled" data-lot-id="${l.id}" style="min-height:44px">Recall</button>
              <button type="button" class="secondary" data-lot-action="accepted" data-lot-id="${l.id}" style="min-height:44px">Mark Safe</button>
              <button type="button" class="danger" data-lot-writeoff="${l.id}" style="min-height:44px">Write Off</button>
            </div>
          </div>
        `).join("")
        : `<p class="muted">No food lots match this filter.</p>`;
      openModal(
        "Food Safety & Expiration Lots",
        `<div style="display:grid;gap:12px">
          <div style="display:flex;gap:6px;flex-wrap:wrap">
            ${["all", "expiring_soon", "expired", "quarantined", "recalled"].map((f) => `<button type="button" class="${f === filter ? "" : "secondary"}" data-lot-filter="${f}" style="min-height:44px">${esc(f.replace("_", " "))}</button>`).join("")}
          </div>
          <div style="display:grid;gap:8px;max-height:55vh;overflow:auto">${rowsHtml}</div>
        </div>`
      );
      document.querySelectorAll("[data-lot-filter]").forEach((btn) => {
        btn.addEventListener("click", () => openFoodSafetyLotsModal(btn.dataset.lotFilter));
      });
      document.querySelectorAll("[data-lot-action]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const st = btn.dataset.lotAction;
          const reason = window.prompt(`Reason for marking lot #${btn.dataset.lotId} as ${st}:`, st === "recalled" ? "Supplier recall notice" : "Inspection update");
          if (reason === null) return;
          try {
            await sjFetch(`/inventory/lots/${btn.dataset.lotId}/status`, { method: "PATCH", body: JSON.stringify({ inspection_status: st, reason: reason || st }) });
            showToast(`Lot #${btn.dataset.lotId} updated to ${st}`);
            openFoodSafetyLotsModal(filter);
          } catch (err) {
            showToast(err.message);
          }
        });
      });
      document.querySelectorAll("[data-lot-writeoff]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const reason = window.prompt(`Required write-off reason for lot #${btn.dataset.lotWriteoff}:`);
          if (!reason || reason.trim().length < 3) return;
          try {
            await sjFetch(`/inventory/lots/${btn.dataset.lotWriteoff}/write-off`, { method: "POST", body: JSON.stringify({ reason: reason.trim() }) });
            showToast(`Lot #${btn.dataset.lotWriteoff} written off`);
            openFoodSafetyLotsModal(filter);
          } catch (err) {
            showToast(err.message);
          }
        });
      });
    } catch (err) {
      showToast(err.message);
    }
  }

  async function openEodCloseoutModal(closeoutDate = "") {
    try {
      const q = closeoutDate ? `?closeout_date=${encodeURIComponent(closeoutDate)}` : "";
      const d = await sjFetch(`/eod-closeout${q}`);
      openModal(
        "End-of-Day Closeout & Reconciliation",
        `<div style="display:grid;gap:12px">
          <div class="card" style="padding:12px 14px;display:grid;gap:6px">
            <div><strong>Date:</strong> ${esc(d.closeout_date)}</div>
            <div>Enter the opening and closing shelf counts for each item.</div>
            <div>Stock movements recorded for this day: +${d.donations_and_purchases_units} in, −${d.bag_handoffs_units + d.other_stock_adjustments_out} out</div>
            <hr>
            <div><strong>Today's Expenses:</strong> $${Number(d.expenses_total || 0).toFixed(2)} (${d.expenses_count} active, ${d.voided_expenses_count} voided, ${d.pending_expense_approvals} pending approvals)</div>
          </div>
          <form id="sj-eod-form" style="display:grid;gap:8px">
            ${d.item_counts.map(item => `<fieldset data-item-id="${Number(item.item_id)}">
              <legend>${esc(item.name)} (${esc(item.unit)})</legend>
              <label>Opening count <input name="opening-${Number(item.item_id)}" type="number" min="0" step="1" required></label>
              <label>Closing count <input name="closing-${Number(item.item_id)}" type="number" min="0" step="1" required></label>
            </fieldset>`).join("")}
            <label>Closeout Notes <input name="notes" placeholder="Explain any count discrepancies"></label>
            <button type="submit" style="min-height:48px">Record Official End-of-Day Closeout</button>
          </form>
        </div>`
      );
      document.getElementById("sj-eod-form")?.addEventListener("submit", async (e) => {
        e.preventDefault();
        const fd = new FormData(e.target);
        try {
          const counts = d.item_counts.map(({item_id}) => ({
            item_id,
            opening_quantity: Number(fd.get("opening-" + item_id)),
            closing_quantity: Number(fd.get("closing-" + item_id)),
          }));
          const result = await sjFetch("/eod-closeout", {
            method: "POST",
            body: JSON.stringify({closeout_date: d.closeout_date, notes: fd.get("notes") || "", counts}),
          });
          showToast(result.reconciled ? "Closeout recorded. All item counts match." : `Closeout recorded with ${result.variance_units} units of variance. Review the item counts.`);
          closeModal();
        } catch (err) {
          showToast(err.message);
        }
      });
    } catch (err) {
      showToast(err.message);
    }
  }

  function openVoidExpenseModal(expenseId, vendor = "", amount = 0) {
    openModal(
      `Void / Correct Expense #${expenseId}`,
      `<form id="sj-void-exp-form" style="display:grid;gap:10px">
        <p class="muted" style="margin:0">Original: <strong>${esc(vendor)}</strong> ($${Number(amount || 0).toFixed(2)}). Voided expenses remain in the audit trail.</p>
        <label>Required Reason <input name="reason" required minlength="3" placeholder="e.g., Duplicate entry or wrong amount"></label>
        <label><input type="checkbox" name="create_correction" id="sj-void-corr-chk"> Create linked replacement expense</label>
        <div id="sj-void-corr-fields" style="display:none;gap:8px">
          <label>Corrected Vendor <input name="vendor" value="${esc(vendor)}"></label>
          <label>Corrected Amount ($) <input name="amount" type="number" step="0.01" min="0.01" value="${Number(amount || 0).toFixed(2)}"></label>
        </div>
        <button type="submit" class="danger" style="min-height:48px">Void Expense</button>
      </form>`
    );
    const chk = document.getElementById("sj-void-corr-chk");
    const box = document.getElementById("sj-void-corr-fields");
    chk?.addEventListener("change", () => { if (box) box.style.display = chk.checked ? "grid" : "none"; });
    document.getElementById("sj-void-exp-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      const body = { reason: String(fd.get("reason") || "").trim() };
      if (chk?.checked) {
        body.correction = { vendor: String(fd.get("vendor") || vendor).trim(), amount: Number(fd.get("amount") || amount) };
      }
      try {
        await sjFetch(`/expenses/${expenseId}/void`, { method: "POST", body: JSON.stringify(body) });
        showToast(`Expense #${expenseId} voided.`);
        closeModal();
        window.__hlRefreshView?.();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  function openVoidDeliveryModal(deliveryId, address = "") {
    openModal(
      `Void / Correct Delivery #${deliveryId}`,
      `<form id="sj-void-del-form" style="display:grid;gap:10px">
        <p class="muted" style="margin:0">Delivery to <strong>${esc(address)}</strong>. Linked visit record will also be voided.</p>
        <label>Required Reason <input name="reason" required minlength="3" placeholder="e.g., Wrong address or cancelled by household"></label>
        <button type="submit" class="danger" style="min-height:48px">Void Delivery</button>
      </form>`
    );
    document.getElementById("sj-void-del-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = new FormData(e.target);
      try {
        await sjFetch(`/deliveries/${deliveryId}/void`, { method: "POST", body: JSON.stringify({ reason: String(fd.get("reason") || "").trim() }) });
        showToast(`Delivery #${deliveryId} voided.`);
        closeModal();
        window.__hlRefreshView?.();
      } catch (err) {
        showToast(err.message);
      }
    });
  }

  async function openExpenseChangeApprovalModal() {
    try {
      const data = await sjFetch("/expenses/change-requests");
      const reqs = data.change_requests || [];
      const rows = reqs.length
        ? reqs.map((r) => `
          <div class="card" style="padding:10px 12px;display:grid;gap:6px">
            <div style="display:flex;justify-content:space-between"><strong>Request #${r.id} (Expense #${r.expense_id})</strong><span class="pill">${esc(r.status)}</span></div>
            <div class="muted" style="font-size:13px">Reason: ${esc(r.reason)} · Proposed Amount: ${r.proposed_amount != null ? "$" + Number(r.proposed_amount).toFixed(2) : "unchanged"} · By: ${esc(r.requested_by)}</div>
            ${r.status === "pending_approval" ? `<div style="display:flex;gap:8px"><button type="button" data-cr-decide="approve" data-cr-id="${r.id}" style="min-height:44px">Approve</button><button type="button" class="danger" data-cr-decide="reject" data-cr-id="${r.id}" style="min-height:44px">Reject</button></div>` : ""}
          </div>
        `).join("")
        : `<p class="muted">No expense change requests yet.</p>`;
      openModal("Admin Expense Change Approvals", `<div style="display:grid;gap:10px">${rows}</div>`);
      document.querySelectorAll("[data-cr-decide]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          try {
            await sjFetch(`/expenses/change-requests/${btn.dataset.crId}/decide`, { method: "POST", body: JSON.stringify({ decision: btn.dataset.crDecide }) });
            showToast(`Request #${btn.dataset.crId} ${btn.dataset.crDecide}d.`);
            openExpenseChangeApprovalModal();
          } catch (err) {
            showToast(err.message);
          }
        });
      });
    } catch (err) {
      showToast(err.message);
    }
  }

  async function openSafeguardsSettingsModal() {
    try {
      const s = await sjFetch("/safeguards");
      openModal(
        "Organization Safeguards & AI Governance",
        `<form id="sj-safeguards-form" style="display:grid;gap:12px">
          <label style="display:flex;align-items:center;gap:10px;min-height:44px">
            <input type="checkbox" name="simple_mode_locked" ${s.simple_mode_locked ? "checked" : ""}>
            <span><strong>Server-Lock St. Joseph's Simple Mode</strong> (enforced org-wide for all browsers)</span>
          </label>
          <label style="display:flex;align-items:center;gap:10px;min-height:44px">
            <input type="checkbox" name="external_ai_vendor_approved" ${s.external_ai_vendor_approved ? "checked" : ""}>
            <span><strong>External AI Vendor Approval</strong> (Status: ${s.external_ai_vendor_approved ? "Approved" : "Not Approved — Local Mode Only"})</span>
          </label>
          <label>Approved Vendor Name (if any) <input name="external_ai_vendor_name" value="${esc(s.external_ai_vendor_name || "")}" placeholder="None"></label>
          <label style="display:flex;align-items:center;gap:10px;min-height:44px">
            <input type="checkbox" name="speech_third_party_consent_required" ${s.speech_third_party_consent_required ? "checked" : ""}>
            <span><strong>Require Browser Speech Recognition Third-Party Audio Consent</strong></span>
          </label>
          <div class="muted" style="font-size:12px">Build: ${esc(s.version || "dev")} · ${esc(s.build_sha || "dev")} · Pilot Mode: ${s.pilot_mode ? "ON" : "OFF"}</div>
          <button type="submit" style="min-height:48px">Save Safeguard Settings (Admin)</button>
        </form>`
      );
      document.getElementById("sj-safeguards-form")?.addEventListener("submit", async (e) => {
        e.preventDefault();
        const f = e.target;
        try {
          const updated = await sjFetch("/safeguards", {
            method: "PATCH",
            body: JSON.stringify({
              simple_mode_locked: f.elements.simple_mode_locked.checked,
              external_ai_vendor_approved: f.elements.external_ai_vendor_approved.checked,
              external_ai_vendor_name: f.elements.external_ai_vendor_name.value.trim(),
              speech_third_party_consent_required: f.elements.speech_third_party_consent_required.checked,
            }),
          });
          window.__hlSafeguards = updated;
          showToast("Organization safeguard settings saved.");
          closeModal();
        } catch (err) {
          showToast(err.message);
        }
      });
    } catch (err) {
      showToast(err.message);
    }
  }

  window.HarborlightSafeguards = {
    renderPilotBannerAndBuildStamp,
    openFoodSafetyLotsModal,
    openEodCloseoutModal,
    openVoidExpenseModal,
    openVoidDeliveryModal,
    openExpenseChangeApprovalModal,
    openSafeguardsSettingsModal,
  };

  window.HarborlightStJosephsUI = {
    openStJosephsHub,
    openReconciledReport,
    openBagsForm,
    openDeliveryForm,
    openExpenseForm,
    openContactForm,
    openReceiveFoodForm,
    printNeedsList,
    printNeighborProxyForm,
    openFoodSafetyLotsModal,
    openEodCloseoutModal,
    openVoidExpenseModal,
    openVoidDeliveryModal,
    openExpenseChangeApprovalModal,
    openSafeguardsSettingsModal,
  };
})();
