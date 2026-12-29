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
  // In-Browser Offline Voice Parser Fallback (Zero-Reception / Power-Outage)
  // Parses core pantry tasks directly in the browser when offline and queues
  // them via window.HarborlightOffline.enqueue() for automatic resync.
  // -------------------------------------------------------------------------

  const OFFLINE_ZIP_MAP = {
    "92314": { city: "Big Bear City", county: "San Bernardino" },
    "92315": { city: "Big Bear Lake", county: "San Bernardino" },
    "92333": { city: "Fawnskin", county: "San Bernardino" },
    "92386": { city: "Sugarloaf", county: "San Bernardino" },
    "92352": { city: "Lake Arrowhead", county: "San Bernardino" },
  };

  function parseOfflineVoiceDraft(transcript, viewName) {
    const raw = String(transcript || "").trim();
    const norm = raw.replace(/^(?:out|at|ad|had)\s+(?=(?:a\s+)?(?:new\s+)?(?:volunteer|household|neighbor|family|donor))/i, "add ");
    const normLow = norm.toLowerCase();
    const draftId = newId("vaoff");

    if (/\b(?:add|register|new)\s+(?:a\s+)?(?:new\s+)?volunteer\b|\bvolunteer\s+intake\b/i.test(normLow) || (viewName === "volunteers" && /\bvolunteer\b/i.test(normLow))) {
      const mName = norm.match(/(?:named|called|name\s+is|volunteer)[\s,.:]+([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,2})/i);
      const name = mName ? mName[1].replace(/\b(delivery|driver|warehouse|intake|phone|email)\b.*/i, "").trim() : "";
      const role = /\bdriver|deliver/i.test(normLow) ? "Delivery Driver" : (/\bwarehouse|inventory/i.test(normLow) ? "Warehouse / Inventory Volunteer" : "Food Distribution Volunteer");
      const mPh = norm.match(/(\+?1?[-.\s]?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4})/);
      const fields = { name, role, ...(mPh ? { phone: mPh[1].trim() } : {}) };
      const clarifications = name ? [] : [{ field: "name", question: "What is the volunteer's full name?", options: [] }];
      return {
        draft_id: draftId, revision: 1, workflow_id: "manage_volunteer", workflow_title: "Add Volunteer (Offline Queue)",
        fields, field_status: { name: name ? "provided" : "missing", role: "provided" },
        clarifications, candidates: [], warnings: ["Offline mode — will sync automatically when connected."],
        ready_to_confirm: clarifications.length === 0, _offline_local: true,
      };
    }

    if (/\b(?:prepared|prepped|built|packed|made)\s+\d+/i.test(normLow) && /\bbags?\b/i.test(normLow)) {
      const mQty = normLow.match(/\b(\d{1,4})\b/);
      const qty = mQty ? Number(mQty[1]) : "";
      const fields = { prepared_qty: qty, package_type: "Standard Household Bag" };
      const clarifications = qty ? [] : [{ field: "prepared_qty", question: "How many bags were prepared?", options: [] }];
      return {
        draft_id: draftId, revision: 1, workflow_id: "bag_preparation", workflow_title: "Record Bag Preparation (Offline Queue)",
        fields, field_status: { prepared_qty: qty ? "provided" : "missing" },
        clarifications, candidates: [], warnings: ["Offline mode — will sync automatically when connected."],
        ready_to_confirm: clarifications.length === 0, _offline_local: true,
      };
    }

    const mName = norm.match(/(?:named|called|name\s+is|new\s+household|household\s+intake|intake\s+for)[\s,.:]+([A-Za-z][A-Za-z'-]+(?:\s+[A-Za-z][A-Za-z'-]+){0,3})/i);
    const primary_contact = mName ? mName[1].replace(/\b(zip|county|people|persons|family|phone)\b.*/i, "").trim() : "";
    const mZip = norm.match(/\b(\d{5})\b/);
    const zip_code = mZip ? mZip[1] : "";
    const zInfo = OFFLINE_ZIP_MAP[zip_code] || {};
    const mSize = normLow.match(/\b(\d{1,2})\s+(?:people|persons|members)\b|(?:family|household)\s+of\s+(\d{1,2})\b/);
    const household_size = mSize ? Number(mSize[1] || mSize[2]) : "";
    const fields = {
      primary_contact,
      zip_code,
      county: zInfo.county || "San Bernardino",
      ...(zInfo.city ? { city: zInfo.city } : {}),
      household_size,
    };
    const clarifications = [];
    if (!primary_contact) clarifications.push({ field: "primary_contact", question: "What is the neighbor's full name?", options: [] });
    if (!zip_code) clarifications.push({ field: "zip_code", question: "What is their ZIP code?", options: [] });
    if (!household_size) clarifications.push({ field: "household_size", question: "How many people live in this household?", options: [] });
    return {
      draft_id: draftId, revision: 1, workflow_id: "new_household", workflow_title: "Register New Household (Offline Queue)",
      fields,
      field_status: {
        primary_contact: primary_contact ? "provided" : "missing",
        zip_code: zip_code ? "provided" : "missing",
        county: "provided",
        household_size: household_size ? "provided" : "missing",
      },
      clarifications, candidates: [], warnings: ["Offline mode — will sync automatically when connected."],
      ready_to_confirm: clarifications.length === 0, _offline_local: true,
    };
  }

  function queueOfflineDraftCommit(d) {
    if (!window.HarborlightOffline?.enqueue) {
      throw new Error("Offline queue unavailable — please retry when connected.");
    }
    const f = d.fields || {};
    if (d.workflow_id === "new_household") {
      window.HarborlightOffline.enqueue("/st-josephs/households", "POST", JSON.stringify({
        primary_contact: String(f.primary_contact || "").trim(),
        county: String(f.county || "San Bernardino").trim(),
        zip_code: String(f.zip_code || "").trim(),
        contact_info: String(f.contact_info || "").trim(),
        household_size: Number(f.household_size || 1),
        notes: String(f.notes || "").trim(),
      }), newId("off_hh"));
      window.HarborlightOffline.enqueue("/requests", "POST", JSON.stringify({
        name: String(f.primary_contact || "").trim(),
        household: Number(f.household_size || 1),
        need: "Food",
        urgency: "Standard",
        phone: String(f.contact_info || "").trim(),
        notes: [f.city, f.county, f.zip_code].filter(Boolean).join(", "),
      }), newId("off_req"));
      return true;
    }
    if (d.workflow_id === "manage_volunteer") {
      window.HarborlightOffline.enqueue("/people", "POST", JSON.stringify({
        name: String(f.name || "").trim(),
        role: String(f.role || "Food Distribution Volunteer"),
        phone: String(f.phone || ""),
        email: String(f.email || ""),
        status: "Active",
      }), newId("off_vol"));
      return true;
    }
    if (d.workflow_id === "bag_preparation") {
      window.HarborlightOffline.enqueue("/st-josephs/package-batches", "POST", JSON.stringify({
        package_type: String(f.package_type || "Standard Household Bag"),
        prepared_qty: Number(f.prepared_qty || 1),
      }), newId("off_pkg"));
      return true;
    }
    throw new Error("This workflow requires a connection to confirm.");
  }

  // -------------------------------------------------------------------------
  // Pillar 1: Active Speaker Isolation, Adaptive Noise Floor & ASR Re-Ranking
  // -------------------------------------------------------------------------

  const DOMAIN_LEXICON_RE = /\b(check\s*in|sign\s*in|intake|register|neighbor|household|family|people|person|bags?|boxes?|cans?|pounds?|lbs?|jars?|bottles?|packs?|cases?|counted|count|received|receive|donated|donation|donor|stock|inventory|shelf|minimum|threshold|low\s*stock|expir\w*|lot|write\s*off|remove|add|adjust|prepare\w*|packed|built|shift|volunteer|assign|schedule|clock|delivery|deliver\w*|driver|stop|route|reset|expense|spent|paid|bought|dollars?|bucks?|receipt|budget|needs?\s*list|report|grant|pdf|contact|invite|settings?|undo|void|edit|update|change|proxy|pickup|open|show|go\s*to|take\s*me|how\s+many|who|what|left|remaining|today|tomorrow|morning|afternoon)\b/gi;

  // Predictive action expectations per view so local ASR re-ranking prefers expected verbs
  // (e.g. "add volunteer" over "out volunteer", "check in" over "chicken", "intake" over "in tech").
  const VIEW_EXPECTED_WORDS = {
    households: ["add", "new", "intake", "register", "household", "neighbor", "family", "check in", "bags", "people", "zip", "county", "update", "undo", "proxy"],
    volunteers: ["add", "new", "volunteer", "register", "driver", "warehouse", "intake", "shift", "assign", "clock in", "clock out", "delivery", "phone", "email"],
    inventory: ["add", "counted", "count", "received", "donated", "donation", "donor", "cans", "boxes", "pounds", "bags", "best by", "use by", "minimum", "needs list", "remove", "lot"],
    distribution: ["give", "bags", "prepared", "delivery", "schedule", "assign", "driver", "reset", "family", "household"],
    reports: ["spent", "paid", "expense", "dollars", "receipt", "confirm", "budget", "monthly", "grant", "report"],
    contacts: ["add", "new", "contact", "organization", "partner", "church", "vendor", "donor", "phone", "email"],
    home: ["add", "new", "intake", "check in", "volunteer", "household", "counted", "received", "donated", "spent", "give", "bags", "shift", "delivery"],
  };

  const PURE_CHATTER_RE = /^(?:(?:um+|uh+|uhh+|er+|erm+|hmm+|oh+|ah+|well|hey|hi|hello|good\s+(?:morning|afternoon|evening)|how\s+are\s+you|how's\s+it\s+going|thank\s+you(?:\s+so\s+much)?|thanks(?:\s+a\s+lot)?|you'?re\s+welcome|excuse\s+me|pardon\s+me|sorry|i'?m\s+sorry|hold\s+on(?:\s+a\s+sec(?:ond)?)?|one\s+sec(?:ond)?|just\s+a\s+(?:sec(?:ond)?|moment|minute)|wait\s+a\s+(?:sec(?:ond)?|minute)|bless\s+you|have\s+a\s+(?:good|nice|great)\s+day|see\s+you(?:\s+later)?|bye|goodbye|okay|ok|alright|yeah|yes|no|nope|sure|right|here\s+you\s+go|over\s+here|come\s+on\s+in|step\s+right\s+up|please|ma'?am|sir|hon|honey|dear)[,!.\s]*)+$/i;

  const SPOKEN_NUM_OR_CTRL_RE = /\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|half|quarter|dozen|save|confirm|cancel|restart|redo|undo|delete|remove|edit|change|update|go\s+back|start\s+over|scratch\s+that|yes|no|county|zip|postal|bag|bags|can|cans|box|boxes|pound|pounds|lb|lbs|case|cases)\b/i;

  function isPureBackgroundChatter(text) {
    const clean = String(text || "").trim();
    if (!clean) return true;
    if (clean.length <= 2) return true;
    if (/\d/.test(clean)) return false;
    if (DOMAIN_LEXICON_RE.test(clean)) {
      DOMAIN_LEXICON_RE.lastIndex = 0;
      return false;
    }
    DOMAIN_LEXICON_RE.lastIndex = 0;
    if (PURE_CHATTER_RE.test(clean)) return true;
    // Long rambling room/TV speech (>= 6 words) with zero numbers, zero pantry keywords, and zero control words
    const words = clean.split(/\s+/).filter(Boolean);
    if (words.length >= 6 && !SPOKEN_NUM_OR_CTRL_RE.test(clean)) return true;
    return false;
  }

  function scoreAsrAlternative(transcript, confidence, vocabHints, currentView = "") {
    const text = String(transcript || "").trim();
    if (!text) return -1;
    // Browsers sometimes report 0 confidence on valid interim/desktop results; treat 0 as neutral 0.72.
    const conf = typeof confidence === "number" && confidence > 0 ? confidence : 0.72;
    let score = conf * 10;
    const low = text.toLowerCase();
    const matches = text.match(DOMAIN_LEXICON_RE);
    if (matches) score += Math.min(6, matches.length * 1.4);
    if (/\d/.test(text)) score += 1.2;
    // Boost alternatives containing action verbs/nouns expected on the current workflow view
    const expectedWords = VIEW_EXPECTED_WORDS[currentView] || VIEW_EXPECTED_WORDS.home;
    let viewHits = 0;
    for (const w of expectedWords) {
      if (low.includes(w)) {
        viewHits++;
        if (viewHits >= 3) break;
      }
    }
    score += viewHits * 1.6;
    // Strongly prefer "add <entity>" over commonly misheard "out/at/had <entity>"
    if (/\badd\s+(?:a\s+|an\s+)?(?:new\s+)?(?:volunteer|household|neighbor|family|donor|contact|shift|item|delivery)\b/i.test(text)) {
      score += 3.5;
    } else if (/^(?:out|at|ad|had)\s+(?:a\s+|an\s+)?(?:new\s+)?(?:volunteer|household|neighbor|family|donor|contact|shift|item|delivery)\b/i.test(text)) {
      score -= 2.5;
    }
    if (Array.isArray(vocabHints) && vocabHints.length) {
      let hintHits = 0;
      for (const h of vocabHints) {
        if (h && h.length >= 3 && low.includes(h)) {
          hintHits++;
          if (hintHits >= 3) break;
        }
      }
      score += hintHits * 2.2;
    }
    if (isPureBackgroundChatter(text)) score -= 8;
    return score;
  }

  function pickBestResultAlternatives(resItem, vocabHints, currentView = "") {
    const alts = [];
    const len = Number(resItem?.length || 0);
    for (let j = 0; j < Math.min(len, 5); j++) {
      const a = resItem[j];
      const t = String(a?.transcript || "").trim();
      if (!t) continue;
      const conf = typeof a?.confidence === "number" ? a.confidence : 0;
      alts.push({
        transcript: t,
        confidence: conf,
        score: scoreAsrAlternative(t, conf, vocabHints, currentView),
      });
    }
    alts.sort((a, b) => b.score - a.score);
    return alts;
  }

  // -------------------------------------------------------------------------
  // SpeechAdapter Interface: Browser Web Speech API + Near-Field Noise Gate
  // -------------------------------------------------------------------------

  const IS_IOS = typeof navigator !== "undefined" && (
    /iPad|iPhone|iPod/i.test(navigator.userAgent || "")
    || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
  );
  const IS_MOBILE = IS_IOS || (typeof navigator !== "undefined" && /Android|Mobile|Tablet/i.test(navigator.userAgent || ""));

  class WebSpeechAdapter {
    constructor() {
      this._rec = null;
      this._active = false;
      this._pauseTimer = null;
      this._initTimer = null;
      this._noInstructionTimer = null;
      this._audioCtx = null;
      this._mediaStream = null;
      this._rafId = 0;
      this._meterReady = false;
      this._ambientFloor = 14;
      this._lastNearFieldTs = 0;
      this._peakSnr = 1;
      this._calibratedFrames = 0;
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
      this._meterReady = false;
    }
    _isLikelyDistantNoise(confidence) {
      // Never block when acoustic meter isn't active (e.g., stubbed tests or mic permission without WebAudio).
      if (!this._meterReady || this._calibratedFrames < 12) return false;
      const msSinceNearField = this._lastNearFieldTs ? (Date.now() - this._lastNearFieldTs) : 99999;
      // Reject room/TV speech if NO near-field voice has crossed the mic energy gate at all
      if (!this._userHasSpokenNearField && msSinceNearField > 1400) return true;
      // Reject trailing distant TV/room chatter after >1.8s of near-field silence
      if (this._userHasSpokenNearField && msSinceNearField > 1800) return true;
      const lowConf = typeof confidence === "number" && confidence > 0 && confidence < 0.55;
      const veryLowConf = typeof confidence === "number" && confidence > 0 && confidence < 0.36;
      if (veryLowConf && msSinceNearField > 1200) return true;
      return lowConf && msSinceNearField > 1400 && this._peakSnr < 1.65;
    }
    _startMeter(onLevels, onNearFieldSilence) {
      if (!navigator.mediaDevices?.getUserMedia) return;
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      this._meterReady = false;
      this._ambientFloor = 14;
      this._lastNearFieldTs = 0;
      this._peakSnr = 1;
      this._userPeakVocal = 0;
      this._userHasSpokenNearField = false;
      this._calibratedFrames = 0;
      const audioConstraints = {
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: false,
          channelCount: 1,
        },
      };
      navigator.mediaDevices.getUserMedia(audioConstraints).catch(() => navigator.mediaDevices.getUserMedia({ audio: true })).then(stream => {
        if (!this._active) {
          stream.getTracks().forEach(t => t.stop());
          return;
        }
        this._mediaStream = stream;
        const ctx = new AC();
        this._audioCtx = ctx;
        const src = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 256;
        analyser.smoothingTimeConstant = 0.62;
        src.connect(analyser);
        const bins = new Uint8Array(analyser.frequencyBinCount);
        const binHz = (ctx.sampleRate || 48000) / analyser.fftSize;
        // Human voice fundamental + intelligibility formants: 300 Hz – 3400 Hz
        const voiceMinBin = Math.max(1, Math.floor(300 / binHz));
        const voiceMaxBin = Math.min(bins.length - 1, Math.ceil(3400 / binHz));
        this._meterReady = true;

        const tick = () => {
          if (!this._active) return;
          analyser.getByteFrequencyData(bins);
          let vocalSum = 0;
          let vocalCount = 0;
          for (let b = voiceMinBin; b <= voiceMaxBin; b++) {
            vocalSum += bins[b] || 0;
            vocalCount++;
          }
          const vocalAvg = vocalCount ? vocalSum / vocalCount : 0;
          // Calibrate ambient noise floor over the first ~18 frames (~300ms), then adapt gently when quiet
          if (this._calibratedFrames < 18) {
            this._ambientFloor = this._calibratedFrames === 0
              ? Math.max(8, vocalAvg)
              : (this._ambientFloor * 0.8 + Math.max(8, vocalAvg) * 0.2);
            this._calibratedFrames++;
          } else if (vocalAvg < this._ambientFloor * 1.35) {
            this._ambientFloor = this._ambientFloor * 0.96 + Math.max(8, vocalAvg) * 0.04;
          }
          const snr = vocalAvg / Math.max(10, this._ambientFloor);
          if (this._userPeakVocal > 0) this._userPeakVocal *= 0.996;
          const nearFieldThreshold = this._userPeakVocal >= 34
            ? Math.max(this._ambientFloor * 1.45, this._userPeakVocal * 0.30)
            : (this._ambientFloor * 1.55);
          if (snr >= 1.45 && vocalAvg >= nearFieldThreshold) {
            this._lastNearFieldTs = Date.now();
            this._userHasSpokenNearField = true;
            if (snr > this._peakSnr) this._peakSnr = snr;
            if (vocalAvg > this._userPeakVocal) {
              this._userPeakVocal = this._userPeakVocal ? (this._userPeakVocal * 0.7 + vocalAvg * 0.3) : vocalAvg;
            }
          } else if (this._userHasSpokenNearField && this._lastNearFieldTs && (Date.now() - this._lastNearFieldTs) > 1500) {
            // Crisp 1.5s near-field quiet cutoff after the user finishes speaking
            if (onNearFieldSilence) onNearFieldSilence();
          }
          if (onLevels) {
            const levels = [];
            const step = Math.max(1, Math.floor((voiceMaxBin - voiceMinBin) / 10));
            for (let i = 0; i < 10; i++) {
              const v = bins[voiceMinBin + i * step] || 0;
              const gated = Math.max(0, v - this._ambientFloor * 0.65);
              levels.push(Math.max(0.18, Math.min(1.0, (gated / 165) + 0.14)));
            }
            onLevels(levels);
          }
          this._rafId = requestAnimationFrame(tick);
        };
        this._rafId = requestAnimationFrame(tick);
      }).catch(() => {});
    }
    start({ lang = "en-US", pauseToleranceMs = 2500, initialSpeechTimeoutMs = 5000, noInstructionTimeoutMs = 2500, vocabHints = [], currentView = "", allowShortAnswer = false, expectedFields = [], readyToConfirm = false, awaitingConfirm = false, onListening, onLevels, onInterim, onFinal, onNoiseIgnored, onError, onEnd }) {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        onError && onError("unsupported", "Microphone speech is not supported in this browser. You can use the pantry buttons below.");
        return false;
      }
      const hadPreviousRec = Boolean(this._rec);
      this.cancel();
      const rec = new SR();
      rec.lang = lang || "en-US";
      rec.interimResults = true;
      // Mobile browsers (iOS Safari/Chrome & Android Chrome) break or duplicate transcripts with continuous=true
      rec.continuous = !IS_MOBILE;
      rec.maxAlternatives = IS_MOBILE ? 1 : 5;
      this._rec = rec;
      this._active = true;
      const isCurrent = () => this._rec === rec;
      const startedAt = Date.now();
      let lastResultTs = 0;
      let silenceStopFired = false;
      let finalAccum = "";
      let lastHeard = "";
      let altBuckets = [];
      let heardAnySpeech = false;
      let ignoredNoiseSegments = 0;
      let endedWithError = false;
      let speaking = false;
      let timedOutNoInstruction = false;
      const INITIAL_SPEECH_TIMEOUT_MS = Math.max(5000, Number(initialSpeechTimeoutMs || 5000));
      const NO_INSTRUCTION_TIMEOUT_MS = Math.max(2500, Number(noInstructionTimeoutMs || 2500));

      const clearTimers = () => {
        clearTimeout(this._pauseTimer);
        clearTimeout(this._initTimer);
        clearTimeout(this._noInstructionTimer);
        clearTimeout(this._earlyStopTimer);
      };

      // Intelligent workflow slot-completion evaluator for "Speak to update" & follow-ups.
      // Returns a crisp stop delay in ms once the spoken text satisfies a command or
      // all remaining required field(s) (e.g., First+Last or First+Middle+Last name),
      // or null if more speech is still expected.
      const evaluateSmartEarlyStop = (rawText, isFinalSegment) => {
        const t = String(rawText || "").trim();
        if (!t) return null;
        const low = t.toLowerCase().replace(/[.,!?]+$/g, "").trim();
        const trailingOpen = /(?:\b(?:and|or|with|of|by|for|to|at|on|um+|uh+|uhh+|erm+|hmm+|like|the|a|an|from|in|is|are|named?|called|plus|also|then)|[,;:])\s*$/i.test(t);
        if (trailingOpen) return null;

        // 1. Direct control commands (Save / Confirm / Cancel / Stop / Restart / Go back)
        if (/^(?:cancel|never\s*mind|stop|discard|cancelar)$/.test(low) ||
            /^(?:restart|start\s+over|go\s+back|redo|do\s+over|scratch\s+that|try\s+again|clear\s+that|reset|begin\s+again|i\s+messed\s+up|messed\s+up|never\s*mind\s+(?:start\s+over|restart|go\s+back|try\s+again)|reiniciar|empezar\s+de\s+nuevo)$/.test(low) ||
            (awaitingConfirm && /^(?:no|nope|don'?t\s+save)$/.test(low)) ||
            (readyToConfirm && /^(?:save|save\s+it|confirm|confirm\s+it|yes|yes\s+save(?:\s+it)?|yes\s+confirm|looks\s+good|submit|go\s+ahead|correct|that'?s\s+right|yep|yeah|s[ií]|guardar|confirmar)$/.test(low))) {
          return isFinalSegment ? 220 : 420;
        }

        if (!allowShortAnswer) {
          // Primary command early-stop: finish right away once all key information
          // needed to fill in the task's inputs has clearly been heard.
          const openDateOrClause = /(?:\b(?:best\s*by|use\s*by|sell\s*by|expir(?:es|ing|ation)?(?:\s+date)?|from|donated\s+by|zip(?:\s+code)?|family\s+of|household\s+of|named?|called|phone|at|for))\s*$/i.test(low);
          if (openDateOrClause) return null;
          const NUM_RE = /\b(?:\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|dozen|couple)\b/i;
          const UNIT_RE = /\b(?:cans?|boxes?|pounds?|lbs?|bags?|cases?|bottles?|jars?|packs?|cartons?|gallons?|ounces?|oz|items?|pieces?|trays?|loaves?)\b/i;
          const COMPLETE_DATE_RE = /\b(?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+(?:\d{1,2}(?:st|nd|rd|th)?,?\s+)?20\d{2}|\d{1,2}\/(?:\d{1,2}\/)?20\d{2}|20\d{2}-\d{1,2}-\d{1,2})\b/i;

          // 1a. Navigation, quick shift/delivery actions, or read-only questions
          if (/^(?:go\s+to|open|show(?:\s+me)?|take\s+me\s+to)\s+[a-z\s]{3,28}$/i.test(low) ||
              /^(?:clock\s+me\s+(?:in|out)|i'?m\s+here\s+for\s+my\s+shift|mark\s+my\s+delivery\s+delivered)$/i.test(low) ||
              /^(?:how\s+many|what'?s|who\s+is|are\s+we\s+low).{5,}$/i.test(low)) {
            return isFinalSegment ? 300 : 550;
          }
          // 1b. New household intake with name + 5-digit ZIP + household size
          if (/\b\d{5}\b/.test(low) && (/\b(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:people|persons?|members?)\b/i.test(low) || /\b(?:family|household)\s+of\s+(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\b/i.test(low))) {
            return isFinalSegment ? 350 : 650;
          }
          // 1c. Inventory receive/count/donation with qty + unit + item AND (complete date OR explicit closing destination)
          if (NUM_RE.test(low) && UNIT_RE.test(low) && (COMPLETE_DATE_RE.test(low) || /\b(?:to|into|in)\s+(?:the\s+)?(?:inventory|stock|pantry)\s*$/i.test(low))) {
            return isFinalSegment ? 350 : 650;
          }
          // 1d. Bag preparation (e.g., "prepared 20 bags")
          if (/\b(?:prepared|prepped|built|packed|made)\b/i.test(low) && NUM_RE.test(low) && /\bbags?\b/i.test(low)) {
            return isFinalSegment ? 350 : 650;
          }
          // 1e. Give bags / returning check-in with bag or people count + name
          if (/\b(?:give|gave|hand\s*out|check\s*in)\b/i.test(low) && NUM_RE.test(low) && /\b(?:bags?|people|persons?|members?)\b/i.test(low) && low.split(/\s+/).length >= 5) {
            return isFinalSegment ? 380 : 700;
          }
          // 1f. Expense with dollar amount + vendor ("spent 45 dollars at Costco")
          if (/\b(?:spent|paid|bought|expense)\b/i.test(low) && (/\$\s*\d+|\b\d+(?:\.\d{1,2})?\s*(?:dollars?|bucks?)\b/i.test(low)) && /\b(?:at|from|to)\s+[a-z]{2,}/i.test(low)) {
            return isFinalSegment ? 380 : 700;
          }
          // 1g. Add volunteer with full First + Last name
          if (/\b(?:new\s+volunteer|add\s+(?:a\s+)?(?:new\s+)?volunteer|register\s+(?:a\s+)?volunteer)\b/i.test(low) && /\b(?:volunteer|named?|called|name\s+is)\s+[a-z]{2,}\s+[a-z]{2,}/i.test(low)) {
            return isFinalSegment ? 380 : 700;
          }
          return null;
        }

        const NUMBER_WORD_RE = /\b(?:\d+(?:\.\d+)?|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|dozen|couple)\b/i;
        const NAME_FIELDS = new Set(["primary_contact", "name", "household_id", "household_name", "volunteer_name", "contact_name", "recipient_name", "proxy_name"]);
        const NUM_FIELDS = new Set(["household_size", "individuals_served", "bag_quantity", "prepared_qty", "quantity", "target_quantity", "amount"]);
        const ZIP_FIELDS = new Set(["zip_code", "zip"]);
        const PHONE_FIELDS = new Set(["phone", "contact_info"]);
        const UNIT_FIELDS = new Set(["unit"]);
        const NAME_STOPWORDS = new Set(["the", "a", "an", "my", "their", "his", "her", "name", "is", "it", "its", "it's", "for", "neighbor", "household", "family", "volunteer", "person", "called", "named", "change", "update", "set", "to", "make", "put", "add", "check", "in"]);

        const checkField = (field) => {
          if (NAME_FIELDS.has(field)) {
            const stripped = t
              .replace(/^(?:(?:change|update|set|make|put)\s+)?(?:(?:the|their|his|her|neighbor'?s|household'?s|volunteer'?s)\s+)?(?:full\s+)?name\s+(?:is|to)\s+/i, "")
              .replace(/^(?:it'?s|this\s+is|for|called|named)\s+/i, "")
              .replace(/[.,!?]+$/g, "")
              .trim();
            const tokens = stripped.split(/\s+/).filter((w) => /^[A-Za-z][A-Za-z'.-]*$/.test(w) && !NAME_STOPWORDS.has(w.toLowerCase()));
            const isMiddleInitial = tokens.length === 2 && /^[A-Za-z]\.?$/.test(tokens[1]);
            const explicitMiddleCue = /\bmiddle\s+(?:name|initial)\b/i.test(t);
            // 3+ name tokens (First + Middle/Initial + Last) -> immediate crisp stop
            if (tokens.length >= 3) return isFinalSegment ? 220 : 400;
            // Only keep waiting past 2 tokens if 2nd token is a single-letter initial (e.g. "Jason J.") or explicit middle-name cue
            if (tokens.length === 2 && (isMiddleInitial || explicitMiddleCue)) return null;
            // First + Last is complete -> stop crisply without waiting for a middle name
            if (tokens.length === 2) return isFinalSegment ? 240 : 420;
            return null;
          }
          if (ZIP_FIELDS.has(field)) {
            const digits = t.replace(/\D/g, "");
            if (/\b\d{5}\b/.test(t) || digits.length >= 5) return isFinalSegment ? 260 : 460;
            return null;
          }
          if (PHONE_FIELDS.has(field)) {
            const digits = t.replace(/\D/g, "");
            if (digits.length >= 10) return isFinalSegment ? 300 : 500;
            return null;
          }
          if (NUM_FIELDS.has(field)) {
            if (NUMBER_WORD_RE.test(t)) return isFinalSegment ? 420 : 650;
            return null;
          }
          if (UNIT_FIELDS.has(field)) {
            if (/\b(?:cans?|boxes?|pounds?|lbs?|bags?|cases?|bottles?|jars?|packs?|cartons?|gallons?|ounces?|oz|each|items?|pieces?|trays?|loaves?)\b/i.test(t)) {
              return isFinalSegment ? 320 : 520;
            }
            return null;
          }
          if (field === "shift_action") {
            if (/\b(?:check\s*in|check\s*out|clock\s*in|clock\s*out|arrived|here|leaving|done|start|end)\b/i.test(t)) {
              return isFinalSegment ? 320 : 520;
            }
            return null;
          }
          if (field === "status") {
            if (/\b(?:out\s+for\s+delivery|delivered|unable\s+to\s+deliver|couldn'?t\s+deliver|completed|pending)\b/i.test(t)) {
              return isFinalSegment ? 320 : 520;
            }
            return null;
          }
          if (field === "date_value") {
            if (/\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|none|no\s+date)\b/i.test(t)) {
              return isFinalSegment ? 460 : 700;
            }
            return null;
          }
          // Generic text field (county, item_name, vendor, donor_or_vendor, category, package_type, role)
          const words = low.split(/\s+/).filter(Boolean);
          if (words.length >= 1 && isFinalSegment) return 580;
          return null;
        };

        const needed = Array.isArray(expectedFields) ? expectedFields.filter(Boolean) : [];
        if (needed.length > 0) {
          let maxWait = 0;
          for (const f of needed) {
            const w = checkField(f);
            if (w == null) return null;
            if (w > maxWait) maxWait = w;
          }
          return maxWait;
        }

        // Ready-to-confirm follow-up edit (no missing fields): crisp stop once a self-contained update is final
        const words = low.split(/\s+/).filter(Boolean);
        if (isFinalSegment && words.length >= 2) {
          return 580;
        }
        return null;
      };

      const scheduleSmartEarlyStop = (rawText, isFinalSegment) => {
        clearTimeout(this._earlyStopTimer);
        const delayMs = evaluateSmartEarlyStop(rawText, isFinalSegment);
        if (delayMs == null) return;
        this._earlyStopTimer = setTimeout(() => {
          if (isCurrent() && this._active && heardAnySpeech && !silenceStopFired) {
            silenceStopFired = true;
            this.stop();
          }
        }, delayMs);
      };

      // Patient initial wait (5.0s+) before speaking starts; 2.5s cutoff once speech is underway
      // after the LAST command or key word is heard (even if background sound/voice continues).
      const hasCommandOrKeySignal = (deltaText) => {
        const clean = String(deltaText || "").trim();
        if (!clean) return false;
        if (/\d/.test(clean) || SPOKEN_NUM_OR_CTRL_RE.test(clean)) return true;
        DOMAIN_LEXICON_RE.lastIndex = 0;
        if (DOMAIN_LEXICON_RE.test(clean)) {
          DOMAIN_LEXICON_RE.lastIndex = 0;
          return true;
        }
        DOMAIN_LEXICON_RE.lastIndex = 0;
        if (allowShortAnswer && !isPureBackgroundChatter(clean)) return true;
        return false;
      };

      const armNoInstructionTimer = () => {
        clearTimeout(this._noInstructionTimer);
        const timeoutMs = heardAnySpeech ? NO_INSTRUCTION_TIMEOUT_MS : INITIAL_SPEECH_TIMEOUT_MS;
        this._noInstructionTimer = setTimeout(() => {
          if (this._active && !silenceStopFired) {
            if (!heardAnySpeech) timedOutNoInstruction = true;
            silenceStopFired = true;
            this.stop();
          }
        }, timeoutMs);
      };

      this._initTimer = setTimeout(() => {
        if (this._active && !heardAnySpeech) {
          timedOutNoInstruction = true;
          this.stop();
        }
      }, INITIAL_SPEECH_TIMEOUT_MS);
      armNoInstructionTimer();

      // End-of-Utterance (EOU) silence timer:
      // Waits a full 2.5 seconds of silence (no further command keywords) when
      // smart early-stop hasn't already confirmed all key task fields are present.
      const scheduleSilenceStop = () => {
        clearTimeout(this._pauseTimer);
        const waitMs = NO_INSTRUCTION_TIMEOUT_MS;
        this._pauseTimer = setTimeout(() => {
          if (this._active && heardAnySpeech && !speaking) this.stop();
        }, waitMs);
      };

      rec.onaudiostart = () => {
        if (isCurrent() && this._active) {
          if (onListening) onListening();
          // CRITICAL iOS FIX: On iOS/iPadOS (Safari & Chrome for iOS), calling getUserMedia()
          // concurrently with webkitSpeechRecognition steals the hardware mic and kills recognition.
          if (!IS_IOS) {
            this._startMeter(onLevels, () => {
              const msSinceResult = lastResultTs ? (Date.now() - lastResultTs) : 99999;
              // Wait the full 2.5s of silence (no command keywords) before stopping via meter fallback.
              if (isCurrent() && this._active && heardAnySpeech && !silenceStopFired && (Date.now() - startedAt) > 1500 && msSinceResult >= NO_INSTRUCTION_TIMEOUT_MS) {
                silenceStopFired = true;
                this.stop();
              }
            });
          }
        }
      };

      rec.onspeechstart = () => {
        if (!isCurrent()) return;
        speaking = true;
        clearTimeout(this._pauseTimer);
        if (this._active && onListening) onListening();
      };
      rec.onspeechend = () => {
        if (!isCurrent()) return;
        speaking = false;
        if (heardAnySpeech) {
          scheduleSilenceStop();
        } else {
          armNoInstructionTimer();
        }
      };

      rec.onresult = (ev) => {
        if (!isCurrent()) return;
        let interim = "";
        // On mobile (iOS WebKit & Android Chrome), ev.results often re-emits cumulative transcripts from index 0;
        // rebuild finalAccum cleanly from ev.results to prevent duplicated words.
        if (IS_MOBILE) {
          let mobileFinal = "";
          for (let i = 0; i < ev.results.length; i++) {
            const alts = pickBestResultAlternatives(ev.results[i], vocabHints, currentView);
            if (!alts.length) continue;
            const best = alts[0];
            const text = best.transcript;
            if (!text) continue;
            if (ev.results[i].isFinal) {
              const isRamblingChatter = isPureBackgroundChatter(text) && (!allowShortAnswer || text.split(/\s+/).length >= 5);
              if (isRamblingChatter && !mobileFinal) {
                ignoredNoiseSegments++;
                if (onNoiseIgnored) onNoiseIgnored(text);
                continue;
              }
              heardAnySpeech = true;
              mobileFinal = mobileFinal && text.toLowerCase().startsWith(mobileFinal.toLowerCase())
                ? text
                : (mobileFinal ? mobileFinal + " " + text : text);
              altBuckets = [alts.slice(0, 3).map(a => a.transcript)];
            } else {
              const isRamblingInterim = isPureBackgroundChatter(text) && (!allowShortAnswer || text.split(/\s+/).length >= 5);
              if (!isRamblingInterim || mobileFinal) {
                heardAnySpeech = true;
                interim = interim && text.toLowerCase().startsWith(interim.toLowerCase())
                  ? text
                  : (interim ? interim + " " + text : text);
              }
            }
          }
          finalAccum = mobileFinal;
        } else {
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const alts = pickBestResultAlternatives(ev.results[i], vocabHints, currentView);
          if (!alts.length) continue;
          const best = alts[0];
          const text = best.transcript;
          if (!text) continue;
          if (ev.results[i].isFinal) {
            const isRamblingChatter = isPureBackgroundChatter(text) && (!allowShortAnswer || text.split(/\s+/).length >= 5);
            if (this._isLikelyDistantNoise(best.confidence) || (isRamblingChatter && !finalAccum)) {
              ignoredNoiseSegments++;
              if (onNoiseIgnored) onNoiseIgnored(text);
              continue;
            }
            heardAnySpeech = true;
            finalAccum = (finalAccum ? finalAccum + " " : "") + text;
            altBuckets.push(alts.slice(0, 3).map(a => a.transcript));
          } else {
            if (this._isLikelyDistantNoise(best.confidence)) {
              ignoredNoiseSegments++;
              continue;
            }
            const isRamblingInterim = isPureBackgroundChatter(text) && (!allowShortAnswer || text.split(/\s+/).length >= 5);
            if (!isRamblingInterim || finalAccum) {
              heardAnySpeech = true;
              interim = (interim ? interim + " " : "") + text;
            }
          }
        }
        }
        const combined = (finalAccum + (finalAccum && interim ? " " : "") + interim).trim();
        if (combined && combined !== lastHeard) {
          const isFirstWords = !lastHeard;
          const delta = combined.startsWith(lastHeard) ? combined.slice(lastHeard.length).trim() : combined;
          clearTimeout(this._initTimer);
          // Only reset the 2.5s cutoff timer when new command/key words arrive (or on the first spoken words),
          // so continuous non-command background speech still stops cleanly after 2.5 seconds.
          if (isFirstWords || hasCommandOrKeySignal(delta)) {
            lastResultTs = Date.now();
            armNoInstructionTimer();
          }
          lastHeard = combined;
          if (onInterim) onInterim(combined);
        }
        if (finalAccum && onFinal) onFinal(finalAccum);
        // Final recognition is not the same as finishing the entire task.
        // A deliberate "that's all" / "I'm done" is an optional early finish.
        if (!interim && /[.!?,]?\s+(?:that's all|i'm done|all done|go ahead)[.!?]?$/i.test(finalAccum)) {
          finalAccum = finalAccum.replace(/[.!?,]?\s+(?:that's all|i'm done|all done|go ahead)[.!?]?$/i, "").trim();
          lastHeard = finalAccum;
          this.stop();
          return;
        }
        if (combined) {
          scheduleSmartEarlyStop(combined, !interim && Boolean(finalAccum));
        }
        if (!speaking && heardAnySpeech) scheduleSilenceStop();
      };

      rec.onerror = (ev) => {
        if (!isCurrent()) return;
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
        if (!isCurrent()) return;
        clearTimers();
        this._stopMeter();
        this._active = false;
        this._rec = null;
        if (endedWithError) return;
        // Preserve interim speech if browser ended before marking final — NEVER discard what user said!
        const captured = (lastHeard || finalAccum).trim();
        // Build up to 3 merged alternative transcripts for server-side entity re-ranking
        const mergedAlts = [];
        for (let k = 0; k < 3; k++) {
          const joined = altBuckets.map(b => b[k] || b[0] || "").filter(Boolean).join(" ").trim();
          if (joined && joined !== captured && !mergedAlts.includes(joined)) mergedAlts.push(joined);
        }
        onEnd && onEnd(captured, { alternatives: mergedAlts, ignoredNoiseSegments, timedOutNoInstruction });
      };

      const tryStart = (retryLeft) => {
        try {
          rec.start();
          return true;
        } catch (_) {
          if (retryLeft > 0 && isCurrent() && this._active) {
            setTimeout(() => {
              if (isCurrent() && this._active) tryStart(retryLeft - 1);
            }, 180);
            return true;
          }
          clearTimers();
          this._active = false;
          if (isCurrent()) this._rec = null;
          onError && onError("start_failed", "Could not start the microphone. Tap again to retry.");
          return false;
        }
      };
      // If a previous SpeechRecognition instance was just aborted, give Chrome 180ms to release the audio singleton cleanly
      if (hadPreviousRec) {
        setTimeout(() => {
          if (isCurrent() && this._active) tryStart(3);
        }, 180);
        return true;
      }
      return tryStart(3);
    }
    stop() {
      clearTimeout(this._pauseTimer);
      clearTimeout(this._initTimer);
      clearTimeout(this._noInstructionTimer);
      clearTimeout(this._earlyStopTimer);
      this._stopMeter();
      this._active = false;
      if (this._rec) {
        try { this._rec.stop(); } catch (_) {}
      }
    }
    cancel() {
      clearTimeout(this._pauseTimer);
      clearTimeout(this._initTimer);
      clearTimeout(this._noInstructionTimer);
      clearTimeout(this._earlyStopTimer);
      this._stopMeter();
      this._active = false;
      if (this._rec) {
        const old = this._rec;
        this._rec = null;
        old.onaudiostart = old.onspeechstart = old.onspeechend = old.onresult = old.onerror = old.onend = null;
        try { old.abort(); } catch (_) {}
      }
    }
  }

  // -------------------------------------------------------------------------
  // Local Offline SpeechAdapter: MediaRecorder + Local Faster-Whisper (/transcribe)
  // 100% offline capable (zero Google/cloud speech servers) with 2.5s silence cutoff.
  // -------------------------------------------------------------------------

  class LocalAudioSpeechAdapter {
    constructor() {
      this._active = false;
      this._recorder = null;
      this._stream = null;
      this._audioCtx = null;
      this._rafId = 0;
      this._chunks = [];
      this._aborted = false;
      this._heardSpeech = false;
      this._timedOutNoInstruction = false;
      this._silenceTimer = null;
      this._initTimer = null;
    }
    isSupported() {
      return typeof window !== "undefined" && Boolean(navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
    }
    _cleanupAudio() {
      clearTimeout(this._silenceTimer);
      clearTimeout(this._initTimer);
      if (this._rafId) { cancelAnimationFrame(this._rafId); this._rafId = 0; }
      if (this._stream) {
        try { this._stream.getTracks().forEach(t => t.stop()); } catch (_) {}
        this._stream = null;
      }
      if (this._audioCtx) {
        try { this._audioCtx.close(); } catch (_) {}
        this._audioCtx = null;
      }
    }
    start({ lang = "en-US", onListening, onLevels, onInterim, onError, onEnd }) {
      if (!this.isSupported()) {
        onError && onError("unsupported", "Local microphone recording is not supported in this browser.");
        return false;
      }
      this.cancel();
      this._active = true;
      this._aborted = false;
      this._chunks = [];
      this._heardSpeech = false;
      this._timedOutNoInstruction = false;
      const NO_INSTRUCTION_TIMEOUT_MS = 2500;

      navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: false, channelCount: 1 },
      }).catch(() => navigator.mediaDevices.getUserMedia({ audio: true })).then(stream => {
        if (!this._active || this._aborted) {
          stream.getTracks().forEach(t => t.stop());
          return;
        }
        this._stream = stream;
        const mime = MediaRecorder.isTypeSupported("audio/webm;codecs=opus")
          ? "audio/webm;codecs=opus"
          : (MediaRecorder.isTypeSupported("audio/webm") ? "audio/webm" : "");
        const rec = mime ? new MediaRecorder(stream, { mimeType: mime }) : new MediaRecorder(stream);
        this._recorder = rec;
        rec.ondataavailable = (ev) => {
          if (ev.data && ev.data.size > 0) this._chunks.push(ev.data);
        };
        rec.onstop = async () => {
          const chunks = this._chunks.slice();
          const wasAborted = this._aborted;
          const heard = this._heardSpeech;
          const timedOut = this._timedOutNoInstruction;
          this._cleanupAudio();
          this._active = false;
          this._recorder = null;
          if (wasAborted) return;
          if (!heard || !chunks.length) {
            onEnd && onEnd("", { alternatives: [], ignoredNoiseSegments: 0, timedOutNoInstruction: timedOut });
            return;
          }
          if (onInterim) onInterim("Transcribing locally…");
          try {
            const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
            const headers = { "Content-Type": blob.type || "audio/webm", "X-Voice-Lang": lang || "en-US" };
            if (typeof window.__hlGetCsrfToken === "function") {
              const tok = window.__hlGetCsrfToken();
              if (tok) headers["X-CSRF-Token"] = tok;
            }
            const res = await fetch("/api/voice/transcribe", {
              method: "POST",
              credentials: "same-origin",
              headers,
              body: blob,
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(data.detail || "Local transcription failed.");
            onEnd && onEnd(String(data.transcript || "").trim(), { alternatives: [], ignoredNoiseSegments: 0, timedOutNoInstruction: false });
          } catch (err) {
            onError && onError("local_stt_error", err.message || "Local offline speech recognition failed.");
          }
        };

        // WebAudio VAD + live waveform meter + 2.5s silence cutoff
        const AC = window.AudioContext || window.webkitAudioContext;
        if (AC) {
          const ctx = new AC();
          this._audioCtx = ctx;
          const src = ctx.createMediaStreamSource(stream);
          const analyser = ctx.createAnalyser();
          analyser.fftSize = 256;
          analyser.smoothingTimeConstant = 0.6;
          src.connect(analyser);
          const bins = new Uint8Array(analyser.frequencyBinCount);
          const binHz = (ctx.sampleRate || 48000) / analyser.fftSize;
          const minBin = Math.max(1, Math.floor(300 / binHz));
          const maxBin = Math.min(bins.length - 1, Math.ceil(3400 / binHz));
          let floor = 14;
          let calFrames = 0;

          const armSilence = () => {
            clearTimeout(this._silenceTimer);
            this._silenceTimer = setTimeout(() => {
              if (this._active) {
                if (!this._heardSpeech) this._timedOutNoInstruction = true;
                this.stop();
              }
            }, NO_INSTRUCTION_TIMEOUT_MS);
          };
          armSilence();

          const tick = () => {
            if (!this._active) return;
            analyser.getByteFrequencyData(bins);
            let sum = 0, cnt = 0;
            for (let b = minBin; b <= maxBin; b++) { sum += bins[b] || 0; cnt++; }
            const avg = cnt ? sum / cnt : 0;
            if (calFrames < 14) {
              floor = calFrames === 0 ? Math.max(8, avg) : (floor * 0.8 + Math.max(8, avg) * 0.2);
              calFrames++;
            } else if (avg < floor * 1.3) {
              floor = floor * 0.96 + Math.max(8, avg) * 0.04;
            }
            const snr = avg / Math.max(10, floor);
            if (snr >= 1.55 || avg >= 24) {
              this._heardSpeech = true;
              armSilence();
            }
            if (onLevels) {
              const levels = [];
              const step = Math.max(1, Math.floor((maxBin - minBin) / 10));
              for (let i = 0; i < 10; i++) {
                const v = bins[minBin + i * step] || 0;
                const gated = Math.max(0, v - floor * 0.65);
                levels.push(Math.max(0.18, Math.min(1.0, (gated / 165) + 0.14)));
              }
              onLevels(levels);
            }
            this._rafId = requestAnimationFrame(tick);
          };
          this._rafId = requestAnimationFrame(tick);
        } else {
          this._initTimer = setTimeout(() => {
            if (this._active) {
              this._timedOutNoInstruction = !this._heardSpeech;
              this.stop();
            }
          }, NO_INSTRUCTION_TIMEOUT_MS);
        }

        rec.start(250);
        if (onListening) onListening();
      }).catch(() => {
        this._active = false;
        onError && onError("not-allowed", "Microphone access is blocked. Allow microphone permission in your browser bar and tap again.");
      });
      return true;
    }
    stop() {
      clearTimeout(this._silenceTimer);
      clearTimeout(this._initTimer);
      this._active = false;
      if (this._recorder && this._recorder.state !== "inactive") {
        try { this._recorder.stop(); } catch (_) {}
      } else {
        this._cleanupAudio();
      }
    }
    cancel() {
      this._aborted = true;
      clearTimeout(this._silenceTimer);
      clearTimeout(this._initTimer);
      this._active = false;
      if (this._recorder && this._recorder.state !== "inactive") {
        try { this._recorder.stop(); } catch (_) {}
      }
      this._cleanupAudio();
      this._recorder = null;
      this._chunks = [];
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
    webAdapter: new WebSpeechAdapter(),
    localAdapter: new LocalAudioSpeechAdapter(),
    get adapter() {
      // Prefer 100% local offline Faster-Whisper STT whenever available on the local server
      if (this.config?.local_engine?.stt_available && this.localAdapter.isSupported()) {
        return this.localAdapter;
      }
      return this.webAdapter;
    },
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

    speakIfAllowed(text, isPrivate = false, onDone = null) {
      const done = () => { if (typeof onDone === "function") onDone(); };
      if (!this.preferences.spoken_readback_enabled || (isPrivate && !this.preferences.private_readback_allowed) || typeof window === "undefined" || !("speechSynthesis" in window)) {
        if (onDone) setTimeout(done, 420);
        return;
      }
      try {
        window.speechSynthesis.cancel();
        const u = new SpeechSynthesisUtterance(String(text || "").trim());
        u.lang = this.preferences.language || "en-US";
        u.rate = 0.94;
        let finished = false;
        const finishOnce = () => {
          if (finished) return;
          finished = true;
          clearTimeout(fallbackTimer);
          done();
        };
        const fallbackTimer = setTimeout(finishOnce, 5500);
        u.onend = finishOnce;
        u.onerror = finishOnce;
        window.speechSynthesis.speak(u);
      } catch (_) {
        if (onDone) setTimeout(done, 420);
      }
    },

    _scheduleHandsFreeFollowUp({ awaitingConfirm = false, promptText = "" } = {}) {
      clearTimeout(this._handsFreeTimer);
      const d = this.activeDraft;
      if (!this._handsFreeActive || !d || d.workflow_id === "operational_help" || !this.adapter.isSupported()) return;
      const reqEpoch = this.requestEpoch;
      const draftId = d.draft_id;
      const launch = () => {
        if (!this._handsFreeActive || reqEpoch !== this.requestEpoch || !this.activeDraft || this.activeDraft.draft_id !== draftId) return;
        if (this.confirming || this.state === "processing" || this.state === "listening") return;
        this.startFollowUpVoice({ autoTriggered: true, awaitingConfirm, promptText });
      };
      this.speakIfAllowed(promptText, false, () => {
        this._handsFreeTimer = setTimeout(launch, 120);
      });
    },

    stopAllCapture(force = false) {
      if (!force && this._preservingLiveMic) return;
      this._lastMicTapTs = 0;
      clearTimeout(this._handsFreeTimer);
      if (force) this._handsFreeActive = false;
      this._preservingLiveMic = false;
      this._liveTranscript = "";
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
      this.stopAllCapture(true);
      this.requestEpoch++;
      this.activeDraft = null;
      this.activeSession = null;
      this.config = null;
      this.configLoading = false;
      this.confirming = false;
      this.state = "ready";
      this.barEl?.remove();
      this.barEl = null;
      document.body?.classList.remove("hl-voice-spotlight");
      try { sessionStorage.removeItem("hl_va_cfg_v1"); } catch (_) {}
    },

    _syncSpotlight(active) {
      if (!document.body) return;
      if (active) {
        if (!document.querySelector(".hl-voice-spotlight-backdrop")) {
          const bd = document.createElement("div");
          bd.className = "hl-voice-spotlight-backdrop";
          bd.setAttribute("aria-hidden", "true");
          document.body.appendChild(bd);
        }
        document.body.classList.add("hl-voice-spotlight");
      } else {
        document.body.classList.remove("hl-voice-spotlight");
      }
    },

    showPanel(show = true) {
      const panel = this.barEl?.querySelector("[data-va-panel]");
      if (panel) panel.hidden = !show;
      this.barEl?.querySelector("[data-va-mic-btn]")?.setAttribute("aria-expanded", String(show));
      const curView = (location.hash || "#home").replace(/^#/, "").split("/")[0] || "home";
      const spotlightOn = Boolean(show && (this.activeDraft || this.activeSession) && curView !== "home");
      this._syncSpotlight(spotlightOn);
    },

    setState(nextState, message) {
      this.state = nextState;
      if (nextState === "ready" || nextState === "unavailable") this._lastMicTapTs = 0;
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
        micBtn.setAttribute("aria-label", listening ? "Stop listening" : "Harborlight Assistant");
      }
      if (labelEl) {
        labelEl.textContent = listening
          ? "Listening…"
          : processing
            ? "Checking your details…"
            : saved
              ? (message || "Done!")
              : "Harborlight Assistant";
      }
      if (subEl) {
        subEl.textContent = saved
          ? "Saved — tap to speak again"
          : (hasDraft && !listening && !processing
            ? "Tap microphone to update"
            : "Tap to speak");
      }
      if (actionEl) {
        actionEl.textContent = listening ? "Tap to stop" : "";
        actionEl.hidden = !actionEl.textContent;
      }
      if (!listening) {
        bar.querySelectorAll(".hl-voice-wave i").forEach(el => { el.style.transform = ""; el.style.animation = ""; el.style.opacity = ""; });
      }
      if (msgEl) {
        msgEl.textContent = listening || saved || nextState === "ready" ? "" : (message || "");
      }
      if (captionEl && nextState === "ready") {
        captionEl.textContent = "";
      }

      const currentViewNow = (location.hash || "#home").replace(/^#/, "").split("/")[0] || "home";
      // Never show the review dropdown on the main #home dashboard when SPA router auto-navigates to subpages
      const shouldExpand = Boolean(
        (hasDraft && (currentViewNow !== "home" || typeof window.render !== "function")) ||
        listening ||
        (processing && Boolean(captionEl?.textContent))
      );
      this.showPanel(shouldExpand);

      // Smoothly hold emerald green saved glow for 3.6s before fading back to gold ribbon
      if (saved) {
        this._savedMessage = message || "Done!";
        this._autoCollapseTimer = setTimeout(() => {
          if (this.state === "saved" && !this.activeDraft && !this.activeSession) {
            this._savedMessage = "";
            this.setState("ready", "");
          }
        }, 3600);
      }
    },

    async submitTranscript(transcript, viewName, sourceMode = "voice", alternatives = []) {
      let clean = String(transcript || "").trim();
      if (clean) this._lastHeardTranscript = clean;
      const RESTART_ONLY_RE = /^(?:restart|start\s+over|go\s+back|redo|do\s+over|scratch\s+that|try\s+again|clear\s+that|reset|begin\s+again|i\s+messed\s+up|messed\s+up|never\s*mind\s+(?:start\s+over|restart|go\s+back|try\s+again)|reiniciar|empezar\s+de\s+nuevo)[.!?]*$/i;
      const MID_RESTART_SPLIT_RE = /\b(?:scratch\s+that|start\s+over|restart|go\s+back|do\s+over|try\s+again|i\s+messed\s+up|messed\s+up)\b[,.\s]*/i;
      if (clean && RESTART_ONLY_RE.test(clean)) {
        await this.restartFromScratch();
        return;
      }
      if (clean && MID_RESTART_SPLIT_RE.test(clean)) {
        const parts = clean.split(MID_RESTART_SPLIT_RE);
        const after = String(parts[parts.length - 1] || "").trim();
        if (!after) {
          await this.restartFromScratch();
          return;
        }
        clean = after;
      }
      if (this.state === "processing" || this.confirming || this.activeDraft) return;
      const requestEpoch = ++this.requestEpoch;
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
        const bodyPayload = {
          transcript: clean,
          workflow_id: null, // Let server classify from allowlist (or use form context)
          current_view: viewName || "home",
          source_mode: sourceMode,
          locale: this.preferences.language || "en-US",
        };
        if (Array.isArray(alternatives) && alternatives.length) {
          bodyPayload.alternatives = alternatives.slice(0, 4);
        }
        const draft = await voiceApi("/draft", {
          method: "POST",
          body: JSON.stringify(bodyPayload),
        });
        if (requestEpoch !== this.requestEpoch) {
          if (draft.draft_id) voiceApi(`/draft/${draft.draft_id}/cancel`, { method: "POST" }).catch(() => {});
          return;
        }
        // Special direct launch for multi-item counting session
        if (draft.workflow_id === "operational_help" && draft.ui_action?.open_modal === "start_counting_session") {
          this.activeDraft = null;
          this._stageUiNavigation(draft.ui_action);
          await this.startCountingSession();
          return;
        }
        // If speech wasn't understood and fell back to generic Pantry Help with no live answer/modal,
        // quietly discard the draft and return straight to calm idle "Tap & speak" with NO dropdown.
        const isUnrecognizedFallback =
          draft.workflow_id === "operational_help" &&
          !draft.fields?.live_answer &&
          !draft.ui_action?.open_modal &&
          (!draft.fields?.guidance || /^Tap any tile on Home, or speak a pantry task\.?$/i.test(String(draft.fields.guidance).trim()));
        if (isUnrecognizedFallback) {
          if (draft.draft_id) voiceApi(`/draft/${draft.draft_id}/cancel`, { method: "POST" }).catch(() => {});
          this.activeDraft = null;
          this._handsFreeActive = false;
          clearTimeout(this._handsFreeTimer);
          this.setState("ready", "");
          return;
        }
        this.activeDraft = draft;
        this.errorCountInView = 0;
        this._handsFreeActive = (sourceMode === "voice" && draft.workflow_id !== "operational_help");
        // Always navigate directly off #home to the workflow's subpage so no review dropdown ever covers Home
        const WORKFLOW_TARGET_ROUTES = {
          returning_checkin: "#households",
          new_household: "#households",
          edit_household: "#households",
          undo_checkin: "#households",
          neighbor_authorization: "#households",
          inventory_count: "#inventory",
          inventory_receive: "#inventory",
          donation_record: "#inventory",
          inventory_adjust: "#inventory",
          inventory_threshold: "#inventory",
          add_inventory_item: "#inventory",
          lot_writeoff: "#inventory",
          add_donor: "#inventory",
          pantry_needs: "#inventory",
          counting_session: "#inventory",
          inventory_distribute: "#distribution",
          bag_preparation: "#distribution",
          schedule_delivery: "#distribution",
          assign_delivery_driver: "#distribution",
          assigned_delivery: "#distribution",
          reset_weekly_deliveries: "#distribution",
          manage_volunteer: "#volunteers",
          volunteer_shift: "#volunteers",
          assign_volunteer_shift: "#volunteers",
          create_shift: "#volunteers",
          manage_shift: "#volunteers",
          admin_expense: "#reports",
          set_monthly_budget: "#reports",
          confirm_receipt: "#reports",
          add_contact: "#contacts",
          invite_team_member: "#settings",
        };
        const curHashView = (location.hash || "#home").replace(/^#/, "").split("/")[0] || "home";
        const autoRoute = draft.ui_action?.route || WORKFLOW_TARGET_ROUTES[draft.workflow_id] || "";
        if (draft.ui_action) {
          this._stageUiNavigation(draft.ui_action);
        } else if (curHashView === "home" && autoRoute && autoRoute !== "#home") {
          this._stageUiNavigation({ route: autoRoute, auto_navigate: true });
        }
        if (draft.clarifications && draft.clarifications.length > 0) {
          const q = draft.clarifications[0].question;
          this.setState("clarification", q);
          this.renderDraftReview();
          if (this._handsFreeActive) {
            this._scheduleHandsFreeFollowUp({ awaitingConfirm: false, promptText: q });
          } else {
            this.speakIfAllowed(q, false);
          }
        } else {
          // Task fields are complete — DO NOT auto-relisten! Wait for user to review/Save or tap Speak again.
          this._handsFreeActive = false;
          clearTimeout(this._handsFreeTimer);
          this.setState("review", "");
          this.renderDraftReview();
          this.speakIfAllowed(`Draft ready for ${draft.workflow_title}. Please review and confirm.`, false);
        }
      } catch (err) {
        if (requestEpoch !== this.requestEpoch) return;
        const isNetErr = navigator.onLine === false || err instanceof TypeError || /failed to fetch|network|offline/i.test(String(err?.message || ""));
        if (isNetErr && window.HarborlightOffline) {
          const offDraft = parseOfflineVoiceDraft(clean, viewName);
          this.activeDraft = offDraft;
          this.errorCountInView = 0;
          this.setState(offDraft.ready_to_confirm ? "review" : "clarification", offDraft.clarifications?.[0]?.question || "Offline draft ready — tap Save to queue for sync.");
          this.renderDraftReview();
          return;
        }
        this.errorCountInView++;
        this.activeDraft = null;
        this._handsFreeActive = false;
        this.setState("ready", "");
      }
    },

    _speculativePrepare(interimText) {
      if (this.state !== "listening" || this.activeDraft) return;
      const t = String(interimText || "").trim().toLowerCase();
      if (t.length < 7) return;
      const rules = [
        { re: /\b(?:new\s+household|household\s+intake|register\s+(?:a\s+)?(?:new\s+)?(?:household|neighbor|family)|add\s+(?:a\s+)?new\s+neighbor)\b/, route: "#households", api: "/api/households", label: "Preparing Register New Household…" },
        { re: /\b(?:check\s*in|sign\s*in|give\s+.*bags?\s+to)\b/, route: "#households", api: "/api/households", label: "Searching Households & Intake…" },
        { re: /\b(?:receive\s+donation|donated|received\s+\d+|inventory|counted\s+\d+|low\s+stock|build\s+.*bags?|prepared\s+\d+|needs?\s+list)\b/, route: "#inventory", api: "/api/inventory", label: "Preparing Inventory & Donations…" },
        { re: /\b(?:delivery|deliveries|driver|out\s+for\s+delivery|marked?\s+delivered|reset\s+deliveries)\b/, route: "#distribution", api: "/api/st-josephs/deliveries", label: "Preparing Distribution & Deliveries…" },
        { re: /\b(?:shift|volunteer|assign\s+volunteer|clock\s+me)\b/, route: "#volunteers", api: "/api/shifts", label: "Preparing Volunteers & Shifts…" },
        { re: /\b(?:expense|spent|receipt|grant\s+pack|board\s+report|budget|reports?\s+and\s+money)\b/, route: "#reports", api: "/api/reports/summary", label: "Preparing Reports & Money…" },
        { re: /\b(?:contact|organization\s+contact|donor\s+contact)\b/, route: "#contacts", api: "/api/contacts", label: "Preparing Contacts…" },
      ];
      const hit = rules.find(r => r.re.test(t));
      if (!hit) return;
      const msgEl = this.barEl?.querySelector("[data-va-status-msg]");
      if (msgEl && msgEl.textContent !== hit.label) {
        msgEl.textContent = hit.label;
      }
      if (this._specPrefetchedRoute !== hit.route) {
        this._specPrefetchedRoute = hit.route;
        if (typeof window.__hlCachedGet === "function" && hit.api) {
          window.__hlCachedGet(hit.api).catch(() => {});
        }
        const curView = (location.hash || "#home").replace(/^#/, "").split("/")[0] || "home";
        const targetView = hit.route.replace(/^#/, "");
        if (targetView && targetView !== curView && typeof window.render === "function") {
          this._preservingLiveMic = true;
          clearTimeout(this._preserveTimer);
          location.hash = hit.route;
          this._preserveTimer = setTimeout(() => { this._preservingLiveMic = false; }, 1600);
        }
      }
    },

    _stageUiNavigation(uiAction) {
      if (!uiAction || typeof window.render !== "function") return;
      this._pendingUiAction = uiAction;
      const targetRoute = String(uiAction.route || "");
      const curView = (location.hash || "#home").replace(/^#/, "").split("/")[0] || "home";
      const targetView = targetRoute.replace(/^#/, "").split("/")[0] || curView;
      if (uiAction.auto_navigate && targetRoute.startsWith("#") && targetView !== curView) {
        this._navigatingForDraft = true;
        location.hash = targetRoute;
        setTimeout(() => { this._navigatingForDraft = false; }, 600);
      } else {
        setTimeout(() => this._applyPendingUiAction(), 80);
      }
    },

    _applyPendingUiAction() {
      const act = this._pendingUiAction;
      if (!act) return;
      this._pendingUiAction = null;
      const content = document.getElementById("content");
      if (!content) return;
      if (act.tab === "money") {
        content.querySelector('[data-rtab="money"]')?.click();
      } else if (act.tab === "report") {
        content.querySelector('[data-rtab="report"]')?.click();
      } else if (act.tab === "low_stock") {
        const lowBtn = content.querySelector("#filter-low-toggle");
        if (lowBtn && lowBtn.getAttribute("aria-pressed") !== "true") lowBtn.click();
      }
      if (act.report_period) {
        content.querySelector(`[data-period="${act.report_period}"]`)?.click();
      }
      if (act.open_modal === "open_daily_overview") {
        const det = content.querySelector(".home-today-details");
        if (det) det.open = true;
      } else if (act.open_modal === "open_bag_builder") {
        window.HarborlightStJosephsUI?.openBagsForm?.();
      } else if (act.open_modal === "open_expense_form") {
        window.HarborlightStJosephsUI?.openExpenseForm?.();
      } else if (act.open_modal === "open_preferences") {
        this.openPreferencesModal();
      }
    },

    startFollowUpVoice({ autoTriggered = false, awaitingConfirm = false, promptText = "" } = {}) {
      const d = this.activeDraft;
      if (!d || this.confirming || this.state === "processing") return;
      if (!this.adapter.isSupported()) {
        this._handsFreeActive = false;
        this.setState("not_saved", "Microphone is unavailable — tap any field above to edit.");
        return;
      }
      if (this.state === "listening") {
        this.adapter.stop();
        return;
      }
      if (!autoTriggered) this._handsFreeActive = true;
      const epoch = ++this.captureEpoch;
      const bar = this.barEl;
      const caption = bar?.querySelector("[data-va-caption]");
      const followupBtn = bar?.querySelector("[data-va-followup-btn]");
      const valid = () => epoch === this.captureEpoch && this.barEl === bar;
      const resetFollowupBtn = () => {
        const btn = this.barEl?.querySelector("[data-va-followup-btn]");
        if (btn) btn.textContent = "Speak to update";
      };
      if (caption) { delete caption.dataset.hasWords; caption.textContent = ""; }
      if (followupBtn) followupBtn.textContent = "Stop & apply";
      const listenMsg = awaitingConfirm
        ? "Listening — say 'Save' to confirm, 'Cancel' to discard, or speak a change…"
        : (promptText || d.clarifications?.[0]?.question || "Speak the detail to add or change…");
      const expectedFields = (d.clarifications || []).map((c) => c.field).filter(Boolean);
      this.setState("listening", listenMsg);
      this.adapter.start({
        lang: this.preferences.language || "en-US",
        pauseToleranceMs: 2500,
        initialSpeechTimeoutMs: 5000,
        noInstructionTimeoutMs: 2500,
        vocabHints: this.config?.vocabulary_hints || [],
        currentView: (location.hash || "#home").replace(/^#/, "").split("/")[0] || "home",
        allowShortAnswer: true,
        expectedFields,
        readyToConfirm: Boolean(d.ready_to_confirm),
        awaitingConfirm: Boolean(awaitingConfirm),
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
        onError: (_code, friendly) => {
          if (!valid()) return;
          this.captureEpoch++;
          this._handsFreeActive = false;
          resetFollowupBtn();
          this.setState(d.ready_to_confirm ? "review" : "clarification", friendly);
        },
        onEnd: async (capturedText, meta) => {
          if (!valid()) return;
          this.captureEpoch++;
          resetFollowupBtn();
          const clean = String(capturedText || "").trim();
          if (!clean) {
            // Stop hands-free loop cleanly after 2 seconds of silence — never loop forever
            this._handsFreeActive = false;
            const quietMsg = meta?.timedOutNoInstruction
              ? "Stopped listening after 2 seconds of no commands — tap Speak to update or Save when ready."
              : "No change heard — tap Speak to update again or edit any box.";
            this.setState(d.ready_to_confirm ? "review" : "clarification", quietMsg);
            return;
          }
          if (/^(?:restart|start\s+over|go\s+back|redo|do\s+over|scratch\s+that|try\s+again|clear\s+that|reset|begin\s+again|i\s+messed\s+up|messed\s+up|never\s*mind\s+(?:start\s+over|restart|go\s+back|try\s+again)|reiniciar|empezar\s+de\s+nuevo)[.!?]*$/i.test(clean)) {
            this._handsFreeActive = false;
            await this.restartFromScratch();
            return;
          }
          if (/^(?:cancel|never\s*mind|stop|discard|cancelar)[.!?]*$/i.test(clean) || (awaitingConfirm && /^(?:no|nope|don'?t\s+save)[.!?]*$/i.test(clean))) {
            this._handsFreeActive = false;
            await this.cancelDraft();
            return;
          }
          if (d.ready_to_confirm && /^(?:save|save\s+it|confirm|confirm\s+it|yes|yes\s+save(?:\s+it)?|yes\s+confirm|looks\s+good|submit|go\s+ahead|correct|that'?s\s+right|yep|yeah|s[ií]|guardar|confirmar)[.!?]*$/i.test(clean)) {
            this._handsFreeActive = false;
            await this.confirmDraft();
            return;
          }
          const reqEpoch = this.requestEpoch;
          this.setState("processing", "Updating your draft…");
          try {
            const updated = await voiceApi(`/draft/${d.draft_id}`, {
              method: "PATCH",
              body: JSON.stringify({
                revision: d.revision,
                field_updates: {},
                spoken_correction: clean,
              }),
            });
            if (reqEpoch !== this.requestEpoch) return;
            this.activeDraft = updated;
            const nextQ = updated.clarifications?.[0]?.question || "";
            if (updated.ready_to_confirm) {
              // Task is complete — stop listening and wait for user to tap Save or Speak again.
              this._handsFreeActive = false;
              clearTimeout(this._handsFreeTimer);
              this.setState("review", "");
              this.renderDraftReview();
              this.speakIfAllowed(`Updated. Draft ready for ${updated.workflow_title}. Please review and confirm.`, false);
            } else {
              this.setState("clarification", nextQ || "Please complete missing fields.");
              this.renderDraftReview();
              if (this._handsFreeActive && nextQ) {
                this._scheduleHandsFreeFollowUp({ awaitingConfirm: false, promptText: nextQ });
              }
            }
          } catch (err) {
            if (reqEpoch !== this.requestEpoch) return;
            this._handsFreeActive = false;
            this.setState("not_saved", err.message);
          }
        },
      });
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

      const FIELD_LABELS = {
        primary_contact: "Neighbor's full name",
        name: "Full name",
        zip_code: "ZIP code",
        household_size: "Household size",
        individuals_served: "People served",
        bag_quantity: "Bags",
        item_name: "Item name",
        date_value: "Expiration / Best-by date",
        donor_or_vendor: "Donor or vendor",
        shift_date: "Shift date",
        start_time: "Start time",
        end_time: "End time",
        donor_name: "Donor name",
      };
      const CANDIDATE_ID_FIELDS = new Set(["household_id", "delivery_id", "shift_id", "person_id", "item_id", "expense_id", "lot_id", "assignment_id"]);
      const HIDDEN_FIELDS = new Set(["guidance", "target_view", "operation", "update_permanent_size", "lots", "date_precision", "printed_date_text", "date_label_type", "source_type"]);
      const requiredSet = new Set(Array.isArray(d.required_fields) ? d.required_fields : []);

      // Include missing required fields FIRST so the user always has an input box to type into!
      const orderedKeys = [];
      const seenKeys = new Set();
      const missingKeys = [
        ...clarifications.map(c => c.field).filter(Boolean),
        ...Object.entries(fStatus).filter(([k, st]) => st === "missing" && (requiredSet.size === 0 || requiredSet.has(k))).map(([k]) => k),
      ];
      for (const mk of missingKeys) {
        if (seenKeys.has(mk) || mk.startsWith("_") || HIDDEN_FIELDS.has(mk)) continue;
        if (CANDIDATE_ID_FIELDS.has(mk) && candidates.length > 0) continue;
        seenKeys.add(mk);
        orderedKeys.push(mk);
      }
      for (const k of Object.keys(fields)) {
        if (seenKeys.has(k) || k.startsWith("_") || HIDDEN_FIELDS.has(k)) continue;
        seenKeys.add(k);
        orderedKeys.push(k);
      }
      const fieldEntries = orderedKeys.map(k => [k, fields[k] ?? ""]);
      const firstClar = clarifications[0];

      let bodyHtml = "";
      if (d.workflow_id === "operational_help") {
        bodyHtml = `
          <div class="hl-voice-tip" style="margin:4px 0">
            <span>${esc(fields.live_answer || fields.guidance || "Choose a pantry section below.")}</span>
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

        const showCandidates = candidates.length > 0 && (
          !fields.household_id ||
          d.workflow_id === "new_household" ||
          d.workflow_id === "assigned_delivery" ||
          d.workflow_id === "volunteer_shift" ||
          (clarifications.length > 0)
        );
        if (showCandidates) {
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
              const sel = Number(fields.delivery_id) === Number(cand.delivery_id) ? " is-selected" : "";
              return `<button type="button" class="hl-voice-cand-btn${sel}" data-va-pick-field="delivery_id" data-va-pick-val="${esc(cand.delivery_id)}">
                <span><strong>${esc(cand.household_name || ("Stop #" + cand.delivery_id))}</strong> — ${esc(cand.package_quantity)}x ${esc(cand.package_type)} (${esc(cand.status)})</span>
                <span>Select</span>
              </button>`;
            }
            if (cand.assignment_id) {
              return `<button type="button" class="hl-voice-cand-btn" data-va-pick-field="assignment_id" data-va-pick-val="${esc(cand.assignment_id)}">
                <span><strong>${esc(cand.title)}</strong> — ${esc(cand.shift_date)} ${esc(cand.start_time)}</span>
                <span>Select</span>
              </button>`;
            }
            if (cand.shift_id) {
              const sel = Number(fields.shift_id) === Number(cand.shift_id) ? " is-selected" : "";
              return `<button type="button" class="hl-voice-cand-btn${sel}" data-va-pick-field="shift_id" data-va-pick-val="${esc(cand.shift_id)}">
                <span><strong>${esc(cand.title)}</strong> — ${esc(cand.shift_date)} ${esc(cand.start_time)}–${esc(cand.end_time)}</span>
                <span>Select</span>
              </button>`;
            }
            if (cand.person_id) {
              const sel = Number(fields.person_id) === Number(cand.person_id) ? " is-selected" : "";
              return `<button type="button" class="hl-voice-cand-btn${sel}" data-va-pick-field="person_id" data-va-pick-val="${esc(cand.person_id)}">
                <span><strong>${esc(cand.person_name)}</strong> — ${esc(cand.role)}</span>
                <span>Select</span>
              </button>`;
            }
            if (cand.item_id) {
              const sel = Number(fields.item_id) === Number(cand.item_id) ? " is-selected" : "";
              return `<button type="button" class="hl-voice-cand-btn${sel}" data-va-pick-field="item_id" data-va-pick-val="${esc(cand.item_id)}">
                <span><strong>${esc(cand.item_name)}</strong> — ${esc(cand.quantity)} ${esc(cand.unit)} on hand</span>
                <span>Select</span>
              </button>`;
            }
            if (cand.expense_id) {
              const sel = Number(fields.expense_id) === Number(cand.expense_id) ? " is-selected" : "";
              return `<button type="button" class="hl-voice-cand-btn${sel}" data-va-pick-field="expense_id" data-va-pick-val="${esc(cand.expense_id)}">
                <span><strong>${esc(cand.vendor)}</strong> — $${esc(Number(cand.amount || 0).toFixed(2))} (${esc(cand.purchase_date)})</span>
                <span>Select</span>
              </button>`;
            }
            if (cand.lot_id) {
              const sel = Number(fields.lot_id) === Number(cand.lot_id) ? " is-selected" : "";
              return `<button type="button" class="hl-voice-cand-btn${sel}" data-va-pick-field="lot_id" data-va-pick-val="${esc(cand.lot_id)}">
                <span><strong>${esc(cand.item_name)}</strong> — ${esc(cand.available_quantity)} ${esc(cand.unit)} (${esc(cand.date)})</span>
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

        const FULL_ROW_FIELDS = new Set(["primary_contact", "name", "title", "item_name", "vendor", "donor_name", "notes"]);
        const PLACEHOLDERS = {
          primary_contact: "Full name (e.g., Maria Lopez)",
          zip_code: "e.g., 92315",
          household_size: "Number of people",
          phone: "Optional phone number",
          date_value: "Optional (e.g., 2027-10-15 or Oct 2027)",
          donor_or_vendor: "Optional donor or vendor",
        };
        bodyHtml += `<div class="hl-voice-field-grid">`;
        for (const [k, val] of fieldEntries) {
          const isRequired = requiredSet.has(k) || clarifications.some(c => c.field === k);
          const rawSt = fStatus[k] || (val === "" || val === null || val === undefined ? (isRequired ? "missing" : "optional") : "provided");
          const st = (!isRequired && rawSt === "missing") ? "optional" : rawSt;
          const isMissing = isRequired && (st === "missing" || val === "" || val === null || val === undefined);
          const isFullRow = FULL_ROW_FIELDS.has(k) || isMissing;
          const stLabel = { provided: "From speech", verified_record: "Verified record", missing: "Required", ambiguous: "Needs review" }[st] || st;
          const displayVal = Array.isArray(val) ? val.join(", ") : String(val ?? "");
          const niceLabel = FIELD_LABELS[k] || k.replace(/_/g, " ").replace(/^./, c => c.toUpperCase());
          const placeholder = PLACEHOLDERS[k] || (isMissing ? `Enter ${niceLabel.toLowerCase()}` : `Optional ${niceLabel.toLowerCase()}`);
          bodyHtml += `
            <div class="hl-voice-field${isMissing ? " is-missing" : ""}${isFullRow ? " is-full-row" : ""}">
              <label for="va-f-${esc(k)}">
                <span>${esc(niceLabel)}</span>
                ${["missing","ambiguous"].includes(st) ? `<span class="hl-voice-src-tag" data-src="${esc(st)}">${esc(stLabel)}</span>` : ""}
              </label>
              <input id="va-f-${esc(k)}" data-va-edit-field="${esc(k)}" ${["quantity","amount","individuals_served","bag_quantity","household_size","prepared_qty"].includes(k) ? 'inputmode="decimal"' : ""} placeholder="${esc(placeholder)}" value="${esc(displayVal)}">
            </div>
          `;
        }
        bodyHtml += `</div>`;
      }

      const canConfirm = d.workflow_id === "operational_help" || d.ready_to_confirm;
      const heard = (
        this.barEl?.querySelector("[data-va-caption]")?.textContent?.trim()
        || this._lastHeardTranscript
        || d.transcript
        || d.raw_transcript
        || ""
      ).trim();
      host.innerHTML = `
        <div class="hl-voice-review" role="region" aria-label="Review voice draft">
          <div class="hl-voice-review-head">
            <div><h3 class="hl-voice-review-title">${esc(d.workflow_title)}</h3>
              <p class="hl-voice-review-hint">Not saved yet — check the details, tap any field to change it, then tap Save.</p></div>
          </div>
          ${bodyHtml}
          <details class="hl-voice-heard"><summary>What I heard</summary><p>${esc(heard || "No speech transcript recorded yet.")}</p></details>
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
        inputs.forEach(input => {
          input.addEventListener("focus", () => {
            this._handsFreeActive = false;
            clearTimeout(this._handsFreeTimer);
            if (this.state === "listening") this.stopAllCapture(true);
          });
          input.addEventListener("input", () => {
            confirmBtn.disabled = !canConfirm && !dirty();
          });
        });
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
            if (d._offline_local) {
              const merged = Object.assign({}, d.fields, updates);
              const reqs = d.workflow_id === "new_household" ? ["primary_contact", "zip_code", "household_size"] : (d.workflow_id === "manage_volunteer" ? ["name"] : ["prepared_qty"]);
              const clars = reqs.filter(k => !merged[k]).map(k => ({ field: k, question: `Please provide ${k.replace(/_/g, " ")}.`, options: [] }));
              this.activeDraft = Object.assign({}, d, { revision: d.revision + 1, fields: merged, clarifications: clars, ready_to_confirm: clars.length === 0 });
              this.renderDraftReview();
              if (clars.length) {
                this.setState("clarification", clars[0].question);
                return;
              }
            } else {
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
              const DERIVED_KEYS = new Set(["date_value", "date_precision", "printed_date_text", "date_label_type", "city", "county"]);
              const unchanged = Object.keys(expected).every(key =>
                DERIVED_KEYS.has(key) || JSON.stringify(expected[key]) === JSON.stringify(updated.fields?.[key])
              ) && Object.keys(updated.fields || {}).every(key => (key in expected) || DERIVED_KEYS.has(key));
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
      this._handsFreeActive = false;
      clearTimeout(this._handsFreeTimer);
      this.stopAllCapture(true);
      const epoch = this.requestEpoch;
      if (d.workflow_id === "operational_help") {
        const target = d.fields?.target_view || "#home";
        const uiAct = d.ui_action || { route: target, auto_navigate: true };
        this.activeDraft = null;
        this.renderDraftReview();
        this.setState("saved", "Done.");
        if (target.startsWith("#") && location.hash !== target) {
          this._pendingUiAction = uiAct;
          location.hash = target;
        } else {
          this._pendingUiAction = uiAct;
          this._applyPendingUiAction();
        }
        return;
      }
      if (d._offline_local) {
        try {
          queueOfflineDraftCommit(d);
          this.activeDraft = null;
          this.renderDraftReview();
          this.setState("saved", `${d.workflow_title} queued offline — will sync automatically when connected.`);
          return { ok: true, queued_offline: true };
        } catch (err) {
          this.setState("not_saved", err.message);
          return;
        }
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
        if (typeof window.__hlRefreshView === "function") {
          setTimeout(() => window.__hlRefreshView(), 180);
        } else if (typeof window.render === "function") {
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
      this._handsFreeActive = false;
      clearTimeout(this._handsFreeTimer);
      this.stopAllCapture(true);
      this.requestEpoch++;
      const d = this.activeDraft;
      this.activeDraft = null;
      this.renderDraftReview();
      if (d) {
        voiceApi(`/draft/${d.draft_id}/cancel`, { method: "POST" }).catch(() => {});
      }
      this.setState("ready", "Draft cancelled. Nothing was saved.");
    },

    async restartFromScratch() {
      if (this.confirming) return;
      this._handsFreeActive = false;
      clearTimeout(this._handsFreeTimer);
      this.stopAllCapture(true);
      this.requestEpoch++;
      const d = this.activeDraft;
      const s = this.activeSession;
      this.activeDraft = null;
      this.activeSession = null;
      this.renderDraftReview();
      if (d && d.draft_id) {
        voiceApi(`/draft/${d.draft_id}/cancel`, { method: "POST" }).catch(() => {});
      }
      if (s && s.session_id) {
        voiceApi(`/counting-sessions/${s.session_id}/cancel`, { method: "POST" }).catch(() => {});
      }
      const cap = this.barEl?.querySelector("[data-va-caption]");
      if (cap) cap.textContent = "";
      this.setState("ready", "Restarted — listening from scratch…");
      this._lastMicTapTs = 0;
      const mic = this.barEl?.querySelector("[data-va-mic-btn]");
      if (mic) {
        setTimeout(() => {
          if (!this.activeDraft && !this.confirming && this.state === "ready") {
            mic.click();
          }
        }, 160);
      }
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
      if (!["home", "households", "distribution", "inventory", "volunteers", "reports", "contacts"].includes(view)) return;
      const grid = view === "home" ? content.querySelector(".bento-home .bento-grid") : null;
      const heading = view !== "home" ? (content.querySelector(".graphite-heading") || content.querySelector(".simple-page-head") || content.querySelector(".subpage-back-row") || content.querySelector("h1")) : null;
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
      // Preserve in-progress UI on same-view data refresh OR live speculative mic navigation; never interrupt speech!
      if (this.barEl && (this.barEl.dataset.view === view || (this._preservingLiveMic && this.state === "listening"))) {
        this.barEl.dataset.view = view;
        this.barEl.className = "hl-voice-bar" + (grid ? " hl-voice-home" : " hl-voice-subpage");
        if (grid) grid.prepend(this.barEl);
        else heading.after(this.barEl);
        return;
      }
      const keepLiveMic = Boolean(this._preservingLiveMic && this.state === "listening" && this.adapter._active);
      if (!keepLiveMic) {
        this.stopAllCapture();
      }
      const bar = document.createElement("section");
      bar.className = "hl-voice-bar" + (grid ? " hl-voice-home" : " hl-voice-subpage");
      bar.dataset.view = view;
      bar.setAttribute("aria-label", "Voice assistant");
      bar.setAttribute("data-guidance", this.preferences.guidance_level || "assisted");
      const tip = (VIEW_TIPS[view] || VIEW_TIPS.home)[0];
      bar.innerHTML = `
        <button type="button" class="hl-voice-ribbon bento-tile" data-va-mic-btn aria-pressed="false" aria-expanded="false" aria-controls="va-voice-panel">
          <span class="hl-voice-saved-overlay" aria-hidden="true"></span>
          <span class="hl-voice-orb" aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
              <rect x="9" y="2" width="6" height="12" rx="3"/>
              <path d="M5 10a7 7 0 0 0 14 0"/>
              <line x1="12" y1="17" x2="12" y2="22"/>
              <line x1="9" y1="22" x2="15" y2="22"/>
            </svg>
            <svg class="hl-voice-stop-icon" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><rect x="7" y="7" width="10" height="10" rx="2"/></svg>
          </span>
          <span class="hl-voice-ribbon-copy">
            <span class="hl-voice-ribbon-title-row">
              <span data-va-mic-label>Harborlight Assistant</span>
              <span class="hl-voice-live-dot" aria-hidden="true"></span>
            </span>
            <span class="hl-voice-ribbon-sub" data-va-mic-sub>Tap to speak</span>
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
        const nowTs = Date.now();
        if (this._lastMicTapTs && (nowTs - this._lastMicTapTs) < 320) return;
        this._lastMicTapTs = nowTs;
        // If actively listening (including during "Speak to update"), stop cleanly
        // and apply the spoken update WITHOUT cancelling the active draft!
        if (this.state === "listening") {
          if (this.adapter._active) {
            this.adapter.stop();
            return;
          }
          // Recover cleanly if UI state was stuck in listening after a view swap
          this.setState("ready", "");
        }
        // When a draft is open, tapping the top microphone bar updates the draft directly!
        if (this.activeDraft && this.activeDraft.workflow_id !== "operational_help") {
          this.startFollowUpVoice();
          return;
        }
        if (this.activeDraft) this.cancelDraft();
        if (!this.adapter.isSupported()) {
          this.setState("unavailable", "Microphone speech is not supported in this browser. Use the pantry buttons below.");
          return;
        }
        const epoch = ++this.captureEpoch;
        const valid = () => epoch === this.captureEpoch;
        const getCaption = () => this.barEl?.querySelector("[data-va-caption]") || null;
        this._specPrefetchedRoute = null;
        this._liveTranscript = "";
        const initCap = getCaption();
        if (initCap) { delete initCap.dataset.hasWords; initCap.textContent = ""; }
        this.setState("listening");
        this.adapter.start({
          lang: this.preferences.language || "en-US",
          pauseToleranceMs: 2500,
          initialSpeechTimeoutMs: 5000,
          noInstructionTimeoutMs: 2500,
          vocabHints: this.config?.vocabulary_hints || [],
          currentView: (location.hash || "#home").replace(/^#/, "").split("/")[0] || view,
          onListening: () => {
            const cap = getCaption();
            if (valid() && cap && !cap.dataset.hasWords) {
              cap.textContent = this._liveTranscript || "";
            }
          },
          onLevels: levels => {
            if (!valid() || !this.barEl) return;
            const bars = this.barEl.querySelectorAll(".hl-voice-wave i");
            bars.forEach((b, idx) => {
              const lv = levels[idx % levels.length] || 0.25;
              b.style.animation = "none";
              b.style.transform = `scaleY(${(0.3 + lv * 1.15).toFixed(2)})`;
              b.style.opacity = String(Math.min(1, 0.55 + lv * 0.5).toFixed(2));
            });
          },
          onInterim: txt => {
            if (!valid()) return;
            this._liveTranscript = txt;
            const cap = getCaption();
            if (cap) {
              cap.dataset.hasWords = "1";
              cap.textContent = txt;
            }
            this._speculativePrepare(txt);
          },
          onError: (code) => {
            if (!valid()) return;
            this._preservingLiveMic = false;
            this._liveTranscript = "";
            this.captureEpoch++;
            const cap = getCaption();
            if (cap) { delete cap.dataset.hasWords; cap.textContent = ""; }
            this.setState(code === "unsupported" ? "unavailable" : "ready", "");
          },
          onEnd: (capturedText, meta) => {
            if (!valid() || this.state !== "listening") return;
            this._preservingLiveMic = false;
            this.captureEpoch++;
            const cap = getCaption();
            if (cap) delete cap.dataset.hasWords;
            const currentView = (location.hash || "#home").replace(/^#/, "").split("/")[0] || view;
            if (capturedText && capturedText.trim()) {
              if (cap) cap.textContent = capturedText.trim();
              this._liveTranscript = "";
              this.submitTranscript(capturedText.trim(), currentView, "voice", meta?.alternatives || []);
            } else {
              if (cap) cap.textContent = "";
              this._liveTranscript = "";
              this.setState("ready", "");
            }
          },
        });
      };
      mic.onclick = start;
      const preservedState = keepLiveMic
        ? "listening"
        : (this.state === "saved" && !this.activeDraft && !this.activeSession
          ? "saved"
          : (this.activeDraft
            ? ((this.activeDraft.clarifications && this.activeDraft.clarifications.length) ? "clarification" : "review")
            : (this.activeSession ? "review" : "ready")));
      const preservedMsg = keepLiveMic
        ? "Listening — keep speaking, tap when finished."
        : (preservedState === "saved"
          ? (this._savedMessage || "Saved.")
          : (this.activeDraft
            ? ((this.activeDraft.clarifications && this.activeDraft.clarifications[0]?.question) || "")
            : (this.activeSession ? "Review and tap Confirm to save." : "")));
      this.setState(preservedState, preservedMsg);
      if (keepLiveMic && this._liveTranscript) {
        const cap = bar.querySelector("[data-va-caption]");
        if (cap) {
          cap.dataset.hasWords = "1";
          cap.textContent = this._liveTranscript;
        }
      }
      if (this.activeDraft) this.renderDraftReview();
      else if (this.activeSession) this.renderCountingSession();
      if (this._pendingUiAction) {
        setTimeout(() => this._applyPendingUiAction(), 60);
      }
      } finally {
        this._mounting = false;
      }
    },
  };

  // Lifecycle safety: cancel active capture on user navigation, background tab, or logout
  // (preserve live capture when speculative voice pre-navigation swaps views!)
  window.addEventListener("hashchange", () => {
    if (!controller._preservingLiveMic) {
      controller.stopAllCapture();
      if (!controller.confirming && !controller._navigatingForDraft) controller.requestEpoch++;
    }
    controller.errorCountInView = 0;
    controller.mountIntoCurrentView();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) controller.stopAllCapture(true);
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

  // Hydrate cached prefs & attach observer IMMEDIATELY (never fetch /api/voice/config before login!)
  controller.hydrateCachedConfig();
  function bootVoice() {
    initObserver();
    controller.mountIntoCurrentView();
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootVoice, { once: true });
  } else {
    bootVoice();
  }
})();

