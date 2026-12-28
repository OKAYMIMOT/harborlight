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
      this._initTimer = null;
      this._audioCtx = null;
      this._mediaStream = null;
      this._rafId = 0;
    }
    isSupported() {
      return typeof window !== "undefined" && Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
    }
    _stopMeter() {
      if (this._rafId) {
        cancelAnimationFrame(this._rafId);
        this._rafId = 0;
      }
      if (this._mediaStream) {
        try { this._mediaStream.getTracks().forEach(t => t.stop()); } catch (_) {}
        this._mediaStream = null;
      }
      if (this._audioCtx) {
        try { this._audioCtx.close(); } catch (_) {}
        this._audioCtx = null;
      }
    }
    _startMeter(onLevels) {
      if (!onLevels || !navigator.mediaDevices?.getUserMedia) return;
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      navigator.mediaDevices.getUserMedia({ audio: true }).then(stream => {
        if (!this._active) {
          stream.getTracks().forEach(t => t.stop());
          return;
        }
        this._mediaStream = stream;
        const ctx = new AC();
        this._audioCtx = ctx;
        const src = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 64;
        analyser.smoothingTimeConstant = 0.65;
        src.connect(analyser);
        const bins = new Uint8Array(analyser.frequencyBinCount);
        const tick = () => {
          if (!this._active) return;
          analyser.getByteFrequencyData(bins);
          const levels = [];
          for (let i = 0; i < 10; i++) {
            const v = bins[i + 1] || 0;
            levels.push(Math.max(0.18, Math.min(1.0, (v / 190) + 0.14)));
          }
          onLevels(levels);
          this._rafId = requestAnimationFrame(tick);
        };
        this._rafId = requestAnimationFrame(tick);
      }).catch(() => {});
    }
    start({ lang = "en-US", pauseToleranceMs = 4000, onListening, onLevels, onInterim, onFinal, onError, onEnd }) {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        onError && onError("unsupported", "Microphone speech is not supported in this browser. You can use the pantry buttons below.");
        return false;
      }
      this.cancel();
      const rec = new SR();
      rec.lang = lang || "en-US";
      rec.interimResults = true;
      rec.continuous = true;
      rec.maxAlternatives = 1;
      this._rec = rec;
      this._active = true;
      let finalAccum = "";
      let lastHeard = "";
      let heardAnySpeech = false;
      let endedWithError = false;
      let speaking = false;

      const clearTimers = () => {
        clearTimeout(this._pauseTimer);
        clearTimeout(this._initTimer);
      };

      // Give volunteers time to start, and wait through natural pauses.
      this._initTimer = setTimeout(() => {
        if (this._active && !heardAnySpeech) {
          this.stop();
        }
      }, 20000);

      // Post-speech silence timer only starts AFTER user actually starts speaking
      const scheduleSilenceStop = () => {
        clearTimeout(this._pauseTimer);
        // A sentence fragment or a trailing conjunction often signals more to come.
        const unfinished = /(?:\b(?:and|or|with|of|by|for|to|at|on|um|uh|the|a|an)|[,;:])\s*$/i.test(lastHeard);
        const base = Math.max(4000, Math.min(8000, pauseToleranceMs || 4000));
        const waitMs = unfinished ? Math.max(base, 7500) : base;
        this._pauseTimer = setTimeout(() => {
          if (this._active && heardAnySpeech && !speaking) this.stop();
        }, waitMs);
      };

      rec.onaudiostart = () => {
        if (this._active) {
          if (onListening) onListening();
          this._startMeter(onLevels);
        }
      };

      rec.onspeechstart = () => {
        speaking = true;
        heardAnySpeech = true;
        clearTimeout(this._initTimer);
        clearTimeout(this._pauseTimer);
        if (this._active && onListening) onListening();
      };
      rec.onspeechend = () => {
        speaking = false;
        scheduleSilenceStop();
      };

      rec.onresult = (ev) => {
        heardAnySpeech = true;
        clearTimeout(this._initTimer);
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
        const combined = (finalAccum + (finalAccum && interim ? " " : "") + interim).trim();
        if (combined) {
          lastHeard = combined;
          if (onInterim) onInterim(combined);
        }
        if (finalAccum && onFinal) onFinal(finalAccum);
        // Final recognition is not the same as finishing the entire task.
        // A deliberate "that's all" / "I'm done" is an optional early finish.
        if (!interim && /[.!?,]?\s+(?:that's all|i'm done)[.!?]?$/i.test(finalAccum)) {
          finalAccum = finalAccum.replace(/[.!?,]?\s+(?:that's all|i'm done)[.!?]?$/i, "").trim();
          lastHeard = finalAccum;
          this.stop();
          return;
        }
        if (!speaking) scheduleSilenceStop();
      };

      rec.onerror = (ev) => {
        clearTimers();
        this._stopMeter();
        this._active = false;
        const code = String(ev?.error || "error");
        // If we already captured spoken words before a minor timeout/no-speech, deliver them instead of failing!
        if (lastHeard && (code === "no-speech" || code === "aborted")) {
          return;
        }
        endedWithError = true;
        const friendly = {
          "not-allowed": "Microphone access is blocked. Allow microphone permission in your browser bar and tap again.",
          "service-not-allowed": "Speech service is blocked on this device. Use the pantry buttons below.",
          "audio-capture": "No microphone was detected or another app is using it.",
          "no-speech": "I didn't hear anything yet — tap the microphone and speak clearly.",
          "network": "Speech service couldn't connect right now. Try again in a moment.",
          "aborted": "Listening stopped.",
        }[code] || `Microphone stopped (${code}). Tap to try again.`;
        onError && onError(code, friendly);
      };

      rec.onend = () => {
        clearTimers();
        this._stopMeter();
        this._active = false;
        if (endedWithError) return;
        // Preserve interim speech if browser ended before marking final — NEVER discard what user said!
        const captured = (lastHeard || finalAccum).trim();
        onEnd && onEnd(captured);
      };

      try {
        rec.start();
        return true;
      } catch (_) {
        clearTimers();
        this._active = false;
        onError && onError("start_failed", "Could not start the microphone. Tap again to retry.");
        return false;
      }
    }
    stop() {
      clearTimeout(this._pauseTimer);
      clearTimeout(this._initTimer);
      this._stopMeter();
      this._active = false;
      if (this._rec) {
        try { this._rec.stop(); } catch (_) {}
        this._rec = null;
      }
    }
    cancel() {
      clearTimeout(this._pauseTimer);
      clearTimeout(this._initTimer);
      this._stopMeter();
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
      pause_tolerance_ms: 4000,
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
    captureEpoch: 0,
    requestEpoch: 0,
    confirming: false,
    configLoading: false,
    _mounting: false,

    hydrateCachedConfig() {
      try {
        const raw = sessionStorage.getItem("hl_va_cfg_v1");
        if (!raw) return;
        const parsed = JSON.parse(raw);
        if (parsed && parsed.preferences) {
          this.preferences = Object.assign({}, this.preferences, parsed.preferences);
        }
        if (parsed && parsed.flags) {
          this.config = Object.assign({}, this.config || {}, { flags: parsed.flags, supported_locales: parsed.supported_locales });
        }
        this.applyPresentationPreferences();
      } catch (_) {}
    },

    async loadConfig() {
      const epoch = this.requestEpoch;
      try {
        const prevVoice = this.config?.flags?.voice_enabled;
        const prevGuide = this.preferences.guidance_level;
        const prevPrefVoice = this.preferences.voice_enabled;
        const cfg = await voiceApi("/config");
        if (epoch !== this.requestEpoch) return null;
        this.config = cfg;
        if (cfg.preferences) {
          this.preferences = Object.assign({}, this.preferences, cfg.preferences);
        }
        try {
          sessionStorage.setItem("hl_va_cfg_v1", JSON.stringify({
            flags: cfg.flags,
            preferences: this.preferences,
            supported_locales: cfg.supported_locales,
          }));
        } catch (_) {}
        this.applyPresentationPreferences();
        // Only re-mount if server changed kill switch or guidance visibility
        if (
          !this.barEl ||
          prevVoice !== cfg.flags?.voice_enabled ||
          prevGuide !== this.preferences.guidance_level ||
          prevPrefVoice !== this.preferences.voice_enabled
        ) {
          this.mountIntoCurrentView();
        }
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
      this.captureEpoch++;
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
      this.requestEpoch++;
      this.activeDraft = null;
      this.activeSession = null;
      this.config = null;
      this.configLoading = false;
      this.confirming = false;
      this.state = "ready";
      this.barEl?.remove();
      this.barEl = null;
      try { sessionStorage.removeItem("hl_va_cfg_v1"); } catch (_) {}
    },

    showPanel(show = true) {
      const panel = this.barEl?.querySelector("[data-va-panel]");
      if (panel) panel.hidden = !show;
      this.barEl?.querySelector("[data-va-mic-btn]")?.setAttribute("aria-expanded", String(show));
    },

    setState(nextState, message) {
      this.state = nextState;
      clearTimeout(this._autoCollapseTimer);
      if (!this.barEl) return;
      const bar = this.barEl;
      bar.dataset.state = nextState;
      const listening = nextState === "listening";
      const processing = nextState === "processing";
      const saved = nextState === "saved";
      const hasDraft = Boolean(this.activeDraft || this.activeSession);
      const restart = Boolean(this.activeDraft);
      bar.dataset.restart = String(restart);
      const micBtn = bar.querySelector("[data-va-mic-btn]");
      const labelEl = bar.querySelector("[data-va-mic-label]");
      const subEl = bar.querySelector("[data-va-mic-sub]");
      const actionEl = bar.querySelector("[data-va-mic-action]");
      const msgEl = bar.querySelector("[data-va-status-msg]");
      const captionEl = bar.querySelector("[data-va-caption]");

      if (micBtn) {
        micBtn.setAttribute("aria-pressed", String(listening));
        micBtn.disabled = processing;
        micBtn.setAttribute("aria-label", listening ? "Stop listening" : restart ? "Start over — discard unsaved draft" : "Speak to Harborlight");
      }
      if (labelEl) {
        labelEl.textContent = listening
          ? "Listening…"
          : processing
            ? "Checking your details…"
            : saved
              ? (message || "Done!")
              : restart ? "Start over" : "Speak to Harborlight";
      }
      if (actionEl) {
        actionEl.textContent = listening ? "Tap to stop" : restart && !processing ? "Tap to speak again" : "";
        actionEl.hidden = !actionEl.textContent;
      }
      if (!listening) {
        bar.querySelectorAll(".hl-voice-wave i").forEach(el => { el.style.transform = ""; el.style.animation = ""; el.style.opacity = ""; });
      }
      if (msgEl) {
        msgEl.textContent = listening || saved || nextState === "ready" || nextState === "review" ? "" : (message || "");
      }
      if (captionEl && nextState === "ready") {
        captionEl.textContent = "";
      }

      // Keep UI ultra-clean: only expand drawer when actively listening (with live caption), reviewing a draft, or showing a status notice
      const shouldExpand = Boolean(
        hasDraft ||
        listening ||
        (processing && Boolean(captionEl?.textContent)) ||
        (nextState !== "ready" && nextState !== "saved" && nextState !== "processing" && message)
      );
      this.showPanel(shouldExpand);

      // Smoothly return to calm idle ribbon after "Done!" confirmation
      if (saved) {
        this._autoCollapseTimer = setTimeout(() => {
          if (this.state === "saved" && !this.activeDraft && !this.activeSession) {
            this.setState("ready", "");
          }
        }, 2600);
      }
    },

    async submitTranscript(transcript, viewName, sourceMode = "voice") {
      if (this.state === "processing" || this.confirming || this.activeDraft) return;
      const requestEpoch = ++this.requestEpoch;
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
          if (requestEpoch !== this.requestEpoch) return;
          this.activeSession = updated;
          this.setState("review", updated.notice || "Item added to counting draft.");
          this.renderCountingSession();
          this.speakIfAllowed(updated.notice || "Added to counting session.", false);
        } catch (err) {
          if (requestEpoch !== this.requestEpoch) return;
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
        if (requestEpoch !== this.requestEpoch) {
          if (draft.draft_id) voiceApi(`/draft/${draft.draft_id}/cancel`, { method: "POST" }).catch(() => {});
          return;
        }
        this.activeDraft = draft;
        this.errorCountInView = 0;
        if (draft.clarifications && draft.clarifications.length > 0) {
          this.setState("clarification", draft.clarifications[0].question);
          this.speakIfAllowed(draft.clarifications[0].question, false);
        } else {
          this.setState("review", "");
          this.speakIfAllowed(`Draft ready for ${draft.workflow_title}. Please review and confirm.`, false);
        }
        this.renderDraftReview();
      } catch (err) {
        if (requestEpoch !== this.requestEpoch) return;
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
                <span>${esc(k.replace(/_/g, " ").replace(/^./, c => c.toUpperCase()))}</span>
                ${["missing","ambiguous"].includes(st) ? `<span class="hl-voice-src-tag" data-src="${esc(st)}">${esc(stLabel)}</span>` : ""}
              </label>
              <input id="va-f-${esc(k)}" data-va-edit-field="${esc(k)}" ${["quantity","amount","individuals_served","bag_quantity","household_size","prepared_qty"].includes(k) ? 'inputmode="decimal"' : ""} value="${esc(displayVal)}">
            </div>
          `;
        }
        bodyHtml += `</div>`;
      }

      const canConfirm = d.workflow_id === "operational_help" || d.ready_to_confirm;
      const heard = this.barEl?.querySelector("[data-va-caption]")?.textContent || "";
      host.innerHTML = `
        <div class="hl-voice-review" role="region" aria-label="Review voice draft">
          <div class="hl-voice-review-head">
            <div><h3 class="hl-voice-review-title">${esc(d.workflow_title)}</h3>
              <p class="hl-voice-review-hint">Check the details. Tap any field to change it.</p></div>
          </div>
          ${bodyHtml}
          ${heard ? `<details class="hl-voice-heard"><summary>What I heard</summary><p>${esc(heard)}</p></details>` : ""}
          <div class="hl-voice-review-actions">
            <button type="button" class="hl-voice-confirm-btn" data-va-confirm-btn ${canConfirm ? "" : "disabled"}>${esc(d.workflow_id === "operational_help" ? (d.confirm_label || "Continue") : "Save")}</button>
            <button type="button" class="hl-voice-cancel-link" data-va-cancel-draft-btn>Cancel</button>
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

      const confirmBtn = host.querySelector("[data-va-confirm-btn]");
      if (confirmBtn) {
        const inputs = [...host.querySelectorAll("[data-va-edit-field]")];
        const original = new Map(inputs.map(input => [input, input.value]));
        const dirty = () => inputs.some(input => input.value !== original.get(input));
        inputs.forEach(input => input.addEventListener("input", () => {
          confirmBtn.disabled = !canConfirm && !dirty();
        }));
        confirmBtn.onclick = async () => {
          if (confirmBtn.disabled || this.confirming || this.state === "processing") return;
          const updates = {};
          for (const input of inputs) {
            if (input.value === original.get(input)) continue;
            const key = input.dataset.vaEditField;
            let value = input.value.trim();
            if (["quantity","amount","individuals_served","bag_quantity","household_size","prepared_qty","household_id","delivery_id"].includes(key) && value !== "") {
              value = Number(value);
              if (!Number.isFinite(value)) {
                this.setState("not_saved", "Please enter a valid number.");
                input.focus();
                return;
              }
            } else if (key === "items") {
              value = value.split(",").map(x => x.trim()).filter(Boolean);
            }
            updates[key] = value;
          }
          if (Object.keys(updates).length) {
            // One explicit Save click validates edits before committing the exact
            // reviewed revision. If validation changes anything, review again.
            const draftId = d.draft_id;
            const epoch = this.requestEpoch;
            const expected = Object.assign({}, d.fields, updates);
            const previousWarnings = JSON.stringify(d.warnings || []);
            inputs.forEach(input => input.disabled = true);
            host.querySelectorAll("button").forEach(button => button.disabled = true);
            this.setState("processing", "Checking your changes…");
            try {
              const updated = await voiceApi(`/draft/${draftId}`, {
                method: "PATCH",
                body: JSON.stringify({ revision: d.revision, field_updates: updates }),
              });
              if (epoch !== this.requestEpoch) return;
              this.activeDraft = updated;
              const unchanged = Object.keys(expected).every(key =>
                JSON.stringify(expected[key]) === JSON.stringify(updated.fields?.[key])
              ) && Object.keys(updated.fields || {}).every(key => key in expected);
              const reviewed = updated.ready_to_confirm && unchanged &&
                !(updated.clarifications || []).length &&
                JSON.stringify(updated.warnings || []) === previousWarnings;
              this.renderDraftReview();
              this.setState(updated.ready_to_confirm ? "review" : "clarification",
                updated.clarifications?.[0]?.question || "");
              if (!reviewed) {
                if (updated.ready_to_confirm) this.setState("not_saved", "Please check the updated details, then tap Save.");
                return;
              }
            } catch (err) {
              if (epoch !== this.requestEpoch) return;
              inputs.forEach(input => input.disabled = false);
              host.querySelectorAll("button").forEach(button => button.disabled = false);
              this.setState("not_saved", err.message);
              return;
            }
          }
          await this.confirmDraft();
        };
      }

      const cancelBtn = host.querySelector("[data-va-cancel-draft-btn]");
      if (cancelBtn) {
        cancelBtn.onclick = () => this.cancelDraft();
      }
    },

    async patchDraft(fieldUpdates) {
      if (!this.activeDraft || this.confirming || this.state === "processing") return;
      const epoch = this.requestEpoch;
      this.barEl?.querySelectorAll("[data-va-review-host] button").forEach(b => b.disabled = true);
      this.setState("processing", "Updating your draft…");
      try {
        const updated = await voiceApi(`/draft/${this.activeDraft.draft_id}`, {
          method: "PATCH",
          body: JSON.stringify({
            revision: this.activeDraft.revision,
            field_updates: fieldUpdates,
          }),
        });
        if (epoch !== this.requestEpoch) return;
        this.activeDraft = updated;
        this.setState(updated.ready_to_confirm ? "review" : "clarification", updated.ready_to_confirm ? "Updated. Ready to confirm." : updated.clarifications[0]?.question || "Please complete missing fields.");
        this.renderDraftReview();
      } catch (err) {
        if (epoch !== this.requestEpoch) return;
        this.renderDraftReview();
        this.setState("not_saved", err.message);
      }
    },

    async confirmDraft() {
      const d = this.activeDraft;
      if (!d || this.confirming || this.state === "processing") return;
      const epoch = this.requestEpoch;
      if (d.workflow_id === "operational_help") {
        const target = d.fields?.target_view || "#home";
        this.activeDraft = null;
        this.renderDraftReview();
        this.setState("saved", "Navigating…");
        if (target.startsWith("#")) location.hash = target;
        return;
      }
      try {
        this.confirming = true;
        this.barEl?.querySelectorAll("[data-va-review-host] button").forEach(b => b.disabled = true);
        this.setState("processing", "Saving…");
        const res = await voiceApi(`/draft/${d.draft_id}/confirm`, {
          method: "POST",
          body: JSON.stringify({
            confirmed: true,
            revision: d.revision,
            idempotency_key: newId("vaidem"),
          }),
        });
        if (epoch !== this.requestEpoch) return;
        const elapsed = this.draftStartTs ? Date.now() - this.draftStartTs : 0;
        voiceApi("/telemetry", {
          method: "POST",
          body: JSON.stringify({ workflow_id: d.workflow_id, input_mode: "voice", outcome: "completed", duration_ms: elapsed }),
        }).catch(() => {});
        this.activeDraft = null;
        this.renderDraftReview();
        this.confirming = false;
        this.setState("saved", `${d.workflow_title} saved.`);
        this.speakIfAllowed(`${d.workflow_title} saved.`, false);
        const inp = this.barEl?.querySelector("[data-va-input]");
        if (inp) inp.value = "";
        if (typeof window.render === "function") {
          setTimeout(() => window.render(), 250);
        }
        return res;
      } catch (err) {
        if (epoch !== this.requestEpoch) return;
        this.confirming = false;
        this.renderDraftReview();
        this.setState("not_saved", err.message);
      }
    },

    async cancelDraft() {
      if (this.confirming) return;
      this.requestEpoch++;
      const d = this.activeDraft;
      this.activeDraft = null;
      this.renderDraftReview();
      if (d) {
        voiceApi(`/draft/${d.draft_id}/cancel`, { method: "POST" }).catch(() => {});
      }
      this.setState("ready", "Draft cancelled. Nothing was saved.");
    },

    async startCountingSession() {
      if (this.activeSession || this.activeDraft || this.state === "processing") return;
      const epoch = ++this.requestEpoch;
      this.setState("processing", "Starting count…");
      try {
        const sess = await voiceApi("/counting-sessions", { method: "POST" });
        if (epoch !== this.requestEpoch) {
          voiceApi(`/counting-sessions/${sess.session_id}/cancel`, { method: "POST" }).catch(() => {});
          return;
        }
        this.activeSession = sess;
        this.activeDraft = null;
        this.setState("review", "Counting session started. Speak each item, count, unit, and date.");
        this.renderCountingSession();
      } catch (err) {
        if (epoch !== this.requestEpoch) return;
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
        if (this.confirming) return;
        const epoch = this.requestEpoch;
        this.confirming = true;
        host.querySelectorAll("button").forEach(b => b.disabled = true);
        this.setState("processing", "Saving count…");
        try {
          await voiceApi(`/counting-sessions/${s.session_id}/confirm`, {
            method: "POST",
            body: JSON.stringify({ confirmed: true, revision: s.revision, idempotency_key: newId("vcsidem") }),
          });
          if (epoch !== this.requestEpoch) return;
          this.activeSession = null;
          this.renderCountingSession();
          this.confirming = false;
          this.setState("saved", "Counting session reconciled and saved.");
        } catch (err) {
          if (epoch !== this.requestEpoch) return;
          this.confirming = false;
          this.renderCountingSession();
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
      if (this._mounting) return;
      const content = document.getElementById("content");
      if (!content || !content.children.length || content.querySelector(".auth-card, #login-form")) return;
      this._mounting = true;
      try {
      const view = (location.hash || "#home").replace(/^#/, "").split("/")[0] || "home";
      const settings = content.querySelector(".settings-account-actions");
      if (view === "settings" && settings) {
        if (!content.querySelector("[data-va-settings-panel]")) {
          const prefs = document.createElement("section");
          prefs.className = "panel";
          prefs.setAttribute("data-va-settings-panel", "");
          prefs.innerHTML = '<div class="panel-head"><h2>Accessibility</h2></div><button type="button" class="secondary" data-va-prefs-btn>Voice &amp; comfort preferences</button>';
          prefs.querySelector("button").onclick = async () => {
            await this.loadConfig();
            this.openPreferencesModal();
          };
          settings.before(prefs);
        }
        return;
      }
      if (!["home", "households", "distribution", "inventory", "volunteers", "reports"].includes(view)) return;
      const grid = view === "home" ? content.querySelector(".bento-home .bento-grid") : null;
      const heading = view !== "home" ? content.querySelector(".simple-page-head, .graphite-heading, .subpage-back-row") : null;
      if (!grid && !heading) return; // wait for the real, authenticated workspace
      if (!this.config && !this.configLoading) {
        this.configLoading = true;
        this.loadConfig().finally(() => { this.configLoading = false; });
      }
      if ((this.config && this.config.flags?.voice_enabled === false) || !this.preferences.voice_enabled) {
        content.querySelector(".hl-voice-bar")?.remove();
        return;
      }
      const existing = content.querySelector(".hl-voice-bar");
      if (existing && existing.dataset.view === view) return;
      existing?.remove();
      // Preserve in-progress UI on same-view data refresh; never start recording on mount.
      if (this.barEl?.dataset.view === view) {
        if (grid) grid.prepend(this.barEl);
        else heading.after(this.barEl);
        return;
      }
      this.stopAllCapture();
      const bar = document.createElement("section");
      bar.className = "hl-voice-bar" + (grid ? " hl-voice-home" : " hl-voice-subpage");
      bar.dataset.view = view;
      bar.setAttribute("aria-label", "Voice assistant");
      bar.setAttribute("data-guidance", this.preferences.guidance_level || "assisted");
      const tip = (VIEW_TIPS[view] || VIEW_TIPS.home)[0];
      bar.innerHTML = `
        <button type="button" class="hl-voice-ribbon bento-tile" data-va-mic-btn aria-pressed="false" aria-expanded="false" aria-controls="va-voice-panel">
          <span class="hl-voice-orb" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <rect x="9" y="2" width="6" height="12" rx="3"/>
              <path d="M5 10a7 7 0 0 0 14 0"/>
              <line x1="12" y1="17" x2="12" y2="22"/>
              <line x1="9" y1="22" x2="15" y2="22"/>
            </svg>
            <svg class="hl-voice-stop-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2"/></svg>
            <svg class="hl-voice-restart-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 1 2.5 6.2M3 12V5m0 7h7"/></svg>
          </span>
          <span class="hl-voice-ribbon-copy">
            <span class="hl-voice-ribbon-title-row">
              <span data-va-mic-label>Speak to Harborlight</span>
              <span class="hl-voice-live-dot" aria-hidden="true"></span>
            </span>
          </span>
          <span class="hl-voice-mic-action" data-va-mic-action hidden></span>
          <span class="hl-voice-wave" aria-hidden="true">${[12,22,34,46,30,42,20,14,26,16].map((h,i)=>`<i style="--wave-height:${h}px;--wave-delay:${i*0.09}s"></i>`).join("")}</span>
        </button>
        <div id="va-voice-panel" class="hl-voice-panel" data-va-panel hidden>
          <div class="hl-voice-transcript">
            <span class="hl-voice-transcript-label">Your words</span>
            <p class="hl-voice-caption" data-va-caption role="status" aria-live="polite" aria-atomic="true"></p>
          </div>
          <p class="hl-voice-status" data-va-status-msg role="status" aria-live="polite"></p>
          <div data-va-review-host></div>
        </div>`;
      if (grid) grid.prepend(bar); else heading.after(bar);
      this.barEl = bar;
      const mic = bar.querySelector("[data-va-mic-btn]");
      const caption = bar.querySelector("[data-va-caption]");

      const start = () => {
        if (this.confirming || this.state === "processing") return;
        // The clearly labeled Start over action discards only the unsaved draft.
        if (this.activeDraft) this.cancelDraft();
        if (this.state === "listening") {
          this.adapter.stop();
          return;
        }
        if (!this.adapter.isSupported()) {
          this.setState("unavailable", "Microphone speech is not supported in this browser. Use the pantry buttons below.");
          return;
        }
        const epoch = ++this.captureEpoch;
        const valid = () => epoch === this.captureEpoch && this.barEl === bar;
        if (caption) { delete caption.dataset.hasWords; caption.textContent = ""; }
        this.setState("listening");
        this.adapter.start({
          lang: this.preferences.language || "en-US",
          pauseToleranceMs: this.preferences.pause_tolerance_ms || 4000,
          onListening: () => {
            if (valid() && caption && !caption.dataset.hasWords) {
              caption.textContent = "";
            }
          },
          onLevels: levels => {
            if (!valid()) return;
            const bars = bar.querySelectorAll(".hl-voice-wave i");
            bars.forEach((b, idx) => {
              const lv = levels[idx % levels.length] || 0.25;
              b.style.animation = "none";
              b.style.transform = `scaleY(${(0.3 + lv * 1.15).toFixed(2)})`;
              b.style.opacity = String(Math.min(1, 0.55 + lv * 0.5).toFixed(2));
            });
          },
          onInterim: txt => {
            if (valid() && caption) {
              caption.dataset.hasWords = "1";
              caption.textContent = txt;
            }
          },
          onError: (code, friendly) => {
            if (!valid()) return;
            this.captureEpoch++;
            if (caption) { delete caption.dataset.hasWords; caption.textContent = ""; }
            this.setState(code === "unsupported" ? "unavailable" : "stopped", friendly);
          },
          onEnd: capturedText => {
            if (!valid() || this.state !== "listening") return;
            this.captureEpoch++;
            if (caption) delete caption.dataset.hasWords;
            if (capturedText && capturedText.trim()) {
              if (caption) caption.textContent = capturedText.trim();
              this.submitTranscript(capturedText.trim(), view, "voice");
            } else {
              if (caption) caption.textContent = "";
              this.setState("stopped", "I didn't catch that — tap Speak to Harborlight and try again.");
            }
          },
        });
      };
      mic.onclick = start;
      this.setState(this.activeDraft || this.activeSession ? "review" : "ready", this.activeDraft || this.activeSession ? "Review and tap Confirm to save." : "");
      if (this.activeDraft) this.renderDraftReview();
      else if (this.activeSession) this.renderCountingSession();
      } finally {
        this._mounting = false;
      }
    },
  };

  // Lifecycle safety: cancel active capture on navigation, background tab, or logout
  window.addEventListener("hashchange", () => {
    controller.stopAllCapture();
    if (!controller.confirming) controller.requestEpoch++;
    controller.errorCountInView = 0;
    controller.mountIntoCurrentView();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) controller.stopAllCapture();
  });

  // Observe main#content re-renders from app.js and mount synchronously (0ms delay!)
  function initObserver() {
    const main = document.getElementById("content");
    if (!main) return;
    const obs = new MutationObserver(() => {
      if (controller._mounting || main.querySelector(".auth-card, #login-form") || main.querySelector(".hl-voice-bar, [data-va-settings-panel]")) return;
      controller.mountIntoCurrentView();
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

  // Hydrate cached prefs & attach observer IMMEDIATELY (zero wait on DOMContentLoaded or /config!)
  controller.hydrateCachedConfig();
  function bootVoice() {
    initObserver();
    controller.mountIntoCurrentView();
    controller.loadConfig(); // Non-blocking background refresh
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootVoice, { once: true });
  } else {
    bootVoice();
  }
})();

