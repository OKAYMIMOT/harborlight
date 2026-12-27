/* St. Joseph's Food Pantry — Browser UI Workflows (PR-21 & PR-22)
 * Wires all /api/st-josephs/* endpoints into the Harborlight workspace
 * using the existing modal, toast, and card design system.
 */
(function () {
  "use strict";

  const API = "/api/st-josephs";

  async function sjFetch(path, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && typeof window.__hlGetCsrfToken === "function") {
      const tok = window.__hlGetCsrfToken();
      if (tok && !headers["X-CSRF-Token"]) headers["X-CSRF-Token"] = tok;
    }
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
    return data;
  }

  function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(el._sjTimer);
    el._sjTimer = setTimeout(() => el.classList.remove("show"), 3500);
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
            <button type="button" id="sj-btn-ai" class="secondary">Camera Scan</button>
            <button type="button" id="sj-btn-report" class="secondary">Reconciled Report</button>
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
    document.getElementById("sj-btn-ai")?.addEventListener("click", openAiDraftForm);
    document.getElementById("sj-btn-report")?.addEventListener("click", openReconciledReport);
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

  function openNeighborPickupForm() {
    openModal(
      "Authorized Neighbor Pickup",
      `<form id="sj-np-form" style="display:grid;gap:8px">
        <label>Household ID <input name="household_id" type="number" min="1" required></label>
        <label>Authorized Representative Name <input name="representative_name" required></label>
        <label>Authorization Details <input name="authorization_details" placeholder="Signed proxy form"></label>
        <label>Packages Provided <input name="package_quantity" type="number" min="1" value="1" required></label>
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
        const pickup = await sjFetch("/neighbor-pickups", {
          method: "POST",
          body: JSON.stringify({
            authorization_id: auth.id,
            package_quantity: Number(fd.get("package_quantity")),
          }),
        });
        showToast(`Recorded neighbor pickup (Visit #${pickup.visit_id})`);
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
      const [r1, r2] = await Promise.all([
        fetch("/api/requests", { credentials: "same-origin" }),
        fetch("/api/people", { credentials: "same-origin" }),
      ]);
      if (r1.ok) households = await r1.json();
      if (r2.ok) people = await r2.json();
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
          <label style="flex:1;min-width:180px">Scan or Enter Barcode (optional)<input id="sj-barcode-input" placeholder="e.g., 0049000006346" autocomplete="off"></label>
          <button type="button" class="secondary" id="sj-barcode-lookup-btn" style="min-height:44px">Lookup Barcode</button>
          <button type="button" class="secondary" id="sj-barcode-cam-btn" style="min-height:44px">Scan with Camera</button>
        </div>
        <div id="sj-barcode-status" class="muted" style="font-size:13px" aria-live="polite"></div>
        <div id="sj-barcode-cam-wrap" style="display:none;background:#0d1a16;border-radius:12px;overflow:hidden">
          <video id="sj-barcode-video" autoplay playsinline muted style="width:100%;max-height:220px;object-fit:cover"></video>
          <div style="padding:8px;text-align:center"><button type="button" class="secondary" id="sj-barcode-cam-stop" style="min-height:36px">Stop Camera</button></div>
        </div>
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
    let bcStream = null;
    const stopBcCam = () => {
      if (bcStream) { bcStream.getTracks().forEach((t) => t.stop()); bcStream = null; }
      const wrap = document.getElementById("sj-barcode-cam-wrap");
      if (wrap) wrap.style.display = "none";
    };
    document.getElementById("modal")?.addEventListener("close", stopBcCam, { once: true });
    document.getElementById("sj-barcode-cam-stop")?.addEventListener("click", stopBcCam);
    const runBarcodeLookup = async (code) => {
      const clean = String(code || "").trim();
      const st = document.getElementById("sj-barcode-status");
      if (!clean) { if (st) st.textContent = "Enter or scan a barcode first."; return; }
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
    document.getElementById("sj-barcode-cam-btn")?.addEventListener("click", async () => {
      const st = document.getElementById("sj-barcode-status");
      const wrap = document.getElementById("sj-barcode-cam-wrap");
      const vid = document.getElementById("sj-barcode-video");
      if (!navigator.mediaDevices?.getUserMedia) {
        if (st) st.textContent = "Camera unavailable — type the barcode number above.";
        return;
      }
      try {
        bcStream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false });
        if (wrap) wrap.style.display = "block";
        if (vid) { vid.srcObject = bcStream; await vid.play(); }
        if ("BarcodeDetector" in window) {
          const det = new window.BarcodeDetector({ formats: ["ean_13", "ean_8", "upc_a", "upc_e", "code_128"] });
          const scanLoop = async () => {
            if (!bcStream || !vid) return;
            try {
              const found = await det.detect(vid);
              if (found && found.length) {
                const code = found[0].rawValue;
                const inp = document.getElementById("sj-barcode-input");
                if (inp) inp.value = code;
                stopBcCam();
                runBarcodeLookup(code);
                return;
              }
            } catch (_) {}
            requestAnimationFrame(scanLoop);
          };
          requestAnimationFrame(scanLoop);
        } else if (st) {
          st.textContent = "Camera open — enter barcode digits above if auto-detect is unsupported on this browser.";
        }
      } catch (_) {
        stopBcCam();
        if (st) st.textContent = "Camera blocked — enter barcode digits above.";
      }
    });
    document.getElementById("sj-back")?.addEventListener("click", () => { stopBcCam(); openStJosephsHub(); });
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
      const [plansRes, invRes] = await Promise.all([
        sjFetch("/rotating-bag-plans"),
        fetch("/api/inventory", { credentials: "same-origin" }).then((r) => r.json()).catch(() => []),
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
                  <label style="display:inline-flex;align-items:center;gap:6px;margin:0;font-weight:700;font-size:14px">
                    Qty/bag
                    <input type="number" min="1" max="50" value="${it.quantity}" data-bag-qty="${idx}" style="width:74px;min-height:42px;padding:6px 8px">
                  </label>
                  <button type="button" class="danger" data-bag-remove="${idx}" style="min-height:42px;padding:6px 12px">Remove</button>
                </div>
              </div>`;
            }).join("")
          : `<div class="ui-state state-empty">No items in this week's bag yet. Pick an item below and tap <strong>+ Add to Bag</strong>.</div>`;

        const weekTabs = [1, 2, 3, 4].map((wk) => {
          const isCur = wk === selectedWeek;
          const isNow = wk === activeWeek;
          return `<button type="button" class="${isCur ? "" : "secondary"}" data-bag-wk="${wk}" style="min-height:44px;padding:8px 14px">Week ${wk}${isNow ? " (Active)" : ""}</button>`;
        }).join("");

        openModal(
          "Build Weekly General Household Bag",
          `<div style="display:grid;gap:14px">
            <p class="muted" style="margin:0">Choose the exact items and quantities inside this week's General Household Bag. Whenever a bag is given out at intake, Harborlight automatically deducts each item from pantry inventory.</p>
            <div style="display:flex;gap:8px;flex-wrap:wrap">${weekTabs}</div>
            <div>
              <strong style="display:block;margin-bottom:8px">Items in Week ${selectedWeek} Bag (${currentItems.length})</strong>
              <div id="sj-bag-items-list">${rowsHtml}</div>
            </div>
            <div style="background:#f4f8f6;border:1.5px solid #cbd9d2;border-radius:12px;padding:12px;display:grid;gap:10px">
              <strong>Add Item from Pantry Inventory</strong>
              <div style="display:flex;gap:8px;flex-wrap:wrap;align-items:end">
                <label style="flex:2;min-width:180px;margin:0">Pantry Item
                  <select id="sj-bag-add-select" style="min-height:46px">
                    <option value="">Choose an item from inventory…</option>
                    ${invOptions}
                  </select>
                </label>
                <label style="flex:0 0 96px;margin:0">Qty / Bag
                  <input id="sj-bag-add-qty" type="number" min="1" max="50" value="1" style="min-height:46px">
                </label>
                <button type="button" id="sj-bag-add-btn" class="secondary" style="min-height:46px">+ Add to Bag</button>
              </div>
            </div>
            <div style="display:flex;gap:10px;flex-wrap:wrap">
              <button type="button" id="sj-bag-save-recipe" style="min-height:48px">Save Week ${selectedWeek} Bag Recipe</button>
            </div>
            <hr style="border:none;border-top:1px solid var(--border);margin:4px 0">
            <form id="sj-bags-pack-form" style="display:grid;gap:10px">
              <strong>Pre-Pack Bags Now (Optional)</strong>
              <p class="muted" style="margin:0;font-size:13.5px">If volunteers already packed bags ahead of time, enter how many below to deduct those items from shelves now.</p>
              <div style="display:flex;gap:10px;flex-wrap:wrap;align-items:end">
                <label style="flex:1;min-width:140px;margin:0">Number of Bags Packed
                  <input id="sj-pack-count" name="bag_count" type="number" min="1" max="500" value="10" required style="min-height:46px">
                </label>
                <button type="submit" class="secondary" style="min-height:46px">Pack Bags &amp; Deduct Inventory</button>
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
            if (fb) fb.innerHTML = `<div class="ui-state" style="background:#edf7f1;border:1px solid #86c5a3;color:#123529;padding:10px 12px;border-radius:10px"><strong>Saved!</strong> Week ${selectedWeek} General Bag now has ${currentItems.length} item(s). Giving out a bag will deduct these items automatically.</div>`;
            showToast(`Saved Week ${selectedWeek} General Bag recipe.`);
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
            const deductedList = (res.deductions || [])
              .filter((d) => d.matched_inventory)
              .map((d) => `${esc(d.item_name)}: -${d.subtracted} (${d.remaining_in_inventory} left)`)
              .join(" · ");
            if (fb) {
              fb.innerHTML = `<div class="ui-state" style="background:#edf7f1;border:1px solid #86c5a3;color:#123529;padding:10px 12px;border-radius:10px"><strong>Packed ${count} Week ${selectedWeek} bag(s)!</strong><br>${deductedList || "Batch recorded."}</div>`;
            }
            showToast(`Packed ${count} bag(s) & deducted items from inventory!`);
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
          <button type="button" class="secondary" id="sj-exp-clear-photo" style="min-height:38px;padding:6px 12px;font-size:13.5px">Remove</button>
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
      if (ocrStatus) ocrStatus.textContent = "Reading receipt & preparing attachment for Director's report…";

      sjFetch("/ai/receipt-ocr-upload", {
        method: "POST",
        body: JSON.stringify({
          filename: displayName || "receipt.jpg",
          mime_type: "image/jpeg",
          image_base64: receiptDataUrl,
        }),
      }).then((ocr) => {
        const form = document.getElementById("sj-exp-form");
        if (!form) return;
        let filled = 0;
        if (ocr.vendor && form.vendor) { form.vendor.value = ocr.vendor; filled++; }
        if (ocr.total != null && !Number.isNaN(Number(ocr.total)) && form.amount) {
          form.amount.value = Number(ocr.total).toFixed(2);
          filled++;
        }
        if (ocr.category && form.category) {
          const opts = Array.from(form.category.options).map((o) => o.value);
          if (opts.includes(ocr.category)) form.category.value = ocr.category;
        }
        const summary = ocr.purpose || (Array.isArray(ocr.line_items) && ocr.line_items.length
          ? ocr.line_items.slice(0, 4).map((i) => i.name || "").filter(Boolean).join(", ")
          : "");
        if (summary && form.purpose) { form.purpose.value = summary; filled++; }
        if (ocrStatus) {
          ocrStatus.textContent = filled > 0
            ? "Receipt read automatically — will save for Director & attach to Expense Report."
            : "Photo snapped — enter store & total below. Will save for Director & attach to Expense Report.";
        }
      }).catch(() => {
        if (ocrStatus) ocrStatus.textContent = "Photo snapped — enter store & total below. Will save for Director & attach to Expense Report.";
      });
    }

    document.getElementById("sj-btn-take-photo")?.addEventListener("click", async () => {
      const liveWrap = document.getElementById("sj-exp-live-cam");
      const videoEl = document.getElementById("sj-exp-video");
      const statusEl = document.getElementById("sj-exp-cam-status");
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        showToast("Live camera unavailable in this browser — opening file picker instead.");
        camInput?.click();
        return;
      }
      if (liveWrap) liveWrap.style.display = "block";
      if (statusEl) {
        statusEl.style.display = "block";
        statusEl.textContent = "Starting device camera… Allow camera access when prompted.";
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

  async function openAiDraftForm() {
    let catalog = [];
    try {
      const catRes = await sjFetch("/ai/catalog");
      catalog = catRes.catalog || [];
    } catch (_) {}

    const catalogRows = catalog.length
      ? catalog.map((c) => `<tr><td>${c.item_name}</td><td><strong>${c.total_quantity}</strong> ${c.unit}</td><td>${c.capture_count}</td></tr>`).join("")
      : `<tr><td colspan="3"><em>No items captured yet.</em></td></tr>`;

    openModal(
      "Scan Food with Camera",
      `<div style="display:grid;gap:14px">
        <div id="sj-cam-stage" style="position:relative;background:#11221d;border-radius:14px;overflow:hidden;min-height:240px;display:flex;align-items:center;justify-content:center">
          <video id="sj-cam-video" autoplay playsinline muted style="width:100%;max-height:340px;object-fit:cover;display:none"></video>
          <canvas id="sj-cam-canvas" style="display:none"></canvas>
          <div id="sj-cam-status" style="color:#e9f2ee;padding:24px;text-align:center;font-size:15px">Starting camera… Allow camera access when prompted.</div>
        </div>
        <div style="display:grid;grid-template-columns:1fr;gap:12px">
          <label>Optional Item Hint (helps if label is blurry)<input id="sj-cam-hint" type="text" placeholder="e.g., Canned Beans or Soup"></label>
          <div class="actions" style="margin-top:0">
            <button type="button" id="sj-cam-snap" style="min-height:48px;font-size:15.5px">Snap Photo &amp; Identify</button>
            <label class="btn secondary" style="min-height:48px;margin:0;cursor:pointer;display:inline-flex;align-items:center;justify-content:center">
              Upload Photo Instead
              <input id="sj-cam-file" type="file" accept="image/*" capture="environment" style="display:none">
            </label>
          </div>
        </div>
        <div id="sj-ai-review"></div>
        <div>
          <h3 style="margin:6px 0">Recently Scanned Items</h3>
          <div class="table-wrap sj-table-wrap" tabindex="0">
            <table>
              <thead><tr><th>Item</th><th>Total Qty</th><th>Scans</th></tr></thead>
              <tbody id="sj-catalog-body">${catalogRows}</tbody>
            </table>
          </div>
        </div>
      </div>`
    );

    let activeStream = null;
    const stopCamera = () => {
      if (activeStream) {
        activeStream.getTracks().forEach((t) => t.stop());
        activeStream = null;
      }
    };
    const modalEl = document.getElementById("modal");
    modalEl?.addEventListener("close", stopCamera, { once: true });

    const videoEl = document.getElementById("sj-cam-video");
    const statusEl = document.getElementById("sj-cam-status");
    const snapBtn = document.getElementById("sj-cam-snap");

    if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
      navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 1280 }, height: { ideal: 720 } }, audio: false })
        .then((stream) => {
          activeStream = stream;
          if (videoEl) {
            videoEl.srcObject = stream;
            videoEl.style.display = "block";
          }
          if (statusEl) statusEl.style.display = "none";
        })
        .catch(() => {
          if (statusEl) statusEl.textContent = "Camera unavailable or blocked — tap 'Upload Photo Instead' below to take/pick a photo.";
          if (snapBtn) snapBtn.disabled = true;
        });
    } else {
      if (statusEl) statusEl.textContent = "Live camera not supported in this browser — tap 'Upload Photo Instead' below.";
      if (snapBtn) snapBtn.disabled = true;
    }

    async function processCapturedImage(dataUrl, filename, mimeType) {
      const reviewEl = document.getElementById("sj-ai-review");
      const hint = String(document.getElementById("sj-cam-hint")?.value || "").trim();
      if (reviewEl) reviewEl.innerHTML = `<div class="ui-state state-loading">Scanning items, counts, and expiration labels…</div>`;
      try {
        const data = await sjFetch("/ai/food-photo-upload", {
          method: "POST",
          body: JSON.stringify({ filename, mime_type: mimeType, image_base64: dataUrl, hint }),
        });
        const items = data.grouped_items && data.grouped_items.length
          ? data.grouped_items
          : [{ item_name: hint || "Food Item", category: "General", quantity: 1, unit: "units", date_label_type: "none", printed_date: "", safety: { badge: "Check Label", can_distribute: true, guidance: "Verify expiration date manually." } }];
        if (reviewEl) {
          reviewEl.innerHTML = `
            <form id="sj-catalog-confirm" style="display:grid;gap:12px;padding:16px;border:1.5px solid #a7d0be;border-radius:14px;background:#f4f9f6">
              <strong>Review &amp; Confirm Detected Items (Updates Main Inventory)</strong>
              ${items.map((it, idx) => {
                const sf = it.safety || {};
                const badgeCls = sf.can_distribute === false ? "pill urgent" : (sf.safety_status === "past_best_by_ok" || sf.safety_status === "expiring_soon" ? "pill low-stock" : "pill fulfilled");
                return `<div style="display:grid;gap:6px;padding:10px;background:#fff;border:1px solid #dce4df;border-radius:10px">
                  <div style="display:flex;gap:8px;flex-wrap:wrap">
                    <input name="name_${idx}" value="${it.item_name}" required style="flex:2;min-width:160px">
                    <input name="qty_${idx}" type="number" min="1" step="1" value="${it.quantity}" required style="width:90px">
                    <input name="unit_${idx}" value="${it.unit || "units"}" style="width:100px">
                  </div>
                  <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;font-size:13.5px">
                    <span class="${badgeCls}">${sf.badge || "Check Label"}</span>
                    <span class="muted">${it.printed_date ? `${(it.date_label_type || "date").replace("_", " ").toUpperCase()}: ${it.printed_date}` : "No printed date read"} · ${sf.guidance || ""}</span>
                  </div>
                </div>`;
              }).join("")}
              <div class="actions" style="margin-top:0">
                <button type="submit">Confirm &amp; Add to Inventory</button>
              </div>
            </form>`;
          document.getElementById("sj-catalog-confirm")?.addEventListener("submit", async (ce) => {
            ce.preventDefault();
            const cfd = new FormData(ce.target);
            const confirmed = items.map((_, idx) => ({
              item_name: String(cfd.get(`name_${idx}`) || "").trim(),
              quantity: Number(cfd.get(`qty_${idx}`) || 0),
              unit: String(cfd.get(`unit_${idx}`) || "units").trim(),
            }));
            const saved = await sjFetch("/ai/catalog/confirm", {
              method: "POST",
              body: JSON.stringify({ items: confirmed, image_ref: data.image_ref || "" }),
            });
            stopCamera();
            closeModal();
            showToast(`Added ${saved.items_added} scanned item(s) to Inventory!`);
            if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
          });
        }
      } catch (err) {
        if (reviewEl) reviewEl.innerHTML = `<div class="ui-state state-error">${err.message}</div>`;
        showToast(err.message);
      }
    }

    snapBtn?.addEventListener("click", () => {
      if (!videoEl || !videoEl.videoWidth) {
        showToast("Camera is still starting — try again in a second.");
        return;
      }
      const canvas = document.getElementById("sj-cam-canvas");
      canvas.width = videoEl.videoWidth;
      canvas.height = videoEl.videoHeight;
      canvas.getContext("2d").drawImage(videoEl, 0, 0, canvas.width, canvas.height);
      const dataUrl = canvas.toDataURL("image/jpeg", 0.9);
      processCapturedImage(dataUrl, "camera-snap.jpg", "image/jpeg");
    });

    document.getElementById("sj-cam-file")?.addEventListener("change", (ev) => {
      const file = ev.target.files && ev.target.files[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => processCapturedImage(String(reader.result || ""), file.name || "upload.jpg", file.type || "image/jpeg");
      reader.readAsDataURL(file);
    });
  }

  async function openReconciledReport() {
    try {
      const rep = await sjFetch("/reports/summary");
      openModal(
        "Reconciled Pantry Report",
        `<div style="display:grid;gap:8px">
          <div><strong>Unique Households Served:</strong> ${rep.households.unique_households}</div>
          <div><strong>Total Visits:</strong> ${rep.households.total_visits}</div>
          <div><strong>Total Individuals Served:</strong> ${rep.households.total_individuals_served}</div>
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

  window.HarborlightStJosephsUI = {
    openStJosephsHub,
    openAiDraftForm,
    openBagsForm,
    openDeliveryForm,
    openExpenseForm,
    openContactForm,
    openReceiveFoodForm,
    printNeedsList,
    printNeighborProxyForm,
  };
})();
