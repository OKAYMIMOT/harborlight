/* Harborlight Pilot-in-a-Box, Smart Intake, Warm Handoff & Grant Impact UI
 * Uses Harborlight's native #modal <dialog> and #toast for cohesive styling.
 */
(function () {
  async function getCsrfToken() {
    if (typeof window.__hlGetCsrfToken === "function") {
      const t = window.__hlGetCsrfToken();
      if (t) return t;
    }
    const m = document.cookie.match(/(?:^|;\s*)(?:hl_csrf|csrf_token)=([^;]+)/);
    if (m) return decodeURIComponent(m[1]);
    try {
      const r = await fetch("/api/auth/me", { credentials: "same-origin" });
      if (r.ok) {
        const d = await r.json();
        if (d && d.csrf_token) return d.csrf_token;
      }
    } catch (_) {}
    return "";
  }

  async function postHeaders() {
    const h = { "Content-Type": "application/json" };
    const tok = await getCsrfToken();
    if (tok) h["X-CSRF-Token"] = tok;
    return h;
  }

  function showToast(msg) {
    let t = document.getElementById("hl-pilot-toast");
    if (!t) {
      t = document.createElement("div");
      t.id = "hl-pilot-toast";
      t.setAttribute("role", "status");
      t.style.cssText =
        "position:fixed;bottom:20px;right:20px;z-index:9999;background:#153c32;color:#fff;padding:12px 18px;border-radius:10px;font-size:14px;font-weight:600;box-shadow:0 6px 20px rgba(0,0,0,0.22);max-width:360px;";
      document.body.appendChild(t);
    }
    t.textContent = msg;
    t.style.display = "block";
    clearTimeout(t._hlTimer);
    t._hlTimer = setTimeout(() => (t.style.display = "none"), 4000);
  }

  function openStyledModal(title, bodyHtml, onMount) {
    const dlg = document.getElementById("modal");
    const box = document.getElementById("modal-content");
    if (!dlg || !box) return;
    box.innerHTML =
      '<div style="padding:4px 2px 8px;">' +
      '<h2 id="modal-title" style="margin:0 0 12px;font-family:\'Playfair Display\',serif;font-size:22px;color:#153c32;">' +
      title +
      "</h2>" +
      bodyHtml +
      "</div>";
    if (typeof onMount === "function") onMount(box, () => dlg.close());
    dlg.showModal();
  }

  function initPilotBar() {
    if (document.getElementById("hl-pilot-bar")) return;
    const main = document.getElementById("content");
    if (!main || !main.parentNode) return;

    const bar = document.createElement("section");
    bar.id = "hl-pilot-bar";
    bar.setAttribute("aria-label", "Pilot and Impact Tools");
    bar.style.cssText =
      "display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;padding:12px 16px;margin:0 0 20px 0;background:var(--surface,#ffffff);color:var(--ink,#132522);border:1px solid var(--line,#e2e9e3);border-radius:14px;font-size:13px;box-shadow:0 2px 10px rgba(17,42,35,0.04);";

    const label = document.createElement("div");
    label.style.cssText = "display:flex;align-items:center;gap:8px;margin-right:auto;";
    label.innerHTML =
      '<span style="width:8px;height:8px;border-radius:999px;background:#1f5446;display:inline-block;"></span>' +
      '<strong style="letter-spacing:-0.01em;font-weight:700;color:#132522;font-size:13px;">Quick Actions</strong>' +
      '<span style="color:#667a72;font-size:12px;">Pilot &amp; Impact</span>';
    bar.appendChild(label);

    function makeBtn(text, onClick, isPrimary) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = text;
      btn.style.cssText = isPrimary
        ? "min-height:34px;padding:6px 14px;border-radius:9px;border:1px solid #153c32;background:#153c32;color:#ffffff;cursor:pointer;font-weight:600;font-size:12.5px;transition:all 0.15s ease;box-shadow:0 1px 2px rgba(21,60,50,0.12);"
        : "min-height:34px;padding:6px 13px;border-radius:9px;border:1px solid #d5e0d8;background:#f8fbf8;color:#132522;cursor:pointer;font-weight:600;font-size:12.5px;transition:all 0.15s ease;";
      btn.addEventListener("mouseenter", () => {
        if (isPrimary) {
          btn.style.background = "#1f5446";
        } else {
          btn.style.background = "#edf5ef";
          btn.style.borderColor = "#b9cdc0";
        }
      });
      btn.addEventListener("mouseleave", () => {
        if (isPrimary) {
          btn.style.background = "#153c32";
        } else {
          btn.style.background = "#f8fbf8";
          btn.style.borderColor = "#d5e0d8";
        }
      });
      btn.addEventListener("click", onClick);
      return btn;
    }

    // 1. Load Pilot Data
    bar.appendChild(
      makeBtn("Load Pilot Data", async (ev) => {
        const btn = ev.currentTarget;
        btn.disabled = true;
        const orig = btn.textContent;
        btn.textContent = "Loading…";
        try {
          const headers = await postHeaders();
          const res = await fetch("/api/pilot/seed", { method: "POST", credentials: "same-origin", headers });
          const rawText = await res.text();
          let data = {};
          try { data = rawText ? JSON.parse(rawText) : {}; } catch (_) { data = { detail: rawText || "Server error" }; }
          if (!res.ok) throw new Error(data.detail || "Sign in first to seed pilot data.");
          if (data.already_seeded) {
            showToast("Pilot data is already loaded in this workspace.");
          } else {
            const s = data.seeded || {};
            const total = Object.values(s).reduce((a, b) => a + (Number(b) || 0), 0);
            showToast(
              "Pilot data loaded (" + total + " example records: " + (s.inventory || 0) + " inventory, " + (s.requests || 0) + " requests, " + (s.people || 0) + " people, " + (s.shifts || 0) + " shifts, " + (s.donors || 0) + " donors)."
            );
          }
          if (typeof window.__hlRefreshView === "function") {
            window.__hlRefreshView();
          } else {
            setTimeout(() => window.location.reload(), 600);
          }
        } catch (err) {
          showToast(err.message);
        } finally {
          btn.disabled = false;
          btn.textContent = orig;
        }
      }, true)
    );

    // 2. Quick Smart Intake (Styled Modal)
    bar.appendChild(
      makeBtn("Quick Smart Intake", () => {
        openStyledModal(
          "Quick Smart Intake",
          '<p style="margin:0 0 10px;color:#4a5a54;font-size:14px;">Paste or dictate messy notes (English or Spanish). Staff review is always required before saving.</p>' +
            '<textarea id="hl-intake-raw" rows="4" placeholder="e.g. Family of 4, urgent, needs produce and infant formula..." style="width:100%;box-sizing:border-box;padding:10px;border-radius:10px;border:1px solid #cfd8d4;font-family:inherit;font-size:14px;margin-bottom:10px;"></textarea>' +
            '<div style="display:flex;gap:8px;justify-content:flex-end;">' +
            '<button type="button" id="hl-intake-run" style="padding:8px 16px;border-radius:999px;border:none;background:#153c32;color:#fff;font-weight:600;cursor:pointer;">Extract Fields</button>' +
            "</div>" +
            '<div id="hl-intake-out" style="margin-top:12px;"></div>',
          (box) => {
            box.querySelector("#hl-intake-run").addEventListener("click", async () => {
              const raw = box.querySelector("#hl-intake-raw").value.trim();
              const out = box.querySelector("#hl-intake-out");
              if (raw.length < 3) {
                out.innerHTML = '<p style="color:#a33;">Please enter at least 3 characters.</p>';
                return;
              }
              const res = await fetch("/api/intake/parse", {
                method: "POST",
                credentials: "same-origin",
                headers: await postHeaders(),
                body: JSON.stringify({ raw_text: raw, language: "auto" }),
              });
              const data = await res.json();
              if (!res.ok) {
                out.innerHTML = '<p style="color:#a33;">' + esc(data.detail || "Parse failed") + "</p>";
                return;
              }
              const e = data.extracted;
              out.innerHTML =
                '<div style="background:#f6f3ec;border:1px solid #dfd8c8;border-radius:10px;padding:12px;font-size:13px;line-height:1.6;">' +
                "<strong>Staff Review Summary</strong><br>" +
                "Need: <strong>" + esc(e.primary_need) + "</strong> · Urgency: <strong>" + esc(e.urgency) + "</strong><br>" +
                "Household Size: <strong>" + esc(e.household_size ?? "Not specified") + "</strong><br>" +
                "Flags: " + esc(e.dietary_or_allergy_flags.join(", ") || "None") + "<br>" +
                "Missing Details: " + esc(data.missing_details.join(", ") || "None") +
                "</div>";
            });
          }
        );
      })
    );

    // 3. Warm Handoff Modal
    bar.appendChild(
      makeBtn("Warm Handoff", () => {
        openStyledModal(
          "Create Warm Handoff",
          '<p style="margin:0 0 10px;color:#4a5a54;font-size:14px;">Generate a one-time, consent-scoped referral code for a partner organization.</p>' +
            '<label style="display:block;font-size:13px;font-weight:600;margin-bottom:4px;">Request ID</label>' +
            '<input id="hl-wh-rid" type="number" min="1" value="1" style="width:100%;box-sizing:border-box;padding:8px 10px;border-radius:8px;border:1px solid #cfd8d4;margin-bottom:10px;">' +
            '<label style="display:block;font-size:13px;font-weight:600;margin-bottom:4px;">Partner Organization</label>' +
            '<input id="hl-wh-partner" type="text" placeholder="e.g. St. Mary Community Pantry" style="width:100%;box-sizing:border-box;padding:8px 10px;border-radius:8px;border:1px solid #cfd8d4;margin-bottom:10px;">' +
            '<label style="display:flex;align-items:center;gap:8px;font-size:13px;margin-bottom:12px;"><input id="hl-wh-consent" type="checkbox"> Beneficiary explicitly consented to this referral</label>' +
            '<div style="display:flex;gap:8px;justify-content:flex-end;">' +
            '<button type="button" id="hl-wh-submit" style="padding:8px 16px;border-radius:999px;border:none;background:#153c32;color:#fff;font-weight:600;cursor:pointer;">Generate Code</button>' +
            "</div>" +
            '<div id="hl-wh-out" style="margin-top:12px;"></div>',
          (box) => {
            box.querySelector("#hl-wh-submit").addEventListener("click", async () => {
              const rid = parseInt(box.querySelector("#hl-wh-rid").value, 10);
              const partner = box.querySelector("#hl-wh-partner").value.trim();
              const consent = box.querySelector("#hl-wh-consent").checked;
              const out = box.querySelector("#hl-wh-out");
              const res = await fetch("/api/referrals/warm-handoff", {
                method: "POST",
                credentials: "same-origin",
                headers: await postHeaders(),
                body: JSON.stringify({ request_id: rid, partner_name: partner, consent_confirmed: consent }),
              });
              const data = await res.json();
              if (!res.ok) {
                out.innerHTML = '<p style="color:#a33;">' + esc(data.detail || "Could not create handoff.") + "</p>";
                return;
              }
              out.innerHTML =
                '<div style="background:#f6f3ec;border:1px solid #dfd8c8;border-radius:10px;padding:12px;font-size:13px;">' +
                'Handoff Code: <strong style="font-size:15px;color:#153c32;">' + esc(data.token) + "</strong> (" + esc(data.partner_name) + ")" +
                "</div>";
            });
          }
        );
      })
    );

    // 4. Download Grant Impact CSV
    bar.appendChild(
      makeBtn("Grant Impact CSV", () => {
        window.location.href = "/api/impact/grant-summary.csv";
      })
    );

    // 5. Submit Pilot Feedback (Styled Modal)
    bar.appendChild(
      makeBtn("Pilot Feedback", () => {
        openStyledModal(
          "Submit Pilot Feedback",
          '<label style="display:block;font-size:13px;font-weight:600;margin-bottom:4px;">Workflow Tested</label>' +
            '<input id="hl-fb-wf" type="text" placeholder="e.g. Smart Intake, Fulfillment, Grant Report" style="width:100%;box-sizing:border-box;padding:8px 10px;border-radius:8px;border:1px solid #cfd8d4;margin-bottom:10px;">' +
            '<label style="display:block;font-size:13px;font-weight:600;margin-bottom:4px;">Ease of Use (1–5)</label>' +
            '<select id="hl-fb-score" style="width:100%;padding:8px 10px;border-radius:8px;border:1px solid #cfd8d4;margin-bottom:10px;"><option value="5">5 — Very Easy</option><option value="4">4 — Easy</option><option value="3">3 — Okay</option><option value="2">2 — Hard</option><option value="1">1 — Blocked</option></select>' +
            '<label style="display:block;font-size:13px;font-weight:600;margin-bottom:4px;">Notes / Time Saved</label>' +
            '<textarea id="hl-fb-notes" rows="3" style="width:100%;box-sizing:border-box;padding:8px 10px;border-radius:8px;border:1px solid #cfd8d4;margin-bottom:12px;"></textarea>' +
            '<div style="display:flex;gap:8px;justify-content:flex-end;">' +
            '<button type="button" id="hl-fb-submit" style="padding:8px 16px;border-radius:999px;border:none;background:#153c32;color:#fff;font-weight:600;cursor:pointer;">Save Feedback</button>' +
            "</div>",
          (box, close) => {
            box.querySelector("#hl-fb-submit").addEventListener("click", async () => {
              const wf = box.querySelector("#hl-fb-wf").value.trim();
              if (wf.length < 2) return showToast("Enter the workflow you tested.");
              const score = parseInt(box.querySelector("#hl-fb-score").value, 10) || 5;
              const notes = box.querySelector("#hl-fb-notes").value.trim();
              const res = await fetch("/api/pilot/feedback", {
                method: "POST",
                credentials: "same-origin",
                headers: await postHeaders(),
                body: JSON.stringify({
                  reviewer_role: "Pilot Reviewer",
                  workflow_tested: wf,
                  ease_score: score,
                  time_saved_minutes: 0,
                  notes: notes,
                }),
              });
              if (res.ok) {
                close();
                showToast("Thank you! Pilot feedback recorded.");
              } else {
                showToast("Could not save feedback.");
              }
            });
          }
        );
      })
    );

    main.parentNode.insertBefore(bar, main);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initPilotBar);
  } else {
    initPilotBar();
  }
})();
