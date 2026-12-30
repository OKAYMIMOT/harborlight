/* Harborlight — Non-Disruptive Hourly Scenic Backgrounds Controller
 * Implements the 5 approved Big Bear-inspired backgrounds behind the
 * Saint Joseph's Food Pantry dashboard without altering layout, routes,
 * form state, focus, scroll, or tile geometry.
 */
(function () {
  "use strict";

  const INTERVAL_MS = 900000; // 15 minutes for noticeable smooth rotation during shifts
  const STORAGE_PREFIX = "hl_bg_pref_v2:";

  const SCENES = [
    {
      id: "big-bear-mountain-view",
      label: "Big Bear Mountain View",
      assetUrl: "/static/backgrounds/01-big-bear-mountain-view.webp",
      softUrl: "/static/backgrounds/01-big-bear-mountain-view-soft.webp?v=20261230safari9",
      mobileTileUrl: "/static/backgrounds/01-big-bear-mountain-view-mobile.webp?v=20261230safari13",
      edgeColor: "#3080d6",
      focalPosition: "50% 45%",
      mobileFocalPosition: "56% 0%",
    },
    {
      id: "forest-calm",
      label: "Forest Calm",
      assetUrl: "/static/backgrounds/02-forest-calm.webp",
      softUrl: "/static/backgrounds/02-forest-calm-soft.webp?v=20261230safari9",
      mobileTileUrl: "/static/backgrounds/02-forest-calm-mobile.webp?v=20261230safari13",
      edgeColor: "#a6acad",
      focalPosition: "50% 50%",
      mobileFocalPosition: "50% 0%",
    },
    {
      id: "sunrise-serenity",
      label: "Sunrise Serenity",
      assetUrl: "/static/backgrounds/03-sunrise-serenity.webp",
      softUrl: "/static/backgrounds/03-sunrise-serenity-soft.webp?v=20261230safari9",
      mobileTileUrl: "/static/backgrounds/03-sunrise-serenity-mobile.webp?v=20261230safari13",
      edgeColor: "#cda69f",
      focalPosition: "50% 42%",
      mobileFocalPosition: "24% 0%",
    },
    {
      id: "winter-wonderland",
      label: "Winter Wonderland",
      assetUrl: "/static/backgrounds/04-winter-wonderland.webp",
      softUrl: "/static/backgrounds/04-winter-wonderland-soft.webp?v=20261230safari9",
      mobileTileUrl: "/static/backgrounds/04-winter-wonderland-mobile.webp?v=20261230safari13",
      edgeColor: "#4094e5",
      focalPosition: "50% 45%",
      mobileFocalPosition: "42% 0%",
    },
    {
      id: "nature-accent",
      label: "Nature Accent",
      assetUrl: "/static/backgrounds/05-nature-accent.webp",
      softUrl: "/static/backgrounds/05-nature-accent-soft.webp?v=20261230safari9",
      mobileTileUrl: "/static/backgrounds/05-nature-accent-mobile.webp?v=20261230safari13",
      edgeColor: "#7c7138",
      focalPosition: "50% 35%",
      mobileFocalPosition: "12% 0%",
    },
  ];

  let lastThemeColor = "";

  function clearThemeColorMeta() {
    try {
      lastThemeColor = "";
      document.querySelectorAll('meta[name="theme-color"]').forEach((node) => node.remove());
    } catch (_) {}
  }

  function setThemeColorMeta(color) {
    try {
      const nextColor = color || "#f6f7f4";
      if (lastThemeColor === nextColor && document.querySelector('meta[name="theme-color"]')) {
        return;
      }
      lastThemeColor = nextColor;
      document.querySelectorAll('meta[name="theme-color"]').forEach((node) => node.remove());
      const meta = document.createElement("meta");
      meta.name = "theme-color";
      meta.content = nextColor;
      document.head.appendChild(meta);
    } catch (_) {}
  }

  function isMobileOrTouchViewport() {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    try {
      return window.matchMedia("(max-width: 900px), (hover: none) and (pointer: coarse)").matches;
    } catch (_) {
      return false;
    }
  }

  function isWideLandscapeViewport() {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    try {
      return window.matchMedia("(min-aspect-ratio: 16/9)").matches;
    } catch (_) {
      return false;
    }
  }

  function applyRootCanvasStyle(scene) {
    if (!scene) return;
    const isMob = isMobileOrTouchViewport();
    const rootUrl = (isMob && scene.mobileTileUrl) ? scene.mobileTileUrl : (scene.softUrl || scene.assetUrl);
    const edgeColor = scene.edgeColor || "#3080d6";
    const root = document.documentElement;
    if (root) {
      // On mobile/touch, layer matching top (28px) and bottom (48px) edge feathers over the
      // 2x-tall vertically mirrored tile with repeat-y so both the top status bar and the
      // bottom Safari bar (expanded or collapsed on scroll) blend seamlessly with zero hard cut.
      root.style.setProperty("background-color", edgeColor, "important");
      if (isMob && scene.mobileTileUrl) {
        const wide = isWideLandscapeViewport();
        const pos = wide ? "50% 0%" : (scene.mobileFocalPosition || "50% 0%");
        const size = wide ? "100% 28px, 100% 48px, 100% auto" : "100% 28px, 100% 48px, auto 200%";
        root.style.setProperty(
          "background-image",
          `linear-gradient(to bottom, ${edgeColor} 0px, rgba(0, 0, 0, 0) 28px), linear-gradient(to top, ${edgeColor} 0px, rgba(0, 0, 0, 0) 48px), url("${rootUrl}")`,
          "important"
        );
        root.style.setProperty("background-size", size, "important");
        root.style.setProperty("background-position", `0 0, 0 100%, ${pos}`, "important");
        root.style.setProperty("background-repeat", "no-repeat, no-repeat, repeat-y", "important");
      } else {
        const pos = scene.focalPosition || "50% 50%";
        root.style.setProperty(
          "background-image",
          `linear-gradient(to bottom, ${edgeColor} 0px, rgba(0, 0, 0, 0) 28px), url("${rootUrl}")`,
          "important"
        );
        root.style.setProperty("background-size", "100% 28px, cover", "important");
        root.style.setProperty("background-position", `0 0, ${pos}`, "important");
        root.style.setProperty("background-repeat", "no-repeat, no-repeat", "important");
      }
    }
    if (document.body) {
      // Keep <body> transparent so it never paints a second offset copy of the photo on top of <html>.
      document.body.style.setProperty("background-color", "transparent", "important");
      document.body.style.setProperty("background-image", "none", "important");
    }
    setThemeColorMeta(edgeColor);
  }

  function syncChromeColor() {
    if (displayedSceneId && SCENE_BY_ID.has(displayedSceneId)) {
      applyRootCanvasStyle(SCENE_BY_ID.get(displayedSceneId).scene);
    } else if (!document.body.classList.contains("has-scenic-bg")) {
      setThemeColorMeta("#f6f7f4");
    }
  }

  const VALID_MODES = new Set(["auto", "fixed", "plain"]);
  const SCENE_BY_ID = new Map(SCENES.map((s, idx) => [s.id, { scene: s, index: idx }]));

  let nowProvider = () => Date.now();
  let currentUserKey = "default";
  let mounted = false;
  let timerId = null;
  let activeSlot = "a"; // alternates "a" and "b" for crossfade
  let displayedSceneId = null;
  let pendingSceneIndex = null;
  let loadSeq = 0;
  let failedUrls = new Set();
  let modalObserver = null;
  let listenersBound = false;

  function storageKey(userKey) {
    const clean = String(userKey || "default").trim().toLowerCase().replace(/[^a-z0-9@._-]/g, "_");
    return STORAGE_PREFIX + (clean || "default");
  }

  function defaultPref() {
    return {
      mode: "auto",
      fixedId: SCENES[0].id,
      anchor: nowProvider(),
    };
  }

  function validatePref(raw) {
    const now = nowProvider();
    if (!raw || typeof raw !== "object") return defaultPref();
    const mode = VALID_MODES.has(raw.mode) ? raw.mode : "auto";
    const fixedId = SCENE_BY_ID.has(raw.fixedId) ? raw.fixedId : SCENES[0].id;
    let anchor = Number(raw.anchor);
    if (!Number.isFinite(anchor) || anchor <= 0 || anchor > now + 60000) {
      anchor = now;
    }
    return { mode, fixedId, anchor };
  }

  function readPref() {
    try {
      const rawStr = localStorage.getItem(storageKey(currentUserKey));
      if (!rawStr) {
        const fresh = defaultPref();
        writePref(fresh);
        return fresh;
      }
      const parsed = JSON.parse(rawStr);
      const valid = validatePref(parsed);
      if (
        !parsed ||
        parsed.mode !== valid.mode ||
        parsed.fixedId !== valid.fixedId ||
        parsed.anchor !== valid.anchor
      ) {
        writePref(valid);
      }
      return valid;
    } catch (_) {
      const fresh = defaultPref();
      writePref(fresh);
      return fresh;
    }
  }

  function writePref(pref) {
    try {
      localStorage.setItem(storageKey(currentUserKey), JSON.stringify(pref));
    } catch (_) {}
  }

  function computeTargetIndex(pref, now) {
    if (pref.mode === "plain") return -1;
    if (pref.mode === "fixed") {
      const hit = SCENE_BY_ID.get(pref.fixedId);
      return hit ? hit.index : 0;
    }
    const elapsed = Math.max(0, now - pref.anchor);
    return Math.floor(elapsed / INTERVAL_MS) % SCENES.length;
  }

  function isHighContrastActive() {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    try {
      return (
        window.matchMedia("(forced-colors: active)").matches ||
        window.matchMedia("(prefers-contrast: more)").matches
      );
    } catch (_) {
      return false;
    }
  }

  function isReducedMotionActive() {
    if (typeof window === "undefined" || !window.matchMedia) return false;
    try {
      return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    } catch (_) {
      return false;
    }
  }

  function isWorkflowBusy() {
    if (typeof document === "undefined") return false;
    // 1. Any open <dialog> modal
    if (document.querySelector("dialog[open]")) return true;
    // 2. Active focus inside an editable form control
    const ae = document.activeElement;
    if (ae && ae !== document.body) {
      const tag = (ae.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || tag === "select" || ae.isContentEditable) {
        return true;
      }
    }
    // 3. Any form in #content marked dirty by user input
    if (document.querySelector("#content form[data-bg-dirty='1']")) return true;
    return false;
  }

  function getContainer() {
    return document.getElementById("hl-scenic-bg");
  }

  function getLayer(slot) {
    return document.getElementById(slot === "a" ? "hl-scenic-layer-a" : "hl-scenic-layer-b");
  }

  function setPlainVisual() {
    const container = getContainer();
    const layerA = getLayer("a");
    const layerB = getLayer("b");
    document.documentElement.classList.remove("has-scenic-bg");
    document.body.classList.remove("has-scenic-bg");
    document.documentElement.style.backgroundImage = "";
    document.documentElement.style.backgroundSize = "";
    document.documentElement.style.backgroundPosition = "";
    document.documentElement.style.backgroundRepeat = "";
    document.documentElement.style.backgroundColor = "";
    document.body.style.backgroundImage = "";
    document.body.style.backgroundSize = "";
    document.body.style.backgroundPosition = "";
    document.body.style.backgroundRepeat = "";
    document.body.style.backgroundColor = "";
    setThemeColorMeta("#f6f7f4");
    if (container) container.dataset.mode = "plain";
    if (layerA) {
      layerA.classList.remove("is-visible");
      layerA.style.backgroundImage = "";
    }
    if (layerB) {
      layerB.classList.remove("is-visible");
      layerB.style.backgroundImage = "";
    }
    displayedSceneId = null;
    pendingSceneIndex = null;
  }

  function decodeImage(url) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.decoding = "async";
      img.onload = () => {
        if (typeof img.decode === "function") {
          img.decode().then(() => resolve(url)).catch(() => resolve(url));
        } else {
          resolve(url);
        }
      };
      img.onerror = () => reject(new Error("Image load failed"));
      img.src = url;
    });
  }

  function applySceneIndex(targetIndex, { forceImmediate = false } = {}) {
    if (!mounted) return;
    if (targetIndex < 0 || isHighContrastActive()) {
      setPlainVisual();
      return;
    }

    const scene = SCENES[targetIndex] || SCENES[0];
    if (!scene) return;
    if (displayedSceneId === scene.id) {
      pendingSceneIndex = null;
      return;
    }

    // Defer visual swap if user is in a modal, active input, or dirty form
    // (Allow initial paint when nothing is displayed yet, or explicit Settings choice)
    if (!forceImmediate && displayedSceneId !== null && isWorkflowBusy()) {
      pendingSceneIndex = targetIndex;
      return;
    }

    const desktopUrl = scene.assetUrl;
    const mobileUrl = scene.mobileTileUrl || scene.softUrl || scene.assetUrl;
    const renderUrl = isMobileOrTouchViewport() ? mobileUrl : desktopUrl;
    if (failedUrls.has(renderUrl)) {
      // Avoid retry loops; retain current displayed image or plain fallback
      pendingSceneIndex = null;
      return;
    }

    // Apply root canvas image synchronously on first paint so iOS Safari renders
    // the full-bleed scenic photo behind top and bottom bars immediately.
    if (displayedSceneId === null) {
      applyRootCanvasStyle(scene);
    }

    const seq = ++loadSeq;
    decodeImage(renderUrl)
      .then(() => {
        if (!mounted || seq !== loadSeq) return; // ignore stale callback
        if (!forceImmediate && displayedSceneId !== null && isWorkflowBusy()) {
          pendingSceneIndex = targetIndex;
          return;
        }
        const container = getContainer();
        const nextSlot = activeSlot === "a" ? "b" : "a";
        const nextLayer = getLayer(nextSlot);
        const prevLayer = getLayer(activeSlot);
        if (!container || !nextLayer || !prevLayer) return;

        const instant = forceImmediate || isReducedMotionActive() || displayedSceneId === null;
        nextLayer.classList.toggle("no-transition", instant);
        prevLayer.classList.toggle("no-transition", instant);

        // Desktop layer uses full-res original assetUrl with CSS blur(12px) scale(1.06)
        nextLayer.style.backgroundImage = `url("${desktopUrl}")`;
        nextLayer.style.backgroundPosition = scene.focalPosition || "50% 50%";
        nextLayer.dataset.sceneId = scene.id;

        // Force reflow only when animating so opacity transitions cleanly
        if (!instant) {
          void nextLayer.offsetWidth;
        }
        nextLayer.classList.add("is-visible");
        prevLayer.classList.remove("is-visible");

        activeSlot = nextSlot;
        displayedSceneId = scene.id;
        pendingSceneIndex = null;
        container.dataset.mode = readPref().mode;
        container.dataset.sceneId = scene.id;
        applyRootCanvasStyle(scene);
        document.documentElement.classList.add("has-scenic-bg");
        document.body.classList.add("has-scenic-bg");
      })
      .catch(() => {
        if (!mounted || seq !== loadSeq) return;
        failedUrls.add(renderUrl);
        pendingSceneIndex = null;
        // Retain current image if one is already shown; otherwise stay on plain fallback
        if (!displayedSceneId) {
          setPlainVisual();
        }
      });
  }

  function clearTimer() {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
  }

  function scheduleNextTick(pref) {
    clearTimer();
    if (!mounted || pref.mode !== "auto" || isHighContrastActive()) return;
    const now = nowProvider();
    const elapsed = Math.max(0, now - pref.anchor);
    const remainder = elapsed % INTERVAL_MS;
    const delay = Math.min(60000, Math.max(1000, INTERVAL_MS - remainder));
    timerId = setTimeout(() => {
      timerId = null;
      reconcile();
    }, delay);
  }

  function reconcile({ forceImmediate = false } = {}) {
    if (!mounted) return;
    const pref = readPref();
    const now = nowProvider();
    const targetIdx = computeTargetIndex(pref, now);
    applySceneIndex(targetIdx, { forceImmediate });
    scheduleNextTick(pref);
  }

  function flushPendingIfSafe() {
    if (!mounted || pendingSceneIndex === null) return;
    if (isWorkflowBusy()) return;
    const target = pendingSceneIndex;
    pendingSceneIndex = null;
    applySceneIndex(target, { forceImmediate: false });
  }

  // Track form dirtiness passively without touching form values or focus
  function onDocumentInput(ev) {
    const form = ev.target && ev.target.closest ? ev.target.closest("#content form") : null;
    if (form) form.dataset.bgDirty = "1";
  }

  function onDocumentFormDone(ev) {
    const form = ev.target && ev.target.closest ? ev.target.closest("#content form") : null;
    if (form) delete form.dataset.bgDirty;
    setTimeout(flushPendingIfSafe, 120);
  }

  function onDocumentFocusOut() {
    setTimeout(flushPendingIfSafe, 120);
  }

  function onVisibilityChange() {
    if (document.hidden) {
      clearTimer();
      return;
    }
    reconcile();
  }

  function onHashChange() {
    setTimeout(flushPendingIfSafe, 150);
  }

  function onViewportChange() {
    if (displayedSceneId && SCENE_BY_ID.has(displayedSceneId)) {
      applyRootCanvasStyle(SCENE_BY_ID.get(displayedSceneId).scene);
    }
  }

  function bindListeners() {
    if (listenersBound) return;
    listenersBound = true;
    document.addEventListener("visibilitychange", onVisibilityChange);
    document.addEventListener("input", onDocumentInput, true);
    document.addEventListener("submit", onDocumentFormDone, true);
    document.addEventListener("reset", onDocumentFormDone, true);
    document.addEventListener("focusout", onDocumentFocusOut, true);
    window.addEventListener("hashchange", onHashChange);
    window.addEventListener("resize", onViewportChange, { passive: true });
    window.addEventListener("orientationchange", onViewportChange, { passive: true });

    const modal = document.getElementById("modal");
    if (modal && typeof MutationObserver !== "undefined") {
      modalObserver = new MutationObserver(() => {
        if (!modal.open) {
          setTimeout(flushPendingIfSafe, 80);
        }
      });
      modalObserver.observe(modal, { attributes: true, attributeFilter: ["open"] });
    }
  }

  function unbindListeners() {
    if (!listenersBound) return;
    listenersBound = false;
    document.removeEventListener("visibilitychange", onVisibilityChange);
    document.removeEventListener("input", onDocumentInput, true);
    document.removeEventListener("submit", onDocumentFormDone, true);
    document.removeEventListener("reset", onDocumentFormDone, true);
    document.removeEventListener("focusout", onDocumentFocusOut, true);
    window.removeEventListener("hashchange", onHashChange);
    window.removeEventListener("resize", onViewportChange);
    window.removeEventListener("orientationchange", onViewportChange);
    if (modalObserver) {
      modalObserver.disconnect();
      modalObserver = null;
    }
  }

  function mount() {
    if (mounted) return;
    mounted = true;
    bindListeners();
    reconcile({ forceImmediate: true });
  }

  function destroy() {
    mounted = false;
    loadSeq += 1;
    clearTimer();
    unbindListeners();
    pendingSceneIndex = null;
  }

  function setPreference(patch) {
    const current = readPref();
    const next = validatePref(Object.assign({}, current, patch || {}));
    if (patch && patch.mode === "auto" && current.mode !== "auto") {
      next.anchor = nowProvider();
    }
    writePref(next);
    failedUrls.clear();
    reconcile({ forceImmediate: true });
    return next;
  }

  function setUser(userKey) {
    const normalized = String(userKey || "default").trim().toLowerCase() || "default";
    if (normalized === currentUserKey && mounted) return;
    currentUserKey = normalized;
    failedUrls.clear();
    pendingSceneIndex = null;
    if (mounted) {
      reconcile({ forceImmediate: true });
    }
  }

  function setNowProvider(fn) {
    nowProvider = typeof fn === "function" ? fn : () => Date.now();
  }

  function getState() {
    const pref = readPref();
    const now = nowProvider();
    return {
      mounted,
      userKey: currentUserKey,
      pref,
      targetIndex: computeTargetIndex(pref, now),
      displayedSceneId,
      pendingSceneIndex,
      hasActiveTimer: timerId !== null,
      workflowBusy: isWorkflowBusy(),
      highContrast: isHighContrastActive(),
      reducedMotion: isReducedMotionActive(),
      scenes: SCENES,
    };
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }

  window.HarborlightBackgrounds = {
    SCENES,
    INTERVAL_MS,
    mount,
    destroy,
    reconcile,
    flushPendingIfSafe,
    setPreference,
    setUser,
    setNowProvider,
    getState,
    readPref,
    computeTargetIndex,
    isWorkflowBusy,
    syncChromeColor,
  };
})();
