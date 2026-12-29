/* Harborlight Smart Workflows — Shared Flow Runner, Help Layer & Guided 3-4 Tap Tasks
 * Implements SM-00 (Tap/Time Instrumentation), SM-01 (Flow Runner + 10s Undo),
 * SM-02 (Assist Engine UI + Kill Switches), SM-03..SM-10, SM-11 (Help Layer), SM-12, SM-13.
 */
(function () {
  "use strict";

  const ASSIST_CACHE_KEY = "hl_assist_cache_v1";
  try {
    localStorage.removeItem("hl_practice_mode");
  } catch (_) {}

  // -------------------------------------------------------------------------
  // Helpers: API, Offline Cache, Escaping, Speech (Device Voice Only)
  // -------------------------------------------------------------------------

  function esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  async function assistFetch(path, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && typeof window.__hlGetCsrfToken === "function") {
      const tok = window.__hlGetCsrfToken();
      if (tok && !headers["X-CSRF-Token"]) headers["X-CSRF-Token"] = tok;
    }
    const url = path.startsWith("/api/") ? path : `/api/assist${path}`;
    try {
      const res = await fetch(url, Object.assign({ credentials: "same-origin" }, options, { headers }));
      const data = await res.json().catch(() => ({}));
      if (res.status === 403 && !options._csrfRetried && String(data.detail || "").toLowerCase().includes("csrf") && typeof window.__hlRefreshCsrfToken === "function") {
        const fresh = await window.__hlRefreshCsrfToken();
        if (fresh) {
          return assistFetch(path, Object.assign({}, options, { _csrfRetried: true, headers: Object.assign({}, options.headers || {}, { "X-CSRF-Token": fresh }) }));
        }
      }
      if (!res.ok) {
        throw new Error(data.detail || "Something did not go through. Please try again or tap Back.");
      }
      if (method === "GET") {
        try {
          const cache = JSON.parse(localStorage.getItem(ASSIST_CACHE_KEY) || "{}");
          cache[url] = { ts: Date.now(), data };
          localStorage.setItem(ASSIST_CACHE_KEY, JSON.stringify(cache));
        } catch (_) {}
      }
      return data;
    } catch (err) {
      if (method === "GET") {
        try {
          const cache = JSON.parse(localStorage.getItem(ASSIST_CACHE_KEY) || "{}");
          if (cache[url] && cache[url].data) {
            return Object.assign({ _from_offline_cache: true }, cache[url].data);
          }
        } catch (_) {}
      }
      throw err;
    }
  }

  function speakText(text) {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      showNotice("Read aloud is not supported on this device browser.");
      return;
    }
    try {
      window.speechSynthesis.cancel();
      const utter = new SpeechSynthesisUtterance(String(text || "").trim());
      utter.rate = 0.92;
      window.speechSynthesis.speak(utter);
    } catch (_) {
      showNotice("Could not start voice reading. Try again.");
    }
  }

  function showNotice(msg, isError = false) {
    const el = document.getElementById("toast");
    if (el) {
      el.textContent = msg;
      el.className = "toast show";
      clearTimeout(el._smTimer);
      el._smTimer = setTimeout(() => { el.className = ""; }, 4000);
    }
    const modal = document.getElementById("modal");
    const body = document.getElementById("modal-content");
    if (modal && modal.open && body) {
      let banner = document.getElementById("sm-modal-notice");
      if (!banner) {
        banner = document.createElement("div");
        banner.id = "sm-modal-notice";
        banner.setAttribute("role", "alert");
        banner.style.cssText = "margin:0 0 12px 0;padding:10px 14px;border-radius:10px;font-size:14px;font-weight:600;";
        body.prepend(banner);
      }
      banner.style.background = isError ? "#fef2f2" : "#ecfdf5";
      banner.style.color = isError ? "#991b1b" : "#065f46";
      banner.style.border = isError ? "1px solid #fecaca" : "1px solid #a7f3d0";
      banner.textContent = msg;
      banner.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function invalidateAssistCache(prefix) {
    try {
      const cache = JSON.parse(localStorage.getItem(ASSIST_CACHE_KEY) || "{}");
      for (const k of Object.keys(cache)) {
        if (!prefix || k.includes(prefix)) delete cache[k];
      }
      localStorage.setItem(ASSIST_CACHE_KEY, JSON.stringify(cache));
    } catch (_) {}
  }

  // -------------------------------------------------------------------------
  // SM-01: 10-Second Undo Bar
  // -------------------------------------------------------------------------

  function showUndoBar(message, undoToken, onUndone) {
    document.getElementById("sm-undo-bar")?.remove();
    const bar = document.createElement("div");
    bar.id = "sm-undo-bar";
    bar.className = "sm-undo-bar";
    bar.setAttribute("role", "status");
    bar.setAttribute("aria-live", "polite");
    let remaining = 10;
    bar.innerHTML = `
      <span class="sm-undo-msg">${esc(message)}</span>
      <button type="button" class="sm-undo-btn" id="sm-undo-action">Undo (<span id="sm-undo-sec">10</span>s)</button>
    `;
    document.body.appendChild(bar);

    const timer = setInterval(() => {
      remaining -= 1;
      const secEl = document.getElementById("sm-undo-sec");
      if (secEl) secEl.textContent = String(Math.max(0, remaining));
      if (remaining <= 0) {
        clearInterval(timer);
        bar.remove();
      }
    }, 1000);

    document.getElementById("sm-undo-action")?.addEventListener("click", async () => {
      clearInterval(timer);
      if (!undoToken) {
        bar.remove();
        if (typeof onUndone === "function") onUndone();
        return;
      }
      try {
        await assistFetch(`/undo/${encodeURIComponent(undoToken)}`, { method: "POST", body: "{}" });
        bar.remove();
        showNotice("Undone — nothing was changed.");
        if (typeof window.__hlRefreshView === "function") window.__hlRefreshView();
        if (typeof onUndone === "function") onUndone();
      } catch (_) {
        bar.remove();
        showNotice("Could not undo automatically. Open the list to edit or remove.");
      }
    });
  }

  // -------------------------------------------------------------------------
  // SM-11: Context-Aware Help Layer
  // -------------------------------------------------------------------------

  const SCREEN_HELP = {
    home: "Tap the big green button for the task you want to do, such as New visit or Receive donation. Use the tiles below to jump straight to any section.",
    households: "Type a neighbor's name or the last 4 digits of their phone number to check them in. If it is their first visit, tap Add Household and enter their name, ZIP code, and household size.",
    inventory: "Check Today's Pull List at the top to see which food should go out first. Tap Receive Donation to log new items or Write Off for expired items.",
    distribution: "Review the weekday bag forecast and build bags at the bag station. Record pickups or neighbor helper visits with one tap.",
    volunteers: "See home deliveries waiting for a driver and today's volunteer schedule. Drivers only see their own delivery stops.",
    reports: "Tap Make this month's report to check for any missing ZIP codes and download your partner food bank report. You can also snap a photo of any receipt here.",
    contacts: "Search for a donor, supplier, or partner pantry, then tap Call, Text, or Email. Harborlight prepares a draft message for you to review before sending.",
    settings: "Manage Smart Suggestions kill switches and volunteer roles here. Any smart suggestion rule can be paused or put in shadow mode at any time.",
  };

  // Help modal removed — 2-step flows keep every task self-explanatory.

  // -------------------------------------------------------------------------
  // SM-01: Shared Flow Runner (One Question Per Screen + Tap & Time Counter)
  // -------------------------------------------------------------------------

  class FlowRunner {
    constructor(config) {
      this.flowName = config.flowName;
      this.title = config.title;
      this.steps = config.steps || [];
      this.state = Object.assign({}, config.initialState || {});
      this.stepIndex = 0;
      this.taps = 1; // Opening the flow counts as tap 1
      this.startedAt = Date.now();
      this.helpUsed = false;
    }

    start() {
      this.renderStep();
    }

    countTap() {
      this.taps += 1;
    }

    renderStep() {
      const step = this.steps[this.stepIndex];
      const modal = document.getElementById("modal");
      const body = document.getElementById("modal-content");
      if (!modal || !body || !step) return;

      const totalSteps = this.steps.length;
      const stepNum = this.stepIndex + 1;

      body.innerHTML = `
        <div class="sm-flow" data-flow="${esc(this.flowName)}">
          <div class="sm-flow-header">
            <span class="sm-step-pill">Step ${stepNum} of ${totalSteps}</span>
          </div>
          <h2 id="modal-title" class="sm-flow-question">${esc(step.question)}</h2>
          <div id="sm-flow-body"></div>
          <div class="sm-flow-footer">
            <div style="display:flex;gap:8px;flex-wrap:wrap">
              ${this.stepIndex > 0 ? `<button type="button" class="secondary" id="sm-flow-back">&larr; Back</button>` : ""}
            </div>
            <div id="sm-flow-primary-slot"></div>
          </div>
        </div>
      `;
      if (typeof modal.showModal === "function" && !modal.open) modal.showModal();

      document.getElementById("sm-flow-back")?.addEventListener("click", () => {
        this.stepIndex = Math.max(0, this.stepIndex - 1);
        this.renderStep();
      });
      document.getElementById("sm-flow-home")?.addEventListener("click", () => {
        modal.close();
        location.hash = "#home";
      });

      const bodySlot = document.getElementById("sm-flow-body");
      const primarySlot = document.getElementById("sm-flow-primary-slot");
      step.render(bodySlot, primarySlot, this);
    }

    next() {
      this.countTap();
      if (this.stepIndex + 1 < this.steps.length) {
        this.stepIndex += 1;
        this.renderStep();
      }
    }

    finish(summaryHtml, undoToken) {
      const durationMs = Date.now() - this.startedAt;
      assistFetch("/telemetry", {
        method: "POST",
        body: JSON.stringify({
          flow_name: this.flowName,
          taps: this.taps,
          duration_ms: durationMs,
          completed: true,
          practiced: false,
          help_used: this.helpUsed,
          screen_name: this.flowName,
        }),
      }).catch(() => {});

      const modal = document.getElementById("modal");
      if (modal && modal.open) modal.close();
      const plainSummary = String(summaryHtml || "Saved!")
        .replace(/<[^>]+>/g, " ")
        .replace(/\s+/g, " ")
        .trim();
      showNotice(plainSummary || "Saved!");
      if (undoToken) {
        showUndoBar("Saved. Made a mistake?", undoToken);
      }
      invalidateAssistCache("/intake/suggest");
      if (typeof window.__hlRefreshView === "function") {
        try { window.__hlRefreshView(); } catch (_) {}
      }
    }
  }

  // -------------------------------------------------------------------------
  // SM-03: Guided 3-Tap Returning Neighbor Check-In & 4-Tap New Neighbor
  // -------------------------------------------------------------------------

  async function openSmartIntakeFlow() {
    let data = { expected_today: [], recent_visitors: [], matches: [], duplicate_warnings: [] };
    try {
      const cache = JSON.parse(localStorage.getItem(ASSIST_CACHE_KEY) || "{}");
      if (cache["/api/assist/intake/suggest"]?.data) data = cache["/api/assist/intake/suggest"].data;
    } catch (_) {}
    // Refresh in background after opening modal instantaneously
    assistFetch("/intake/suggest").then((fresh) => {
      if (fresh && runner && runner.stepIndex === 0) {
        runner.state.searchData = fresh;
        if (typeof runner._refreshIntakeList === "function") runner._refreshIntakeList(fresh);
      }
    }).catch(() => {});

    const runner = new FlowRunner({
      flowName: "returning_checkin",
      title: "New Visit",
      initialState: { chosen: null, searchData: data },
      steps: [
        {
          question: "Who is here today?",
          helpText: "Tap the neighbor's name if you see them below, or type their name or last 4 phone digits. If it is their first visit, tap Add New Neighbor.",
          render(bodySlot, primarySlot, flow) {
            bodySlot.innerHTML = `
              <input id="sm-intake-q" type="search" placeholder="Type name or last 4 phone digits…" autocomplete="off" style="font-size:17px;min-height:50px;margin-bottom:12px">
              <div id="sm-intake-dup" aria-live="polite"></div>
              <div id="sm-intake-list" style="display:grid;gap:8px;max-height:320px;overflow:auto"></div>
            `;
            primarySlot.innerHTML = `<button type="button" class="secondary" id="sm-new-neighbor-btn">First time? Add New Neighbor</button>`;
            document.getElementById("sm-new-neighbor-btn")?.addEventListener("click", () => openSmartNewNeighborFlow());

            const listEl = document.getElementById("sm-intake-list");
            const dupEl = document.getElementById("sm-intake-dup");
            const inputEl = document.getElementById("sm-intake-q");

            function renderList(payload) {
              const expected = payload.expected_today || [];
              const recent = payload.recent_visitors || [];
              const dups = payload.duplicate_warnings || [];
              dupEl.innerHTML = dups.length
                ? `<div class="sm-callout sm-callout--warn"><strong>Same person?</strong> ${esc(dups[0].question)} <span class="muted">${esc(dups[0].reason)}</span></div>`
                : "";

              let html = "";
              if (expected.length) {
                html += `<div class="sm-section-label">Expected today</div>`;
                html += expected.map((h) => renderNeighborRow(h)).join("");
              }
              if (recent.length) {
                html += `<div class="sm-section-label">Recent visitors</div>`;
                html += recent.map((h) => renderNeighborRow(h)).join("");
              }
              if (!html) {
                html = `<p class="muted">No matching neighbor found. Tap <strong>First time? Add New Neighbor</strong> below.</p>`;
              }
              listEl.innerHTML = html;
              listEl.querySelectorAll("[data-pick-hh]").forEach((btn) => {
                btn.addEventListener("click", () => {
                  const id = Number(btn.dataset.pickHh);
                  const all = expected.concat(recent);
                  flow.state.chosen = all.find((x) => Number(x.id) === id);
                  flow.next();
                });
              });
            }

            function renderNeighborRow(h) {
              return `
                <button type="button" class="sm-choice-card" data-pick-hh="${h.id}">
                  <div>
                    <strong style="font-size:17px">${esc(h.name)}</strong>
                    <div class="muted" style="font-size:14px">${esc(h.reason)}</div>
                  </div>
                  <span class="sm-choice-cta">Select &rsaquo;</span>
                </button>
              `;
            }

            flow._refreshIntakeList = renderList;
            renderList(flow.state.searchData);
            let debounce = null;
            inputEl?.addEventListener("input", () => {
              clearTimeout(debounce);
              debounce = setTimeout(async () => {
                const q = inputEl.value.trim();
                try {
                  const res = await assistFetch(`/intake/suggest?q=${encodeURIComponent(q)}`);
                  renderList(res);
                } catch (_) {}
              }, 180);
            });
            inputEl?.focus();
          },
        },
        {
          question: "Confirm today's visit",
          helpText: "Check the household size and bag size we filled in for you, then tap Check in. You can change any number first.",
          render(bodySlot, primarySlot, flow) {
            const h = flow.state.chosen || { name: "Neighbor", usual_household_size: 1, suggested_bag_size: "Standard Household Bag", usual_helper: "", reason: "", staff_reminders: [] };
            const remindersHtml = (h.staff_reminders || []).length
              ? `<div class="sm-callout sm-callout--info">${esc(h.staff_reminders[0])}</div>`
              : "";
            const defaultSize = Math.max(1, Number(h.usual_household_size || 1));
            bodySlot.innerHTML = `
              <div class="sm-suggestion-reason">${esc(h.reason || "Pilot rule: 1 bag per person in household (adjustable).")}</div>
              ${remindersHtml}
              <div class="fields" style="margin-top:10px">
                <label class="wide">Neighbor<input type="text" value="${esc(h.name)}" readonly></label>
                <label>People in household<input id="sm-ci-size" type="number" min="1" value="${defaultSize}"></label>
                <label>Household bags<input id="sm-ci-bags" type="number" min="1" max="50" value="${defaultSize}"></label>
                <label class="wide">Bag type<input id="sm-ci-bag" type="text" value="${esc(h.suggested_bag_size || "Standard Household Bag")}"></label>
                <label class="wide">Helper picking up (optional)<input id="sm-ci-helper" type="text" value="${esc(h.usual_helper || "")}" placeholder="Leave blank if neighbor is here in person"></label>
              </div>
            `;
            const ciSizeEl = document.getElementById("sm-ci-size");
            const ciBagsEl = document.getElementById("sm-ci-bags");
            let ciBagsManual = false;
            ciBagsEl?.addEventListener("input", () => { ciBagsManual = true; });
            ciSizeEl?.addEventListener("input", () => {
              if (!ciBagsManual && ciBagsEl) {
                ciBagsEl.value = String(Math.max(1, Number(ciSizeEl.value || 1)));
              }
            });
            primarySlot.innerHTML = `<button type="button" id="sm-ci-confirm">Check in</button>`;
            document.getElementById("sm-ci-confirm")?.addEventListener("click", async () => {
              const btn = document.getElementById("sm-ci-confirm");
              if (btn && btn.disabled) return;
              flow.countTap();
              const size = Math.max(1, Number(document.getElementById("sm-ci-size")?.value || h.usual_household_size || 1));
              const bags = Math.max(1, Number(document.getElementById("sm-ci-bags")?.value || 1));
              const bag = (document.getElementById("sm-ci-bag")?.value || "Standard Household Bag").trim() || "Standard Household Bag";
              const helper = (document.getElementById("sm-ci-helper")?.value || "").trim();
              if (btn) { btn.disabled = true; btn.textContent = "Checking in…"; }
              try {
                let undoToken = null;
                if (h.source === "sj_households" && h.id) {
                  try {
                    const res = await assistFetch("/api/st-josephs/visits", {
                      method: "POST",
                      body: JSON.stringify({
                        household_id: Number(h.id),
                        individuals_served: size,
                        package_type: bag,
                        package_quantity: bags,
                        service_method: helper ? "authorized_neighbor" : "in_person",
                      }),
                    });
                    const u = await assistFetch("/undo/register", {
                      method: "POST",
                      body: JSON.stringify({ target_table: "sj_visits", target_id: String(res.id || ""), undo_action: "delete" }),
                    }).catch(() => ({}));
                    undoToken = u.undo_token || null;
                  } catch (visitErr) {
                    // Fallback if cached sj_households id is stale: record via give-bags endpoint
                    if (String(visitErr.message || "").toLowerCase().includes("not found")) {
                      await assistFetch("/api/st-josephs/give-bags", {
                        method: "POST",
                        body: JSON.stringify({
                          household_name: h.name || "Neighbor",
                          household_size: size,
                          bag_quantity: bags,
                          representative_name: helper,
                          note: bag,
                        }),
                      });
                    } else {
                      throw visitErr;
                    }
                  }
                } else {
                  await assistFetch("/api/st-josephs/give-bags", {
                    method: "POST",
                    body: JSON.stringify({
                      request_id: h.id ? Number(h.id) : null,
                      household_name: h.name || "Neighbor",
                      household_size: size,
                      bag_quantity: bags,
                      representative_name: helper,
                      note: bag,
                    }),
                  });
                }
                const bagWord = bags === 1 ? "household bag" : "household bags";
                flow.finish(`Checked in <strong>${esc(h.name)}</strong> (${bags} ${bagWord}).`, undoToken);
              } catch (err) {
                if (btn) { btn.disabled = false; btn.textContent = "Check in"; }
                showNotice(err.message || "Could not complete check-in. Please try again.", true);
              }
            });
          },
        },
      ],
    });
    runner.start();
  }

  function openSmartNewNeighborFlow() {
    const runner = new FlowRunner({
      flowName: "new_neighbor",
      title: "Add New Neighbor",
      initialState: { name: "", zip: "", county: "San Bernardino", city: "", size: 2 },
      steps: [
        {
          question: "What is the neighbor's name?",
          helpText: "Type their first and last name, then tap Next.",
          render(bodySlot, primarySlot, flow) {
            bodySlot.innerHTML = `<label>Full name<input id="sm-nn-name" type="text" value="${esc(flow.state.name)}" placeholder="Example: Maria Lopez" style="font-size:18px;min-height:52px" required></label>`;
            primarySlot.innerHTML = `<button type="button" id="sm-nn-next1">Next &rsaquo;</button>`;
            const inp = document.getElementById("sm-nn-name");
            inp?.focus();
            document.getElementById("sm-nn-next1")?.addEventListener("click", () => {
              const v = (inp?.value || "").trim();
              if (!v) { showNotice("Please enter the neighbor's name."); return; }
              flow.state.name = v;
              flow.next();
            });
          },
        },
        {
          question: "Household details & bags today",
          helpText: "Enter their 5-digit ZIP code, how many people are in the household, and how many household bags they are getting today.",
          render(bodySlot, primarySlot, flow) {
            const initSize = Math.max(1, Number(flow.state.size || 1));
            const initBags = flow.state.bags != null ? flow.state.bags : initSize;
            bodySlot.innerHTML = `
              <div class="fields">
                <label class="wide">5-digit ZIP code<input id="sm-nn-zip" type="text" inputmode="numeric" maxlength="5" value="${esc(flow.state.zip)}" placeholder="92315" style="font-size:18px;min-height:52px"></label>
                <label>People in household<input id="sm-nn-size" type="number" min="1" value="${initSize}" style="font-size:18px;min-height:52px"></label>
                <label>Household bags today<input id="sm-nn-bags" type="number" min="0" max="50" value="${initBags}" style="font-size:18px;min-height:52px"></label>
                <div class="wide muted" id="sm-nn-zip-info" aria-live="polite">Pilot rule: 1 bag per person · County updates from ZIP · Set bags to 0 if registering only.</div>
              </div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-nn-save">Save &amp; Check in</button>`;
            const zipEl = document.getElementById("sm-nn-zip");
            const sizeEl = document.getElementById("sm-nn-size");
            const bagsEl = document.getElementById("sm-nn-bags");
            const saveBtnEl = document.getElementById("sm-nn-save");
            const infoEl = document.getElementById("sm-nn-zip-info");
            let nnBagsManual = false;
            const syncSaveLabel = () => {
              const b = Math.max(0, Number(bagsEl?.value || 0));
              if (saveBtnEl) saveBtnEl.textContent = b === 0 ? "Save Neighbor" : "Save & Check in";
            };
            bagsEl?.addEventListener("input", () => { nnBagsManual = true; syncSaveLabel(); });
            sizeEl?.addEventListener("input", () => {
              if (!nnBagsManual && bagsEl) {
                bagsEl.value = String(Math.max(1, Number(sizeEl.value || 1)));
                syncSaveLabel();
              }
            });
            syncSaveLabel();
            zipEl?.focus();
            zipEl?.addEventListener("input", async () => {
              const z = zipEl.value.replace(/\D/g, "").slice(0, 5);
              if (z.length === 5) {
                try {
                  const res = await assistFetch(`/zip/${z}`);
                  flow.state.county = res.county || "San Bernardino";
                  flow.state.city = res.city || "";
                  if (infoEl) infoEl.textContent = `${res.city ? res.city + ", " : ""}${flow.state.county} County — ${res.reason}`;
                } catch (_) {}
              }
            });
            document.getElementById("sm-nn-save")?.addEventListener("click", async () => {
              flow.countTap();
              const rawZip = (zipEl?.value || "").replace(/\D/g, "").slice(0, 5);
              if (rawZip && rawZip.length !== 5) {
                showNotice("Please enter a 5-digit ZIP code (for example, 92315).");
                zipEl?.focus();
                return;
              }
              const z = rawZip || "92315";
              const sz = Math.max(1, Number(document.getElementById("sm-nn-size")?.value || 1));
              const bags = Math.max(0, Number(bagsEl?.value ?? 1));
              flow.state.zip = z;
              flow.state.size = sz;
              flow.state.bags = bags;
              const saveBtn = document.getElementById("sm-nn-save");
              if (saveBtn) { saveBtn.disabled = true; saveBtn.textContent = "Saving…"; }
              try {
                // 1. Save to canonical Harborlight requests/households table (works on SQLite + Postgres)
                const coreRes = await assistFetch("/api/requests", {
                  method: "POST",
                  body: JSON.stringify({
                    name: flow.state.name,
                    household: sz,
                    need: "Standard Household Bag",
                    urgency: "Standard",
                    notes: `County: ${flow.state.county} · ZIP: ${z}`,
                  }),
                });
                // 2. Sync to St. Joseph's households table for ZIP/county reporting
                await assistFetch("/api/st-josephs/households", {
                  method: "POST",
                  body: JSON.stringify({
                    primary_contact: flow.state.name,
                    county: flow.state.county,
                    zip_code: z,
                    household_size: sz,
                  }),
                }).catch(() => {});
                // 3. If giving bags today, record the distribution & automatically deduct this week's bag items from inventory
                if (bags > 0) {
                  await assistFetch("/api/st-josephs/give-bags", {
                    method: "POST",
                    body: JSON.stringify({
                      request_id: coreRes.id ? Number(coreRes.id) : null,
                      household_name: flow.state.name,
                      household_size: sz,
                      bag_quantity: bags,
                      note: `New neighbor intake · ZIP ${z}`,
                    }),
                  });
                }
                const u = await assistFetch("/undo/register", {
                  method: "POST",
                  body: JSON.stringify({ target_table: "requests", target_id: String(coreRes.id || ""), undo_action: "delete" }),
                }).catch(() => ({}));
                const bagWord = bags === 1 ? "household bag" : "household bags";
                const doneMsg = bags > 0
                  ? `Checked in <strong>${esc(flow.state.name)}</strong> (${bags} ${bagWord}).`
                  : `Added <strong>${esc(flow.state.name)}</strong> (registered, no bags given today).`;
                flow.finish(doneMsg, u.undo_token || null);
              } catch (err) {
                if (saveBtn) { saveBtn.disabled = false; syncSaveLabel(); }
                showNotice(err.message);
              }
            });
          },
        },
      ],
    });
    runner.start();
  }

  // -------------------------------------------------------------------------
  // SM-04: Guided 4-Tap Receive Donation
  // -------------------------------------------------------------------------

  async function openSmartDonationFlow() {
    let data = { suggested_donors: [], storage_suggestion: { location: "Pantry", reason: "" }, shelf_life: {} };
    try {
      const cache = JSON.parse(localStorage.getItem(ASSIST_CACHE_KEY) || "{}");
      if (cache["/api/assist/donations/suggest"]?.data) data = cache["/api/assist/donations/suggest"].data;
    } catch (_) {}
    if (!Array.isArray(data.suggested_donors) || data.suggested_donors.length === 0) {
      try {
        const fresh = await assistFetch("/donations/suggest");
        if (fresh) data = fresh;
      } catch (_) {}
    } else {
      assistFetch("/donations/suggest").catch(() => {});
    }

    const runner = new FlowRunner({
      flowName: "receive_donation",
      title: "Receive Donation",
      initialState: { donor: "", item: "", category: "Canned Goods", qty: 12, expDate: "", location: "Pantry", donors: data.suggested_donors || [] },
      steps: [
        {
          question: "Who is donating today?",
          helpText: "Tap a regular donor below, or type a new donor name and tap Next.",
          render(bodySlot, primarySlot, flow) {
            const buttons = (flow.state.donors || []).map((d) => `
              <button type="button" class="sm-choice-card" data-pick-donor="${esc(d.donor_name)}">
                <div>
                  <strong>${esc(d.donor_name)}</strong>
                  <div class="muted" style="font-size:14px">${esc(d.reason)}</div>
                </div>
                <span class="sm-choice-cta">Select &rsaquo;</span>
              </button>
            `).join("");
            bodySlot.innerHTML = `
              <div style="display:grid;gap:8px;margin-bottom:12px">${buttons || '<p class="muted">No regular donors recorded yet — type a name below.</p>'}</div>
              <label>Or type a new donor name<input id="sm-don-new" type="text" placeholder="Example: Smith Market"></label>
            `;
            primarySlot.innerHTML = `<button type="button" class="secondary" id="sm-don-paste-codes">Paste Shop Codes</button><button type="button" id="sm-don-next1">Next &rsaquo;</button>`;
            document.getElementById("sm-don-paste-codes")?.addEventListener("click", () => openSmartPasteCodesFlow());
            bodySlot.querySelectorAll("[data-pick-donor]").forEach((btn) => {
              btn.addEventListener("click", () => {
                flow.state.donor = btn.dataset.pickDonor;
                flow.next();
              });
            });
            document.getElementById("sm-don-next1")?.addEventListener("click", () => {
              const name = (document.getElementById("sm-don-new")?.value || "").trim();
              if (!name) { showNotice("Choose a donor or type their name."); return; }
              flow.state.donor = name;
              flow.next();
            });
          },
        },
        {
          question: "What did they bring?",
          helpText: "Tap one of their usual items or type the item name and count. Harborlight checks recalls and suggests where to put it.",
          render(bodySlot, primarySlot, flow) {
            const matchedDonor = (flow.state.donors || []).find((d) => d.donor_name === flow.state.donor);
            const usualBtns = (matchedDonor?.usual_items || []).map((u) => `
              <button type="button" class="secondary sm-chip-btn" data-usual-item="${esc(u.item_name)}" data-usual-qty="${u.typical_qty}">+ ${esc(u.item_name)} (${u.typical_qty})</button>
            `).join("");
            bodySlot.innerHTML = `
              ${usualBtns ? `<div class="sm-section-label">Usually brings</div><div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px">${usualBtns}</div>` : ""}
              <div class="fields">
                <label>Item name<input id="sm-don-item" type="text" value="${esc(flow.state.item)}" placeholder="Example: Canned Soup" required></label>
                <label>Category<select id="sm-don-cat"><option>Canned Goods</option><option>Dry Goods</option><option>Produce</option><option>Dairy</option><option>Frozen</option><option>Bakery</option><option>General</option></select></label>
                <label>Count<input id="sm-don-qty" type="number" min="1" value="${flow.state.qty}"></label>
                <label>Expiration date (optional)<input id="sm-don-exp" type="date" value="${esc(flow.state.expDate)}"></label>
              </div>
              <div id="sm-don-check" style="margin-top:10px" aria-live="polite"></div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-don-save">Save Donation</button>`;

            const itemEl = document.getElementById("sm-don-item");
            const catEl = document.getElementById("sm-don-cat");
            const qtyEl = document.getElementById("sm-don-qty");
            const expEl = document.getElementById("sm-don-exp");
            const checkEl = document.getElementById("sm-don-check");
            const saveBtn = document.getElementById("sm-don-save");

            async function runSafetyAndLocationCheck() {
              const nm = (itemEl?.value || "").trim();
              const cat = catEl?.value || "General";
              const qty = Number(qtyEl?.value || 1);
              if (!nm) return;
              try {
                const res = await assistFetch(`/donations/suggest?donor=${encodeURIComponent(flow.state.donor)}&item_name=${encodeURIComponent(nm)}&category=${encodeURIComponent(cat)}&quantity=${qty}`);
                flow.state.location = res.storage_suggestion?.location || flow.state.location;
                if (!expEl.value && res.shelf_life?.suggested_expiration_date) {
                  expEl.value = res.shelf_life.suggested_expiration_date;
                }
                let notes = `<div class="sm-suggestion-reason">${esc(res.storage_suggestion?.reason || "")}</div>`;
                if (res.shelf_life?.perishable_must_ask) {
                  notes += `<div class="sm-callout sm-callout--warn">${esc(res.shelf_life.reason)}</div>`;
                }
                if (res.recall_alert?.stop_flow) {
                  notes = `<div class="sm-callout sm-callout--danger"><strong>${esc(res.recall_alert.message)}</strong> ${esc(res.recall_alert.reason)}</div>`;
                  if (saveBtn) saveBtn.disabled = true;
                } else if (saveBtn) {
                  saveBtn.disabled = false;
                }
                if (res.surplus_offer?.surplus_detected) {
                  notes += `<div class="sm-callout sm-callout--info"><strong>${esc(res.surplus_offer.message)}</strong> ${esc(res.surplus_offer.reason)}</div>`;
                }
                if (checkEl) checkEl.innerHTML = notes;
              } catch (_) {}
            }

            bodySlot.querySelectorAll("[data-usual-item]").forEach((btn) => {
              btn.addEventListener("click", () => {
                if (itemEl) itemEl.value = btn.dataset.usualItem;
                if (qtyEl) qtyEl.value = btn.dataset.usualQty;
                runSafetyAndLocationCheck();
              });
            });
            itemEl?.addEventListener("blur", runSafetyAndLocationCheck);
            catEl?.addEventListener("change", runSafetyAndLocationCheck);

            saveBtn?.addEventListener("click", async () => {
              if (saveBtn.disabled) return;
              flow.countTap();
              const nm = (itemEl?.value || "").trim();
              const qty = Math.max(1, Number(qtyEl?.value || 1));
              const cat = catEl?.value || "General";
              const exp = expEl?.value || "";
              if (!nm) { showNotice("Please enter or tap an item name."); return; }
              saveBtn.disabled = true;
              saveBtn.textContent = "Saving…";
              try {
                // Save to St. Joseph's lot ledger (backend automatically syncs core inventory shelves)
                const res = await assistFetch("/api/st-josephs/inventory/receive", {
                  method: "POST",
                  body: JSON.stringify({
                    source_type: "donated",
                    donor_or_vendor: flow.state.donor,
                    item_name: nm,
                    category: cat,
                    quantity: qty,
                    unit: "units",
                    storage_location: flow.state.location,
                    best_by_date: exp,
                  }),
                });
                const u = await assistFetch("/undo/register", {
                  method: "POST",
                  body: JSON.stringify({ target_table: "sj_inventory_lots", target_id: String(res.id || ""), undo_action: "delete" }),
                }).catch(() => ({}));
                flow.finish(`Saved ${qty} ${esc(nm)} from ${esc(flow.state.donor)}.`, u.undo_token || null);
              } catch (err) {
                saveBtn.disabled = false;
                saveBtn.textContent = "Save Donation";
                showNotice(err.message);
              }
            });
          },
        },
      ],
    });
    runner.start();
  }

  // -------------------------------------------------------------------------
  // SM-05: 2-Tap Use-First Pull List Modal
  // -------------------------------------------------------------------------

  async function openUseFirstModal() {
    let data = { pull_list: [], expired_items: [], rotating_count: {}, bag_readiness: {} };
    try { data = await assistFetch("/inventory/use-first"); } catch (_) {}
    const pullRows = (data.pull_list || []).map((p) => `
      <div class="sm-choice-card" style="cursor:default">
        <div>
          <strong>${esc(p.item_name)}</strong> (${p.available_quantity} ${esc(p.unit)})
          <div class="muted" style="font-size:14px">${esc(p.reason)}</div>
        </div>
        <span class="sm-step-pill">Put out ${p.suggested_pull_qty}</span>
      </div>
    `).join("") || `<p class="muted">No soonest-expiring lots right now — stock looks fresh.</p>`;

    const expRows = (data.expired_items || []).map((e) => `
      <div class="sm-callout sm-callout--danger" style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
        <div><strong>${esc(e.item_name)}</strong> (${e.available_quantity} ${esc(e.unit)}) — ${esc(e.reason)}</div>
        <a class="btn secondary" href="#inventory">Write off</a>
      </div>
    `).join("");

    const modal = document.getElementById("modal");
    const body = document.getElementById("modal-content");
    if (!modal || !body) return;
    body.innerHTML = `
      <h2 id="modal-title" style="margin-top:0">Put These Out First (Today's Pull List)</h2>
      <div class="sm-suggestion-reason">${esc(data.bag_readiness?.summary || "")}</div>
      <div class="sm-callout sm-callout--info" style="margin:10px 0"><strong>Weekly shelf count:</strong> ${esc(data.rotating_count?.prompt || "Count Shelf B today")} — <span class="muted">${esc(data.rotating_count?.reason || "")}</span></div>
      ${expRows}
      <div style="display:grid;gap:8px;margin-top:12px">${pullRows}</div>
      <div class="actions" style="margin-top:16px">
        <a class="btn" href="#inventory" data-close-modal>Open Full Inventory</a>
        <button type="button" class="secondary" data-close-modal>Close</button>
      </div>
    `;
    if (typeof modal.showModal === "function" && !modal.open) modal.showModal();
  }

  // -------------------------------------------------------------------------
  // SM-08: 3-Tap Monthly Partner Report Guide
  // -------------------------------------------------------------------------

  async function openSmartReportFlow() {
    let data = { ready_prompt: "This month's report is ready.", completeness: {}, change_explanation: "", totals: {} };
    try { data = await assistFetch("/reports/guide"); } catch (_) {}
    const runner = new FlowRunner({
      flowName: "monthly_report",
      title: "Monthly Partner Report",
      steps: [
        {
          question: data.ready_prompt || "Monthly report is ready to make",
          helpText: "Review the quick check below, then tap Print or Download Report.",
          render(bodySlot, primarySlot, flow) {
            const missingCount = Number(data.completeness?.missing_zip_count || 0);
            bodySlot.innerHTML = `
              <div class="sm-suggestion-reason">${esc(data.change_explanation || "")}</div>
              <div class="sm-callout ${missingCount ? "sm-callout--warn" : "sm-callout--info"}" style="margin:12px 0">
                <strong>Completeness check:</strong> ${esc(data.completeness?.prompt || "All records look complete.")}
              </div>
              <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px;margin-top:10px">
                <div class="card" style="padding:12px"><div class="label">Households</div><div class="metric">${data.totals?.households_this_month ?? 0}</div></div>
                <div class="card" style="padding:12px"><div class="label">People served</div><div class="metric">${data.totals?.individuals_this_month ?? 0}</div></div>
                <div class="card" style="padding:12px"><div class="label">Visits</div><div class="metric">${data.totals?.visits_this_month ?? 0}</div></div>
              </div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-rep-go">Open &amp; Download Report</button>`;
            document.getElementById("sm-rep-go")?.addEventListener("click", () => {
              flow.countTap();
              flow.finish(`Opened <strong>${esc(data.month_label || "this month's")}</strong> report for ${esc(data.partner || "Feeding America")}.`, null);
              location.hash = "#reports";
            });
          },
        },
      ],
    });
    runner.start();
  }

  // -------------------------------------------------------------------------
  // SM-02 & SM-13: Director Smart Suggestions & Quality Dashboard Modal
  // -------------------------------------------------------------------------

  async function openSmartQualityModal() {
    let quality = { rules: [], flows: [], help_button_use_by_screen: {} };
    let rulesMeta = { can_manage: false };
    try {
      [quality, rulesMeta] = await Promise.all([assistFetch("/quality"), assistFetch("/rules")]);
    } catch (_) {}

    const ruleRows = (quality.rules || []).map((r) => `
      <tr>
        <td><strong>${esc(r.title)}</strong><div class="muted" style="font-size:13px">Tier ${r.tier} · ${esc(r.task)}${r.flagged_for_tuning ? ' · <strong style="color:var(--danger)">Needs tuning</strong>' : ""}</div></td>
        <td>${r.acceptance_rate_pct != null ? `${r.acceptance_rate_pct}%` : "—"}</td>
        <td>${r.shown} / ${r.accepted} / ${r.dismissed}</td>
        <td>
          ${rulesMeta.can_manage
            ? `<button type="button" class="secondary sm-mini-btn" data-toggle-rule="${esc(r.rule_id)}" data-enabled="${r.enabled ? "1" : "0"}">${r.enabled ? "Turn Off" : "Turn On"}</button>
               <button type="button" class="secondary sm-mini-btn" data-toggle-shadow="${esc(r.rule_id)}" data-shadow="${r.shadow_mode ? "1" : "0"}">${r.shadow_mode ? "Exit Shadow" : "Shadow"}</button>`
            : (r.enabled ? (r.shadow_mode ? "Shadow" : "Active") : "Off")}
        </td>
      </tr>
    `).join("");

    const flowRows = (quality.flows || []).map((f) => `
      <tr>
        <td>${esc(f.label)}</td>
        <td>${f.target_taps} taps</td>
        <td>${f.median_taps != null ? `${f.median_taps} taps (${f.median_seconds}s)` : "No runs yet"}</td>
      </tr>
    `).join("");

    const modal = document.getElementById("modal");
    const body = document.getElementById("modal-content");
    if (!modal || !body) return;
    body.innerHTML = `
      <h2 id="modal-title" style="margin-top:0">Smart Suggestions &amp; Quality (Director Controls)</h2>
      <p class="muted">Every rule is explainable, offline-capable, and can be switched off or put in shadow mode without a deploy.</p>
      <h3 style="margin:14px 0 6px">Suggestion Rules (Shown / Accepted / Dismissed)</h3>
      <div class="table-wrap" tabindex="0"><table><thead><tr><th>Rule</th><th>Accept %</th><th>Stats</th><th>Control</th></tr></thead><tbody>${ruleRows}</tbody></table></div>
      <h3 style="margin:16px 0 6px">Tap Budget Progress</h3>
      <div class="table-wrap" tabindex="0"><table><thead><tr><th>Task</th><th>Target</th><th>Measured Median</th></tr></thead><tbody>${flowRows}</tbody></table></div>
      <div class="actions" style="margin-top:14px">
        <button type="button" class="secondary" id="sm-rebuild-btn">Rebuild Patterns from Records</button>
        <button type="button" data-close-modal>Close</button>
      </div>
    `;
    if (typeof modal.showModal === "function" && !modal.open) modal.showModal();

    body.querySelectorAll("[data-toggle-rule]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const rid = btn.dataset.toggleRule;
        const nextEnabled = btn.dataset.enabled !== "1";
        try {
          await assistFetch(`/rules/${encodeURIComponent(rid)}`, { method: "PATCH", body: JSON.stringify({ enabled: nextEnabled }) });
          showNotice(`Rule ${rid} ${nextEnabled ? "enabled" : "turned off"}.`);
          openSmartQualityModal();
        } catch (err) { showNotice(err.message); }
      });
    });
    body.querySelectorAll("[data-toggle-shadow]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const rid = btn.dataset.toggleShadow;
        const nextShadow = btn.dataset.shadow !== "1";
        try {
          await assistFetch(`/rules/${encodeURIComponent(rid)}`, { method: "PATCH", body: JSON.stringify({ shadow_mode: nextShadow }) });
          showNotice(`Rule ${rid} shadow mode ${nextShadow ? "ON" : "OFF"}.`);
          openSmartQualityModal();
        } catch (err) { showNotice(err.message); }
      });
    });
    document.getElementById("sm-rebuild-btn")?.addEventListener("click", async () => {
      try {
        const res = await assistFetch("/rebuild-patterns", { method: "POST", body: "{}" });
        showNotice(`Rebuilt patterns (${res.rebuilt?.households || 0} households, ${res.rebuilt?.donors || 0} donors).`);
      } catch (err) { showNotice(err.message); }
    });
  }

  // -------------------------------------------------------------------------
  // Topbar Help Layer Wiring & Global Exports
  // -------------------------------------------------------------------------

  // -------------------------------------------------------------------------
  // Additional 2-Step Guided Flows (Inventory Item, Volunteer, Contact)
  // -------------------------------------------------------------------------

  function openSmartAddItemFlow() {
    const runner = new FlowRunner({
      flowName: "add_inventory_item",
      title: "Add Food Item",
      initialState: { name: "", category: "Canned Goods", quantity: 10, unit: "units", reorder_at: 5, location: "Main Pantry" },
      steps: [
        {
          question: "What food item are you adding?",
          render(bodySlot, primarySlot, flow) {
            bodySlot.innerHTML = `
              <div class="fields">
                <label class="wide">Food item name<input id="sm-ai-name" type="text" value="${esc(flow.state.name)}" placeholder="Example: Canned Soup" style="font-size:18px;min-height:52px" required></label>
                <label class="wide">Category<select id="sm-ai-cat"><option>Canned Goods</option><option>Dry Goods</option><option>Produce</option><option>Dairy</option><option>Frozen</option><option>Bakery</option><option>General</option></select></label>
              </div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-ai-next">Next &rsaquo;</button>`;
            const inp = document.getElementById("sm-ai-name");
            inp?.focus();
            document.getElementById("sm-ai-next")?.addEventListener("click", () => {
              const v = (inp?.value || "").trim();
              if (!v) { showNotice("Please enter the food item name."); return; }
              flow.state.name = v;
              flow.state.category = document.getElementById("sm-ai-cat")?.value || "General";
              flow.next();
            });
          },
        },
        {
          question: "How much do we have?",
          render(bodySlot, primarySlot, flow) {
            bodySlot.innerHTML = `
              <div class="fields">
                <label>Quantity<input id="sm-ai-qty" type="number" min="0" value="${flow.state.quantity}" style="font-size:18px;min-height:52px"></label>
                <label>Unit<input id="sm-ai-unit" type="text" value="${esc(flow.state.unit)}" placeholder="cans, boxes, lbs"></label>
                <label>Low-stock alert<input id="sm-ai-reord" type="number" min="0" value="${flow.state.reorder_at}"></label>
              </div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-ai-save">Save Item</button>`;
            document.getElementById("sm-ai-save")?.addEventListener("click", async () => {
              flow.countTap();
              const qty = Number(document.getElementById("sm-ai-qty")?.value || 0);
              const unit = (document.getElementById("sm-ai-unit")?.value || "units").trim();
              const reorder = Number(document.getElementById("sm-ai-reord")?.value || 5);
              try {
                await assistFetch("/api/inventory", {
                  method: "POST",
                  body: JSON.stringify({ name: flow.state.name, category: flow.state.category, quantity: qty, unit, reorder_at: reorder, location: "Pantry" }),
                });
                flow.finish(`Added <strong>${qty} ${esc(unit)}</strong> of <strong>${esc(flow.state.name)}</strong>.`, null);
              } catch (err) {
                showNotice(err.message);
              }
            });
          },
        },
      ],
    });
    runner.start();
  }

  function openSmartAddVolunteerFlow() {
    const runner = new FlowRunner({
      flowName: "add_volunteer",
      title: "Add Volunteer",
      initialState: { name: "", role: "Food Distribution Volunteer", phone: "", email: "", availability: "" },
      steps: [
        {
          question: "Who is the volunteer?",
          render(bodySlot, primarySlot, flow) {
            bodySlot.innerHTML = `
              <div class="fields">
                <label class="wide">Full name<input id="sm-av-name" type="text" value="${esc(flow.state.name)}" placeholder="Example: Elena Ramirez" style="font-size:18px;min-height:52px" required></label>
                <label class="wide">Primary Role<select id="sm-av-role">
                  <option value="Food Distribution Volunteer">Food Distribution Volunteer</option>
                  <option value="Delivery Driver">Delivery Driver</option>
                  <option value="Warehouse / Inventory Volunteer">Warehouse / Inventory Volunteer</option>
                  <option value="Intake Volunteer">Intake Volunteer</option>
                </select></label>
              </div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-av-next">Next &rsaquo;</button>`;
            const inp = document.getElementById("sm-av-name");
            inp?.focus();
            document.getElementById("sm-av-next")?.addEventListener("click", () => {
              const v = (inp?.value || "").trim();
              if (!v) { showNotice("Please enter the volunteer's name."); return; }
              flow.state.name = v;
              flow.state.role = document.getElementById("sm-av-role")?.value || "Food Distribution Volunteer";
              flow.next();
            });
          },
        },
        {
          question: "Contact & when they can help",
          render(bodySlot, primarySlot, flow) {
            bodySlot.innerHTML = `
              <div class="fields">
                <label>Phone (optional)<input id="sm-av-phone" type="tel" value="${esc(flow.state.phone)}" placeholder="909-555-0100"></label>
                <label>Email (optional)<input id="sm-av-email" type="email" value="${esc(flow.state.email)}" placeholder="name@example.org"></label>
                <label class="wide">Availability (optional)<input id="sm-av-avail" type="text" value="${esc(flow.state.availability)}" placeholder="Example: Tue/Thu mornings"></label>
              </div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-av-save">Save Volunteer</button>`;
            document.getElementById("sm-av-save")?.addEventListener("click", async () => {
              flow.countTap();
              const phone = (document.getElementById("sm-av-phone")?.value || "").trim();
              const email = (document.getElementById("sm-av-email")?.value || "").trim();
              const availability = (document.getElementById("sm-av-avail")?.value || "").trim();
              try {
                await assistFetch("/api/people", {
                  method: "POST",
                  body: JSON.stringify({ name: flow.state.name, role: flow.state.role, phone, email, availability, skills: flow.state.role }),
                });
                flow.finish(`Added volunteer <strong>${esc(flow.state.name)}</strong> (${esc(flow.state.role)}).`, null);
              } catch (err) {
                showNotice(err.message);
              }
            });
          },
        },
      ],
    });
    runner.start();
  }

  function openSmartPasteCodesFlow(defaultDonor = "Stater Bros.") {
    const runner = new FlowRunner({
      flowName: "paste_shop_codes",
      title: "Paste Shop Serial Codes",
      initialState: { donor: defaultDonor, rawCodes: "", parsed: [] },
      steps: [
        {
          question: "Paste serial / barcode codes from the store",
          render(bodySlot, primarySlot, flow) {
            bodySlot.innerHTML = `
              <div style="display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px">
                <button type="button" class="secondary sm-chip-btn" data-pc-store="Stater Bros.">Stater Bros.</button>
                <button type="button" class="secondary sm-chip-btn" data-pc-store="Vons">Vons</button>
              </div>
              <div class="fields">
                <label class="wide">Store / Donor name<input id="sm-pc-donor" type="text" value="${esc(flow.state.donor)}" placeholder="Example: Stater Bros. or Vons" required></label>
                <label class="wide">Paste codes (one per line — e.g. 0016000275287 x 6 or code, item name, qty)<textarea id="sm-pc-raw" rows="6" placeholder="0016000275287, Cheerios Cereal, 6&#10;0041196910155 x 12">${esc(flow.state.rawCodes)}</textarea></label>
              </div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-pc-parse">Match Codes &rsaquo;</button>`;
            bodySlot.querySelectorAll("[data-pc-store]").forEach((b) => {
              b.addEventListener("click", () => {
                const inp = document.getElementById("sm-pc-donor");
                if (inp) inp.value = b.dataset.pcStore;
              });
            });
            document.getElementById("sm-pc-raw")?.focus();
            document.getElementById("sm-pc-parse")?.addEventListener("click", async () => {
              const donor = (document.getElementById("sm-pc-donor")?.value || "Stater Bros.").trim();
              const raw = (document.getElementById("sm-pc-raw")?.value || "").trim();
              if (!raw) { showNotice("Paste at least one serial or barcode code first."); return; }
              flow.state.donor = donor;
              flow.state.rawCodes = raw;
              try {
                const res = await assistFetch("/donations/parse-codes", {
                  method: "POST",
                  body: JSON.stringify({ donor_name: donor, raw_codes: raw }),
                });
                flow.state.parsed = res.items || [];
                if (!flow.state.parsed.length) { showNotice("No valid codes found."); return; }
                flow.next();
              } catch (err) {
                showNotice(err.message);
              }
            });
          },
        },
        {
          question: "Confirm items to add to shelves",
          render(bodySlot, primarySlot, flow) {
            const rows = (flow.state.parsed || []).map((it, idx) => `
              <div class="simple-row-card" style="padding:10px 12px;gap:10px;flex-wrap:wrap">
                <div style="flex:1;min-width:180px">
                  <div class="muted" style="font-size:12.5px">Code: <strong>${esc(it.code)}</strong> ${it.matched ? '<span class="pill active">Remembered</span>' : '<span class="pill pending">New code</span>'}</div>
                  <input type="text" data-pc-name="${idx}" value="${esc(it.item_name)}" placeholder="Enter item name (remembered next time)" style="margin-top:4px;min-height:40px">
                </div>
                <label style="width:90px;margin:0">Qty<input type="number" min="1" data-pc-qty="${idx}" value="${Number(it.quantity || 1)}" style="min-height:40px"></label>
              </div>
            `).join("");
            bodySlot.innerHTML = `<div style="display:grid;gap:8px;max-height:340px;overflow:auto">${rows}</div>`;
            primarySlot.innerHTML = `<button type="button" id="sm-pc-commit">Save Donation</button>`;
            document.getElementById("sm-pc-commit")?.addEventListener("click", async () => {
              flow.countTap();
              const items = (flow.state.parsed || []).map((it, idx) => {
                const nm = (bodySlot.querySelector(`[data-pc-name="${idx}"]`)?.value || "").trim() || `Item ${it.code}`;
                const qty = Math.max(1, Number(bodySlot.querySelector(`[data-pc-qty="${idx}"]`)?.value || it.quantity || 1));
                return { code: it.code, item_name: nm, category: it.category || "General", quantity: qty, unit: it.unit || "units", storage_location: it.storage_location || "Main Pantry" };
              });
              try {
                const res = await assistFetch("/donations/commit-codes", {
                  method: "POST",
                  body: JSON.stringify({ donor_name: flow.state.donor, items }),
                });
                flow.finish(`Saved <strong>${res.saved_items}</strong> item(s) from <strong>${esc(res.donor_name)}</strong> (${res.remembered_codes} code(s) remembered for next time).`, null);
              } catch (err) {
                showNotice(err.message);
              }
            });
          },
        },
      ],
    });
    runner.start();
  }

  async function openMonthlyRestockOrderFlow() {
    let data = { month_label: "This Month", order_month: "", items: [] };
    try { data = await assistFetch("/inventory/monthly-order"); } catch (_) {}
    const runner = new FlowRunner({
      flowName: "monthly_restock_order",
      title: "Monthly Restock Order",
      initialState: { vendor: "Stater Bros. / Vons", items: data.items || [] },
      steps: [
        {
          question: `${data.month_label || "Monthly"} Restock Order (Always-In-Stock Staples)`,
          render(bodySlot, primarySlot, flow) {
            const rows = (flow.state.items || []).map((it, idx) => `
              <div class="simple-row-card" style="padding:10px 12px;gap:10px;flex-wrap:wrap">
                <div style="flex:1;min-width:170px">
                  <strong>${esc(it.item_name)}</strong>
                  <div class="muted" style="font-size:13px">On hand: ${it.on_hand} ${esc(it.unit)} · Monthly target: ${it.monthly_target}</div>
                </div>
                <label style="width:96px;margin:0">Order Qty<input type="number" min="0" data-mo-qty="${idx}" value="${Number(it.order_qty || 0)}" style="min-height:40px"></label>
              </div>
            `).join("") || `<p class="muted">All staple items are currently at or above monthly target stock. Add targets under Needs List to include staples here.</p>`;
            bodySlot.innerHTML = `
              <label style="margin-bottom:10px">Store / Supplier<input id="sm-mo-vendor" type="text" value="${esc(flow.state.vendor)}" placeholder="Stater Bros., Vons, or Food Bank"></label>
              <div style="display:grid;gap:8px;max-height:320px;overflow:auto">${rows}</div>
            `;
            primarySlot.innerHTML = `<button type="button" id="sm-mo-confirm">Confirm &amp; Print Order</button>`;
            document.getElementById("sm-mo-confirm")?.addEventListener("click", async () => {
              flow.countTap();
              const vendor = (document.getElementById("sm-mo-vendor")?.value || "Stater Bros. / Vons").trim();
              const ordered = (flow.state.items || []).map((it, idx) => ({
                item_name: it.item_name,
                order_qty: Math.max(0, Number(bodySlot.querySelector(`[data-mo-qty="${idx}"]`)?.value || it.order_qty || 0)),
                unit: it.unit || "units",
              })).filter((x) => x.order_qty > 0);
              try {
                await assistFetch("/inventory/monthly-order", {
                  method: "POST",
                  body: JSON.stringify({ vendor_name: vendor, order_month: data.order_month, items: ordered }),
                });
                flow.finish(`Logged <strong>${esc(data.month_label || "Monthly")}</strong> restock order for <strong>${esc(vendor)}</strong> (${ordered.length} staple item(s)).`, null);
              } catch (err) {
                showNotice(err.message);
              }
            });
          },
        },
      ],
    });
    runner.start();
  }

  function installHelpLayerControls() {
    document.getElementById("sm-practice-banner")?.remove();
    document.getElementById("sm-topbar-help")?.remove();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", installHelpLayerControls);
  } else {
    installHelpLayerControls();
  }

  window.HarborlightSmart = {
    openSmartIntakeFlow,
    openSmartNewNeighborFlow,
    openSmartDonationFlow,
    openSmartPasteCodesFlow,
    openMonthlyRestockOrderFlow,
    openSmartAddItemFlow,
    openSmartAddVolunteerFlow,
    openUseFirstModal,
    openSmartReportFlow,
    openSmartQualityModal,
    showUndoBar,
  };
})();
