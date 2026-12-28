/* ==========================================================================
   Harborlight Voice-First Adaptive Accessibility (VA-01 through VA-09)
   Reusable VoiceController + SpeechAdapter + VoiceToForm Review + Counting
   Sessions + Adaptive Support Levels & Comfort Preferences.
   Zero auto-commit; zero raw audio retention; manual/touch always preserved.
   ========================================================================== */
(function () {
  "use strict";

  const VIEW_DEFAULT_WORKFLOW = {
    home: null,
    households: "returning_checkin",
    distribution: "inventory_distribute",
    inventory: "inventory_count",
    volunteers: "volunteer_shift",
    reports: "admin_expense",
  };

  const VIEW_TIPS = {
    home: [
      "Check in the Johnson family. Four people today and two bags.",
      "Counted 36 cans of green beans, best by September 12, 2027.",
      "Take me to donations.",
    ],
    households: [
      "Check in the Johnson family. Four people today and two bags.",
      "New household Mary Anderson, Big Bear City, San Bernardino County, ZIP 92314, three people.",
    ],
    distribution: [
      "Give two regular bags to the Johnson family.",
      "Prepared 40 general bags.",
    ],
    inventory: [
      "Counted 36 cans of green beans, best by September 12, 2027.",
      "Received 50 pounds of rice from Vons.",
      "Add pasta and cereal to our needs list.",
    ],
    volunteers: [
      "I'm here for my morning shift.",
      "Mark my current delivery completed.",
    ],
    reports: [
      "Spent 85 dollars on canned vegetables at Smart and Final.",
    ],
  };

  const STATE_LABELS = {
    ready: "Ready",
    listening: "Listening",
    stopped: "Stopped",
    processing: "Processing",
    review: "Review before saving",
    clarification: "Needs info",
    saved: "Saved",
    not_saved: "Not saved",
    unavailable: "Voice unavailable (typing ready)",
  };

  function esc(v) {
    return String(v ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function newId(prefix) {
    return prefix + "_" + Date.now().toString(36) + "_" + Math.random().toString(36).slice(2, 8);
  }

  async function voiceApi(path, options = {}) {
    const method = String(options.method || "GET").toUpperCase();
    const headers = Object.assign({ "Content-Type": "application/json" }, options.headers || {});
    if (["POST", "PUT", "PATCH", "DELETE"].includes(method) && typeof window.__hlGetCsrfToken === "function") {
      const tok = window.__hlGetCsrfToken();
      if (tok && !headers["X-CSRF-Token"]) headers["X-CSRF-Token"] = tok;
    }
    const res = await fetch(`/api/voice${path}`, Object.assign({ credentials: "same-origin" }, options, { headers }));
    const data = await res.json().catch(() => ({}));
    if (res.status === 403 && !options._csrfRetried && String(data.detail || "").toLowerCase().includes("csrf") && typeof window.__hlRefreshCsrfToken === "function") {
      const fresh = await window.__hlRefreshCsrfToken();
      if (fresh) {
        return voiceApi(path, Object.assign({}, options, { _csrfRetried: true, headers: Object.assign({}, options.headers || {}, { "X-CSRF-Token": fresh }) }));
      }
    }
    if (!res.ok) {
      const err = new Error(data.detail || `Request did not succeed (${res.status}).`);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  // -------------------------------------------------------------------------
  // SpeechAdapter Interface: Browser Web Speech API + Test Harness Adapter
  // -------------------------------------------------------------------------

  class WebSpeechAdapter {
    constructor() {
      this._rec = null;
      this._active = false;
      this._pauseTimer = null;
    }
    isSupported() {
      return typeof window !== "undefined" && Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
    }
    start({ lang = "en-US", pauseToleranceMs = 2500, onInterim, onFinal, onError, onEnd }) {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        onError && onError("unsupported", "Voice capture is not supported in this browser. You can type or tap normally.");
        return false;
      }
      this.stop();
      const rec = new SR();
      rec.lang = lang || "en-US";
      rec.interimResults = true;
      rec.continuous = false;
      rec.maxAlternatives = 1;
      this._rec = rec;
      this._active = true;
      let finalAccum = "";

      const resetPause = () => {
        clearTimeout(this._pauseTimer);
        this._pauseTimer = setTimeout(() => {
          if (this._active) this.stop();
        }, Math.max(1500, Math.min(8000, pauseToleranceMs || 2500)) + 2500);
      };
      resetPause();

      rec.onresult = (ev) => {
        resetPause();
        let interim = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const text = String(ev.results[i][0]?.transcript || "").trim();
          if (!text) continue;
          if (ev.results[i].isFinal) {
            finalAccum = (finalAccum ? finalAccum + " " : "") + text;
          } else {
            interim = (interim ? interim + " " : "") + text;
          }
        }
        if (interim && onInterim) onInterim((finalAccum ? finalAccum + " " : "") + interim);
        if (finalAccum && onFinal) onFinal(finalAccum);
      };

      rec.onerror = (ev) => {
        clearTimeout(this._pauseTimer);
        this._active = false;
        const code = String(ev?.error || "error");
        const friendly = {
          "not-allowed": "Microphone permission was blocked. Allow microphone access in browser settings or type below.",
          "service-not-allowed": "Speech service is not allowed on this device. You can type or tap normally.",
          "audio-capture": "No microphone was found or it is busy in another app. You can type below.",
          "no-speech": "We didn't hear anything. Tap 'Tap to speak' to try again, or type below.",
          "network": "Speech service could not be reached. Your manual forms still work normally.",
          "aborted": "Listening was cancelled.",
        }[code] || `Listening stopped (${code}). You can edit or type normally.`;
        onError && onError(code, friendly);
      };

      rec.onend = () => {
        clearTimeout(this._pauseTimer);
        this._active = false;
        onEnd && onEnd(finalAccum);
      };

      try {
        rec.start();
        return true;
      } catch (_) {
        this._active = false;
        onError && onError("start_failed", "Could not start the microphone. You can type or tap normally.");
        return false;
      }
    }
    stop() {
      clearTimeout(this._pauseTimer);
      this._active = false;
      if (this._rec) {
        try { this._rec.stop(); } catch (_) {}
        this._rec = null;
      }
    }
    cancel() {
      clearTimeout(this._pauseTimer);
      this._active = false;
      if (this._rec) {
        try { this._rec.abort(); } catch (_) {}
        this._rec = null;
      }
    }
  }

  // -------------------------------------------------------------------------
  // VoiceController Singleton (One active capture per UI; safe lifecycle)
  // -------------------------------------------------------------------------

  const controller = {
    config: null,
    preferences: {
      guidance_level: "assisted",
      text_size: "standard",
      spoken_readback_enabled: false,
      private_readback_allowed: false,
      language: "en-US",
      reduced_motion: false,
      voice_enabled: true,
      pause_tolerance_ms: 2500,
      contextual_help_enabled: true,
      difficulty_prompts_enabled: true,
    },
    adapter: new WebSpeechAdapter(),
    state: "ready",
    activeDraft: null,
    activeSession: null,
    draftStartTs: 0,
    errorCountInView: 0,
    barEl: null,

    async loadConfig() {
      try {
        const cfg = await voiceApi("/config");
        this.config = cfg;
        if (cfg.preferences) {
          this.preferences = Object.assign({}, this.preferences, cfg.preferences);
        }
        this.applyPresentationPreferences();
        return cfg;
      } catch (_) {
        return null;
      }
    },

    applyPresentationPreferences() {
      const p = this.preferences;
      document.documentElement.setAttribute("data-va-text-size", p.text_size || "standard");
      document.documentElement.setAttribute("data-va-reduced-motion", p.reduced_motion ? "true" : "false");
      if (this.barEl) {
        this.barEl.setAttribute("data-guidance", p.guidance_level || "assisted");
      }
    },

    speakIfAllowed(text, isPrivate = false) {
      if (!this.preferences.spoken_readback_enabled) return;
      if (isPrivate && !this.preferences.private_readback_allowed) return;
      if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
      try {
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(String(text || "").trim());
        u.lang = this.preferences.language || "en-US";
        u.rate = 0.92;
        window.speechSynthesis.speak(u);
      } catch (_) {}
    },

    stopAllCapture() {
      this.adapter.cancel();
      if (typeof window !== "undefined" && "speechSynthesis" in window) {
        try { window.speechSynthesis.cancel(); } catch (_) {}
      }
      if (this.state === "listening") {
        this.setState("stopped", "Listening stopped.");
      }
    },

    clearSensitiveStateOnLogout() {
      this.stopAllCapture();
      this.activeDraft = null;
      this.activeSession = null;
      this.config = null;
    },

    setState(nextState, message) {
      this.state = nextState;
      if (!this.barEl) return;
      const pill = this.barEl.querySelector("[data-va-state-pill]");
      const msg = this.barEl.querySelector("[data-va-status-msg]");
      const micBtn = this.barEl.querySelector("[data-va-mic-btn]");
      const stopBtn = this.barEl.querySelector("[data-va-stop-btn]");
      const cancelBtn = this.barEl.querySelector("[data-va-cancel-btn]");
      if (pill) {
        pill.setAttribute("data-state", nextState);
        pill.textContent = STATE_LABELS[nextState] || nextState;
      }
      if (msg && message !== undefined) {
        msg.textContent = message;
      }
      if (micBtn) {
        const isListening = nextState === "listening";
        micBtn.classList.toggle("is-listening", isListening);
        micBtn.setAttribute("aria-pressed", isListening ? "true" : "false");
        const lbl = micBtn.querySelector("[data-va-mic-label]");
        if (lbl) lbl.textContent = isListening ? "Listening…" : "Tap to speak";
      }
      if (stopBtn) stopBtn.hidden = nextState !== "listening";
      if (cancelBtn) cancelBtn.hidden = !(nextState === "listening" || this.activeDraft || this.activeSession);
    },

    async submitTranscript(transcript, viewName, sourceMode = "voice") {
      const clean = String(transcript || "").trim();
      if (!clean) {
        this.setState("ready", "Speak or type what you would like to do.");
        return;
      }
      this.draftStartTs = Date.now();
      this.setState("processing", "Checking your request…");

      // If a multi-item counting session is open, route utterance there!
      if (this.activeSession && this.activeSession.status === "active") {
        try {
          const updated = await voiceApi(`/counting-sessions/${this.activeSession.session_id}/utterance`, {
            method: "POST",
            body: JSON.stringify({
              transcript: clean,
              event_id: newId("evt"),
              locale: this.preferences.language || "en-US",
            }),
          });
          this.activeSession = updated;
          this.setState("review", updated.notice || "Item added to counting draft.");
          this.renderCountingSession();
          this.speakIfAllowed(updated.notice || "Added to counting session.", false);
        } catch (err) {
          this.errorCountInView++;
          this.setState("not_saved", err.message);
        }
        return;
      }

      try {
        const draft = await voiceApi("/draft", {
          method: "POST",
          body: JSON.stringify({
            transcript: clean,
            workflow_id: null, // Let server classify from allowlist (or use form context)
            source_mode: sourceMode,
            locale: this.preferences.language || "en-US",
          }),
        });
        this.activeDraft = draft;
        this.errorCountInView = 0;
        if (draft.clarifications && draft.clarifications.length > 0) {
          this.setState("clarification", draft.clarifications[0].question);
          this.speakIfAllowed(draft.clarifications[0].question, false);
        } else {
          this.setState("review", "Review the fields below, then confirm to save.");
          this.speakIfAllowed(`Draft ready for ${draft.workflow_title}. Please review and confirm.`, false);
        }
        this.renderDraftReview();
      } catch (err) {
        this.errorCountInView++;
        this.setState("not_saved", err.message);
        if (this.errorCountInView >= 2 && this.preferences.difficulty_prompts_enabled) {
          const tip = this.barEl?.querySelector("[data-va-help-offer]");
          if (tip) tip.hidden = false;
        }
      }
    },

    renderDraftReview() {
      const host = this.barEl?.querySelector("[data-va-review-host]");
      if (!host) return;
      const d = this.activeDraft;
      if (!d) {
        host.innerHTML = "";
        return;
      }
      const isGuided = this.preferences.guidance_level === "guided";
      const fields = d.fields || {};
      const fStatus = d.field_status || {};
      const warnings = d.warnings || [];
      const clarifications = d.clarifications || [];
      const candidates = d.candidates || [];

      const fieldEntries = Object.entries(fields).filter(([k]) => !k.startsWith("_") && k !== "lots");
      const firstClar = clarifications[0];

      let bodyHtml = "";
      if (d.workflow_id === "operational_help") {
        bodyHtml = `
          <div class="hl-voice-tip" style="margin:4px 0">
            <span>${esc(fields.guidance || "Choose a pantry section below.")}</span>
          </div>
        `;
      } else {
        if (isGuided && firstClar) {
          bodyHtml += `
            <div class="hl-voice-warning" role="alert">
              <strong>Next question:</strong> ${esc(firstClar.question)}
            </div>
          `;
        } else if (clarifications.length) {
          bodyHtml += clarifications.map((c) => `<div class="hl-voice-warning" role="alert">${esc(c.question)}</div>`).join("");
        }

        if (warnings.length) {
          bodyHtml += warnings.map((w) => `<div class="hl-voice-warning">${esc(w)}</div>`).join("");
        }

        if (candidates.length > 0 && (!fields.household_id || d.workflow_id === "new_household" || d.workflow_id === "assigned_delivery" || d.workflow_id === "volunteer_shift")) {
          bodyHtml += `<div class="hl-voice-candidates"><strong>Select matching record:</strong>`;
          bodyHtml += candidates.map((cand) => {
            if (cand.household_id) {
              const sel = Number(fields.household_id) === Number(cand.household_id) ? " is-selected" : "";
              return `<button type="button" class="hl-voice-cand-btn${sel}" data-va-pick-field="household_id" data-va-pick-val="${esc(cand.household_id)}">
                <span><strong>${esc(cand.display_name)}</strong> — Household of ${esc(cand.household_size)} (${esc(cand.county)} ${esc(cand.zip_prefix)})</span>
                <span>Select</span>
              </button>`;
            }
            if (cand.delivery_id) {
              return `<button type="button" class="hl-voice-cand-btn" data-va-pick-field="delivery_id" data-va-pick-val="${esc(cand.delivery_id)}">
                <span><strong>Stop #${esc(cand.delivery_id)}</strong> — ${esc(cand.package_quantity)}x ${esc(cand.package_type)} (${esc(cand.status)})</span>
                <span>Select</span>
              </button>`;
            }
            if (cand.assignment_id) {
              return `<button type="button" class="hl-voice-cand-btn" data-va-pick-field="assignment_id" data-va-pick-val="${esc(cand.assignment_id)}">
                <span><strong>${esc(cand.title)}</strong> — ${esc(cand.shift_date)} ${esc(cand.start_time)}</span>
                <span>Select</span>
              </button>`;
            }
            return "";
          }).join("") + `</div>`;
        }

        if (Array.isArray(fields.lots) && fields.lots.length > 0) {
          bodyHtml += `<div class="hl-voice-session-list"><strong>Separate date lots (precision preserved):</strong>`;
          bodyHtml += fields.lots.map((l) => `
            <div class="hl-voice-session-row">
              <strong>${esc(l.quantity)} ${esc(l.unit)} ${esc(l.item_name)}</strong>
              <span class="hl-voice-src-tag" data-src="provided">${esc(l.date_label_type || "date")}: ${esc(l.date_value || "none")} (${esc(l.date_precision)})</span>
            </div>
          `).join("") + `</div>`;
        }

        bodyHtml += `<div class="hl-voice-field-grid">`;
        for (const [k, val] of fieldEntries) {
          if (k === "guidance" || k === "target_view" || k === "operation" || k === "update_permanent_size") continue;
          const st = fStatus[k] || "provided";
          const stLabel = { provided: "From speech", verified_record: "Verified record", missing: "Missing", ambiguous: "Needs review" }[st] || st;
          const displayVal = Array.isArray(val) ? val.join(", ") : String(val ?? "");
          bodyHtml += `
            <div class="hl-voice-field">
              <label for="va-f-${esc(k)}">
                <span>${esc(k.replace(/_/g, " "))}</span>
                <span class="hl-voice-src-tag" data-src="${esc(st)}">${esc(stLabel)}</span>
              </label>
              <input id="va-f-${esc(k)}" data-va-edit-field="${esc(k)}" value="${esc(displayVal)}">
            </div>
          `;
        }
        bodyHtml += `</div>`;
      }

      const canConfirm = d.workflow_id === "operational_help" || d.ready_to_confirm;
      host.innerHTML = `
        <div class="hl-voice-review" role="region" aria-label="Review voice draft">
          <div class="hl-voice-review-head">
            <h3 class="hl-voice-review-title">${esc(d.workflow_title)}</h3>
            <span class="hl-voice-src-tag" data-src="${canConfirm ? "verified_record" : "ambiguous"}">Draft rev ${esc(d.revision)} — Not saved yet</span>
          </div>
          ${bodyHtml}
          <div class="hl-voice-review-actions">
            <button type="button" class="hl-voice-confirm-btn" data-va-confirm-btn ${canConfirm ? "" : "disabled"}>${esc(d.confirm_label || "Confirm & Save")}</button>
            <button type="button" class="hl-voice-secondary-btn" data-va-apply-edits-btn>Update Draft</button>
            <button type="button" class="hl-voice-stop-btn" data-va-cancel-draft-btn>Cancel</button>
          </div>
        </div>
      `;

      host.querySelectorAll("[data-va-pick-field]").forEach((btn) => {
        btn.onclick = async () => {
          const fk = btn.getAttribute("data-va-pick-field");
          const fv = Number(btn.getAttribute("data-va-pick-val"));
          await this.patchDraft({ [fk]: fv });
        };
      });

      const updateBtn = host.querySelector("[data-va-apply-edits-btn]");
      if (updateBtn) {
        updateBtn.onclick = async () => {
          const updates = {};
          host.querySelectorAll("[data-va-edit-field]").forEach((inp) => {
            const fk = inp.getAttribute("data-va-edit-field");
            let v = inp.value.trim();
            if (["individuals_served", "bag_quantity", "household_size", "prepared_qty", "household_id", "delivery_id"].includes(fk) && v !== "") {
              v = Number(v);
            } else if (["quantity", "amount"].includes(fk) && v !== "") {
              v = Number(v);
            } else if (fk === "items") {
              v = v.split(",").map((s) => s.trim()).filter(Boolean);
            }
            if (v !== "") updates[fk] = v;
          });
          await this.patchDraft(updates);
        };
      }

      const confirmBtn = host.querySelector("[data-va-confirm-btn]");
      if (confirmBtn) {
        confirmBtn.onclick = () => this.confirmDraft();
      }

      const cancelBtn = host.querySelector("[data-va-cancel-draft-btn]");
      if (cancelBtn) {
        cancelBtn.onclick = () => this.cancelDraft();
      }
    },

    async patchDraft(fieldUpdates) {
      if (!this.activeDraft) return;
      try {
        const updated = await voiceApi(`/draft/${this.activeDraft.draft_id}`, {
          method: "PATCH",
          body: JSON.stringify({
            revision: this.activeDraft.revision,
            field_updates: fieldUpdates,
          }),
        });
        this.activeDraft = updated;
        this.setState(updated.ready_to_confirm ? "review" : "clarification", updated.ready_to_confirm ? "Updated. Ready to confirm." : updated.clarifications[0]?.question || "Please complete missing fields.");
        this.renderDraftReview();
      } catch (err) {
        this.setState("not_saved", err.message);
      }
    },

    async confirmDraft() {
      const d = this.activeDraft;
      if (!d) return;
      if (d.workflow_id === "operational_help") {
        const target = d.fields?.target_view || "#home";
        this.activeDraft = null;
        this.renderDraftReview();
        this.setState("saved", "Navigating…");
        if (target.startsWith("#")) location.hash = target;
        return;
      }
      try {
        this.setState("processing", "Saving…");
        const res = await voiceApi(`/draft/${d.draft_id}/confirm`, {
          method: "POST",
          body: JSON.stringify({
            confirmed: true,
            revision: d.revision,
            idempotency_key: newId("vaidem"),
          }),
        });
        const elapsed = this.draftStartTs ? Date.now() - this.draftStartTs : 0;
        voiceApi("/telemetry", {
          method: "POST",
          body: JSON.stringify({ workflow_id: d.workflow_id, input_mode: "voice", outcome: "completed", duration_ms: elapsed }),
        }).catch(() => {});
        this.activeDraft = null;
        this.renderDraftReview();
        this.setState("saved", `${d.workflow_title} saved.`);
        this.speakIfAllowed(`${d.workflow_title} saved.`, false);
        const inp = this.barEl?.querySelector("[data-va-input]");
        if (inp) inp.value = "";
        if (typeof window.render === "function") {
          setTimeout(() => window.render(), 250);
        }
        return res;
      } catch (err) {
        this.setState("not_saved", err.message);
      }
    },

    async cancelDraft() {
      const d = this.activeDraft;
      this.activeDraft = null;
      this.renderDraftReview();
      if (d) {
        voiceApi(`/draft/${d.draft_id}/cancel`, { method: "POST" }).catch(() => {});
      }
      this.setState("ready", "Draft cancelled. Nothing was saved.");
    },

    async startCountingSession() {
      try {
        const sess = await voiceApi("/counting-sessions", { method: "POST" });
        this.activeSession = sess;
        this.activeDraft = null;
        this.setState("review", "Counting session started. Speak each item, count, unit, and date.");
        this.renderCountingSession();
      } catch (err) {
        this.setState("not_saved", err.message);
      }
    },

    renderCountingSession() {
      const host = this.barEl?.querySelector("[data-va-review-host]");
      if (!host) return;
      const s = this.activeSession;
      if (!s) {
        host.innerHTML = "";
        return;
      }
      const rowsHtml = (s.lines || []).length
        ? s.lines.map((l) => `
            <div class="hl-voice-session-row">
              <div>
                <strong>${esc(l.quantity)} ${esc(l.unit)} — ${esc(l.item_name)}</strong>
                <div style="font-size:13.5px;color:#435750">${esc(l.date_label_type || "date")}: ${esc(l.date_value || "no date")} (${esc(l.date_precision)})</div>
              </div>
              <span class="hl-voice-src-tag" data-src="provided">Line ${esc(l.line_id.slice(-4))}</span>
            </div>
          `).join("")
        : `<p style="margin:0;color:#435750">No items yet. Tap <strong>Tap to speak</strong> and say e.g. "20 cans of peas best by Jan 2028".</p>`;

      host.innerHTML = `
        <div class="hl-voice-review" role="region" aria-label="Multi-item counting session">
          <div class="hl-voice-review-head">
            <h3 class="hl-voice-review-title">Counting Session (${esc(s.line_count)} items, ${esc(s.total_units)} total)</h3>
            <span class="hl-voice-src-tag" data-src="verified_record">Draft — Say "actually 8 more, not 6" or "undo"</span>
          </div>
          <div class="hl-voice-session-list">${rowsHtml}</div>
          <div class="hl-voice-review-actions">
            <button type="button" class="hl-voice-confirm-btn" data-va-confirm-session ${s.line_count ? "" : "disabled"}>Confirm &amp; Reconcile All (${esc(s.line_count)})</button>
            <button type="button" class="hl-voice-stop-btn" data-va-cancel-session>Cancel Session</button>
          </div>
        </div>
      `;

      host.querySelector("[data-va-confirm-session]")?.addEventListener("click", async () => {
        try {
          await voiceApi(`/counting-sessions/${s.session_id}/confirm`, {
            method: "POST",
            body: JSON.stringify({ confirmed: true, revision: s.revision, idempotency_key: newId("vcsidem") }),
          });
          this.activeSession = null;
          this.renderCountingSession();
          this.setState("saved", "Counting session reconciled and saved.");
        } catch (err) {
          this.setState("not_saved", err.message);
        }
      });

      host.querySelector("[data-va-cancel-session]")?.addEventListener("click", async () => {
        voiceApi(`/counting-sessions/${s.session_id}/cancel`, { method: "POST" }).catch(() => {});
        this.activeSession = null;
        this.renderCountingSession();
        this.setState("ready", "Counting session cancelled. Nothing was saved.");
      });
    },

    openPreferencesModal() {
      const modal = document.getElementById("modal");
      const body = document.getElementById("modal-content");
      if (!modal || !body) return;
      const p = this.preferences;
      const locales = (this.config && this.config.supported_locales) || {
        "en-US": { label: "English (US)" },
        "es-US": { label: "Español (EE. UU.)" },
      };

      body.innerHTML = `
        <h2 id="modal-title" style="margin-top:0">Voice &amp; Comfort Preferences</h2>
        <p style="margin-top:0;color:#435750">Personal comfort settings only — these never change your pantry role or permissions.</p>

        <div class="hl-va-pref-group">
          <strong>Support Level</strong>
          <div class="hl-va-seg-row" data-va-pref-seg="guidance_level">
            <button type="button" class="hl-va-seg-btn ${p.guidance_level === "guided" ? "is-active" : ""}" data-val="guided">Guided (1 step)</button>
            <button type="button" class="hl-va-seg-btn ${p.guidance_level === "assisted" ? "is-active" : ""}" data-val="assisted">Assisted (Tips)</button>
            <button type="button" class="hl-va-seg-btn ${p.guidance_level === "independent" ? "is-active" : ""}" data-val="independent">Independent</button>
          </div>
        </div>

        <div class="hl-va-pref-group">
          <strong>Text Size</strong>
          <div class="hl-va-seg-row" data-va-pref-seg="text_size">
            <button type="button" class="hl-va-seg-btn ${p.text_size === "standard" ? "is-active" : ""}" data-val="standard">Standard</button>
            <button type="button" class="hl-va-seg-btn ${p.text_size === "large" ? "is-active" : ""}" data-val="large">Large</button>
            <button type="button" class="hl-va-seg-btn ${p.text_size === "extra_large" ? "is-active" : ""}" data-val="extra_large">Extra Large</button>
          </div>
        </div>

        <div class="hl-va-pref-group">
          <label for="va-pref-lang"><strong>Speech Language</strong></label>
          <select id="va-pref-lang">
            ${Object.entries(locales).map(([k, info]) => `<option value="${esc(k)}" ${p.language === k ? "selected" : ""}>${esc(info.label)}</option>`).join("")}
          </select>
          <label for="va-pref-pause" style="margin-top:6px"><strong>Pause Tolerance (speaking pace)</strong></label>
          <select id="va-pref-pause">
            <option value="1500" ${p.pause_tolerance_ms <= 1800 ? "selected" : ""}>Quick (1.5 seconds)</option>
            <option value="2500" ${p.pause_tolerance_ms > 1800 && p.pause_tolerance_ms <= 3500 ? "selected" : ""}>Normal (2.5 seconds)</option>
            <option value="4500" ${p.pause_tolerance_ms > 3500 && p.pause_tolerance_ms <= 5500 ? "selected" : ""}>Unhurried (4.5 seconds)</option>
            <option value="6500" ${p.pause_tolerance_ms > 5500 ? "selected" : ""}>Extra Time (6.5 seconds)</option>
          </select>
        </div>

        <div class="hl-va-pref-group">
          <label style="display:flex;align-items:center;gap:10px;cursor:pointer"><input type="checkbox" id="va-pref-voice" ${p.voice_enabled ? "checked" : ""}> <span>Show "Tap to speak" microphone controls</span></label>
          <label style="display:flex;align-items:center;gap:10px;cursor:pointer"><input type="checkbox" id="va-pref-motion" ${p.reduced_motion ? "checked" : ""}> <span>Reduced motion (no animations)</span></label>
          <label style="display:flex;align-items:center;gap:10px;cursor:pointer"><input type="checkbox" id="va-pref-readback" ${p.spoken_readback_enabled ? "checked" : ""}> <span>Spoken readback of prompts (off by default)</span></label>
          <label style="display:flex;align-items:center;gap:10px;cursor:pointer"><input type="checkbox" id="va-pref-priv-rb" ${p.private_readback_allowed ? "checked" : ""}> <span>Allow reading neighbor names aloud (use headphones in shared spaces)</span></label>
        </div>

        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:12px">
          <button type="button" id="va-pref-save" class="hl-voice-confirm-btn">Save Preferences</button>
          <button type="button" id="va-pref-close" class="hl-voice-secondary-btn">Close</button>
        </div>
      `;

      const draftPrefs = Object.assign({}, p);
      body.querySelectorAll("[data-va-pref-seg]").forEach((grp) => {
        const key = grp.getAttribute("data-va-pref-seg");
        grp.querySelectorAll(".hl-va-seg-btn").forEach((btn) => {
          btn.onclick = () => {
            grp.querySelectorAll(".hl-va-seg-btn").forEach((b) => b.classList.remove("is-active"));
            btn.classList.add("is-active");
            draftPrefs[key] = btn.getAttribute("data-val");
          };
        });
      });

      body.querySelector("#va-pref-close")?.addEventListener("click", () => modal.close());
      body.querySelector("#va-pref-save")?.addEventListener("click", async () => {
        draftPrefs.language = body.querySelector("#va-pref-lang")?.value || "en-US";
        draftPrefs.pause_tolerance_ms = Number(body.querySelector("#va-pref-pause")?.value || 2500);
        draftPrefs.voice_enabled = Boolean(body.querySelector("#va-pref-voice")?.checked);
        draftPrefs.reduced_motion = Boolean(body.querySelector("#va-pref-motion")?.checked);
        draftPrefs.spoken_readback_enabled = Boolean(body.querySelector("#va-pref-readback")?.checked);
        draftPrefs.private_readback_allowed = Boolean(body.querySelector("#va-pref-priv-rb")?.checked);
        try {
          const res = await voiceApi("/preferences", { method: "PUT", body: JSON.stringify(draftPrefs) });
          this.preferences = Object.assign({}, this.preferences, res.preferences || draftPrefs);
          this.applyPresentationPreferences();
          modal.close();
          this.mountIntoCurrentView();
        } catch (err) {
          alert(err.message);
        }
      });

      if (typeof modal.showModal === "function" && !modal.open) modal.showModal();
    },

    mountIntoCurrentView() {
      const content = document.getElementById("content");
      if (!content) return;
      // Do not mount on login/auth screen
      if (content.querySelector(".auth-card, #login-form")) return;

      const view = (location.hash || "#home").replace(/^#/, "").split("/")[0] || "home";
      if (!["home", "households", "distribution", "inventory", "volunteers", "reports"].includes(view)) return;

      // Remove stale bar if re-rendering
      const existing = content.querySelector(".hl-voice-bar");
      if (existing) existing.remove();

      if (this.config && this.config.flags && !this.config.flags.voice_enabled) return;
      if (!this.preferences.voice_enabled) return;

      const tips = VIEW_TIPS[view] || VIEW_TIPS.home;
      const showTips = this.preferences.guidance_level !== "independent";
      const supported = this.adapter.isSupported();

      const bar = document.createElement("section");
      bar.className = "hl-voice-bar";
      bar.setAttribute("aria-label", "Voice assistant and quick entry");
      bar.setAttribute("data-guidance", this.preferences.guidance_level || "assisted");
      bar.innerHTML = `
        <div class="hl-voice-bar-top">
          <button type="button" class="hl-voice-mic-btn" data-va-mic-btn ${supported ? "" : "disabled"} aria-pressed="false">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <path d="M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3Z"/>
              <path d="M19 10v2a7 7 0 0 1-14 0v-2"/>
              <line x1="12" x2="12" y1="19" y2="22"/>
            </svg>
            <span data-va-mic-label>Tap to speak</span>
          </button>
          <button type="button" class="hl-voice-stop-btn" data-va-stop-btn hidden>Stop</button>
          <button type="button" class="hl-voice-secondary-btn" data-va-cancel-btn hidden>Cancel</button>
          <div class="hl-voice-input-wrap">
            <label class="skip-link" for="va-transcript-input">Spoken or typed pantry task</label>
            <input id="va-transcript-input" class="hl-voice-input" data-va-input type="text" placeholder="Tap to speak, or type a pantry task naturally…" autocomplete="off">
            <button type="button" class="hl-voice-go-btn" data-va-submit-btn>Review</button>
          </div>
          ${view === "inventory" ? `<button type="button" class="hl-voice-secondary-btn" data-va-count-session-btn>Count Session</button>` : ""}
          <button type="button" class="hl-voice-secondary-btn" data-va-prefs-btn aria-label="Voice and comfort preferences">Comfort</button>
        </div>
        <div class="hl-voice-meta-row">
          <span class="hl-voice-state-pill" data-va-state-pill data-state="${supported ? "ready" : "unavailable"}">${supported ? STATE_LABELS.ready : STATE_LABELS.unavailable}</span>
          <span data-va-status-msg role="status" aria-live="polite">${supported ? "Nothing is saved until you review and confirm." : "Voice is unavailable in this browser. Typing and touch forms work normally."}</span>
        </div>
        ${showTips ? `
          <div class="hl-voice-tip">
            <span><strong>Try saying:</strong></span>
            <div style="display:flex;gap:6px;flex-wrap:wrap">
              ${tips.slice(0, 2).map((t) => `<button type="button" class="hl-voice-example-chip" data-va-example="${esc(t)}">"${esc(t)}"</button>`).join("")}
            </div>
          </div>
        ` : ""}
        <div class="hl-voice-warning" data-va-help-offer hidden>
          Having trouble with voice? You can type right in the box above or use the standard pantry buttons below anytime.
        </div>
        <div data-va-review-host></div>
      `;

      // Place calmly at top of Bento Home or right below subpage heading
      const targetAnchor = content.querySelector(".bento-greeting, .graphite-heading");
      if (targetAnchor && targetAnchor.parentNode) {
        targetAnchor.parentNode.insertBefore(bar, targetAnchor.nextSibling);
      } else {
        content.prepend(bar);
      }
      this.barEl = bar;

      const inputEl = bar.querySelector("[data-va-input]");
      const micBtn = bar.querySelector("[data-va-mic-btn]");
      const stopBtn = bar.querySelector("[data-va-stop-btn]");
      const cancelBtn = bar.querySelector("[data-va-cancel-btn]");
      const submitBtn = bar.querySelector("[data-va-submit-btn]");

      micBtn?.addEventListener("click", () => {
        if (this.state === "listening") {
          this.adapter.stop();
          return;
        }
        this.setState("listening", "Listening… Speak naturally, then tap Stop or pause.");
        this.adapter.start({
          lang: this.preferences.language || "en-US",
          pauseToleranceMs: this.preferences.pause_tolerance_ms || 2500,
          onInterim: (txt) => { if (inputEl) inputEl.value = txt; },
          onFinal: (txt) => {
            if (inputEl) inputEl.value = txt;
            this.submitTranscript(txt, view, "voice");
          },
          onError: (code, friendly) => {
            this.setState(code === "unsupported" ? "unavailable" : "stopped", friendly);
          },
          onEnd: () => {
            if (this.state === "listening") {
              const typed = inputEl?.value.trim();
              if (typed) this.submitTranscript(typed, view, "voice");
              else this.setState("ready", "Listening stopped. Tap to speak or type above.");
            }
          },
        });
      });

      stopBtn?.addEventListener("click", () => this.adapter.stop());
      cancelBtn?.addEventListener("click", () => {
        this.stopAllCapture();
        if (this.activeDraft) this.cancelDraft();
        if (this.activeSession) {
          voiceApi(`/counting-sessions/${this.activeSession.session_id}/cancel`, { method: "POST" }).catch(() => {});
          this.activeSession = null;
          this.renderCountingSession();
        }
        if (inputEl) inputEl.value = "";
        this.setState("ready", "Cancelled. Nothing was saved.");
      });

      submitBtn?.addEventListener("click", () => {
        this.submitTranscript(inputEl?.value || "", view, "text");
      });

      inputEl?.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          this.submitTranscript(inputEl.value, view, "text");
        }
      });

      bar.querySelectorAll("[data-va-example]").forEach((chip) => {
        chip.addEventListener("click", () => {
          const ex = chip.getAttribute("data-va-example") || "";
          if (inputEl) inputEl.value = ex;
          this.submitTranscript(ex, view, "text");
        });
      });

      bar.querySelector("[data-va-count-session-btn]")?.addEventListener("click", () => this.startCountingSession());
      bar.querySelector("[data-va-prefs-btn]")?.addEventListener("click", () => this.openPreferencesModal());

      if (this.activeDraft) this.renderDraftReview();
      else if (this.activeSession) this.renderCountingSession();
    },
  };

  // Lifecycle safety: cancel active capture on navigation, background tab, or logout
  window.addEventListener("hashchange", () => {
    controller.stopAllCapture();
    controller.errorCountInView = 0;
    setTimeout(() => controller.mountIntoCurrentView(), 120);
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) controller.stopAllCapture();
  });

  // Observe main#content re-renders from app.js so voice bar stays smoothly integrated
  let mountTimer = null;
  function initObserver() {
    const main = document.getElementById("content");
    if (!main) return;
    const obs = new MutationObserver(() => {
      if (main.querySelector(".hl-voice-bar") || main.querySelector(".auth-card, #login-form")) return;
      clearTimeout(mountTimer);
      mountTimer = setTimeout(() => controller.mountIntoCurrentView(), 80);
    });
    obs.observe(main, { childList: true });
  }

  // Expose controlled test harness (never bypasses server draft/confirm validation)
  window.__hlVoiceController = controller;
  window.__hlVoiceTestHarness = {
    simulateUtterance(transcript, view = "home") {
      return controller.submitTranscript(transcript, view, "voice");
    },
    clearOnLogout() {
      controller.clearSensitiveStateOnLogout();
    },
  };

  document.addEventListener("DOMContentLoaded", async () => {
    initObserver();
    await controller.loadConfig();
    controller.mountIntoCurrentView();
  });
})();
