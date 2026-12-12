/* Harborlight Pilot-in-a-Box, Smart Intake & Grant Impact UI Controls */
(function () {
  function initPilotBar() {
    if (document.getElementById("hl-pilot-bar")) return;
    const main = document.getElementById("content");
    if (!main || !main.parentNode) return;

    const bar = document.createElement("section");
    bar.id = "hl-pilot-bar";
    bar.setAttribute("aria-label", "Pilot and Impact Tools");
    bar.style.cssText =
      "display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:10px 16px;margin:0 0 12px 0;background:#153c32;color:#fff;border-radius:10px;font-size:14px;";

    const label = document.createElement("strong");
    label.textContent = "Pilot & Impact:";
    label.style.marginRight = "6px";
    bar.appendChild(label);

    function makeBtn(text, onClick) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = text;
      btn.style.cssText =
        "min-height:40px;padding:6px 12px;border-radius:6px;border:1px solid rgba(255,255,255,0.35);background:#1f5748;color:#fff;cursor:pointer;font-weight:600;font-size:13px;";
      btn.addEventListener("click", onClick);
      return btn;
    }

    bar.appendChild(
      makeBtn("Load Pilot Data", async () => {
        try {
          const res = await fetch("/api/pilot/seed", { method: "POST", credentials: "same-origin" });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "Sign in first to seed pilot data.");
          alert("Pilot data loaded! Inventory added: " + data.seeded.inventory + ", Requests added: " + data.seeded.requests);
          window.location.reload();
        } catch (err) {
          alert(err.message);
        }
      })
    );

    bar.appendChild(
      makeBtn("Quick Smart Intake", async () => {
        const raw = prompt("Paste or dictate messy intake notes (e.g., 'Family of 4, urgent, needs produce and infant formula'):");
        if (!raw || raw.trim().length < 3) return;
        try {
          const res = await fetch("/api/intake/parse", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ raw_text: raw.trim(), language: "en" }),
          });
          const data = await res.json();
          if (!res.ok) throw new Error(data.detail || "Could not parse intake.");
          const e = data.extracted;
          alert(
            "Staff Review Required:\n" +
              "Need: " + e.primary_need + "\n" +
              "Urgency: " + e.urgency + "\n" +
              "Household Size: " + (e.household_size ?? "Unknown") + "\n" +
              "Flags: " + (e.dietary_or_allergy_flags.join(", ") || "None") + "\n" +
              "Missing: " + (data.missing_details.join(", ") || "None")
          );
        } catch (err) {
          alert(err.message);
        }
      })
    );

    bar.appendChild(
      makeBtn("Download Grant Impact CSV", () => {
        window.location.href = "/api/impact/grant-summary.csv";
      })
    );

    bar.appendChild(
      makeBtn("Submit Pilot Feedback", async () => {
        const workflow = prompt("Which workflow did you test? (e.g., Intake, Fulfillment, Grant Report)");
        if (!workflow) return;
        const scoreStr = prompt("Ease of use score (1-5):", "5");
        const score = Math.min(5, Math.max(1, parseInt(scoreStr || "5", 10) || 5));
        const notes = prompt("Any notes or time-saved observations?", "") || "";
        try {
          const res = await fetch("/api/pilot/feedback", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              reviewer_role: "Pilot Reviewer",
              workflow_tested: workflow,
              ease_score: score,
              time_saved_minutes: 0,
              notes: notes,
            }),
          });
          if (!res.ok) throw new Error("Failed to save feedback.");
          alert("Thank you! Pilot feedback recorded.");
        } catch (err) {
          alert(err.message);
        }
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
