/* Harborlight Worldwide Localization Engine (i18n, RTL, Currency & Units) */
(function () {
  "use strict";

  const RTL_LANGS = new Set(["ar", "he", "fa", "ur"]);

  const DICT = {
    en: {
      nav_home: "Home",
      nav_households: "Households",
      nav_distribution: "Distribution",
      nav_my_deliveries: "My Deliveries",
      nav_inventory: "Inventory & Donations",
      nav_volunteers: "Volunteers",
      nav_reports: "Reports",
      nav_settings: "Settings",
      sign_in: "Sign in",
      forgot_password: "Forgot password?",
      new_pantry_prompt: "New food pantry?",
      register_pantry: "Register your pantry",
      give_food: "Give Food",
      scan_pantry_card: "Scan Pantry Card",
      offline_queued: "Offline — updates queued to sync",
      sync_now: "Sync Now",
    },
    es: {
      nav_home: "Inicio",
      nav_households: "Familias",
      nav_distribution: "Entregas",
      nav_my_deliveries: "Mis Entregas",
      nav_inventory: "Inventario y Donaciones",
      nav_volunteers: "Voluntarios",
      nav_reports: "Informes",
      nav_settings: "Configuración",
      sign_in: "Iniciar sesión",
      forgot_password: "¿Olvidaste tu contraseña?",
      new_pantry_prompt: "¿Nueva despensa?",
      register_pantry: "Registra tu despensa",
      give_food: "Entregar Comida",
      scan_pantry_card: "Escanear Tarjeta QR",
      offline_queued: "Sin conexión — cambios en cola",
      sync_now: "Sincronizar",
    },
    fr: {
      nav_home: "Accueil",
      nav_households: "Foyers",
      nav_distribution: "Livraisons",
      nav_my_deliveries: "Mes Livraisons",
      nav_inventory: "Stock et Dons",
      nav_volunteers: "Bénévoles",
      nav_reports: "Rapports",
      nav_settings: "Paramètres",
      sign_in: "Se connecter",
      forgot_password: "Mot de passe oublié ?",
      new_pantry_prompt: "Nouvelle banque alimentaire ?",
      register_pantry: "Inscrire votre banque",
      give_food: "Donner Colis",
      scan_pantry_card: "Scanner Carte QR",
      offline_queued: "Hors ligne — en attente de synchro",
      sync_now: "Synchroniser",
    },
    pt: {
      nav_home: "Início",
      nav_households: "Famílias",
      nav_distribution: "Entregas",
      nav_my_deliveries: "Minhas Entregas",
      nav_inventory: "Estoque e Doações",
      nav_volunteers: "Voluntários",
      nav_reports: "Relatórios",
      nav_settings: "Configurações",
      sign_in: "Entrar",
      forgot_password: "Esqueceu a senha?",
      new_pantry_prompt: "Nova despensa solidária?",
      register_pantry: "Cadastrar despensa",
      give_food: "Entregar Alimentos",
      scan_pantry_card: "Escanear Cartão QR",
      offline_queued: "Offline — aguardando sincronização",
      sync_now: "Sincronizar",
    },
    ar: {
      nav_home: "الرئيسية",
      nav_households: "الأسر المستفيدة",
      nav_distribution: "التوصيل",
      nav_my_deliveries: "توصيلاتي",
      nav_inventory: "المخزون والتبرعات",
      nav_volunteers: "المتطوعون",
      nav_reports: "التقارير",
      nav_settings: "الإعدادات",
      sign_in: "تسجيل الدخول",
      forgot_password: "نسيت كلمة المرور؟",
      new_pantry_prompt: "بنك طعام جديد؟",
      register_pantry: "سجّل بنك الطعام",
      give_food: "تسليم طعام",
      scan_pantry_card: "مسح بطاقة الأسرة",
      offline_queued: "غير متصل — التحديثات بانتظار المزامنة",
      sync_now: "مزامنة الآن",
    },
    zh: {
      nav_home: "首页",
      nav_households: "受助家庭",
      nav_distribution: "配送",
      nav_my_deliveries: "我的配送",
      nav_inventory: "库存与捐赠",
      nav_volunteers: "志愿者",
      nav_reports: "报表",
      nav_settings: "设置",
      sign_in: "登录",
      forgot_password: "忘记密码？",
      new_pantry_prompt: "新食物银行？",
      register_pantry: "注册食物银行",
      give_food: "发放食物",
      scan_pantry_card: "扫描家庭二维码",
      offline_queued: "离线模式 — 更新待同步",
      sync_now: "立即同步",
    },
  };

  let activeLang = "en";
  let currencySymbol = "$";
  let currencyCode = "USD";
  let unitSystem = "imperial";

  try {
    const saved = localStorage.getItem("hl_lang");
    if (saved && DICT[saved]) activeLang = saved;
  } catch (_) {}

  function applyDirection(lang) {
    const isRtl = RTL_LANGS.has(lang);
    document.documentElement.lang = lang;
    document.documentElement.dir = isRtl ? "rtl" : "ltr";
    document.body?.classList?.toggle("is-rtl", isRtl);
  }

  function t(key, fallback) {
    return (DICT[activeLang] && DICT[activeLang][key]) || (DICT.en && DICT.en[key]) || fallback || key;
  }

  function applyNavTranslations(isDriver) {
    const map = {
      home: "nav_home",
      households: "nav_households",
      distribution: isDriver ? "nav_my_deliveries" : "nav_distribution",
      inventory: "nav_inventory",
      volunteers: "nav_volunteers",
      reports: "nav_reports",
      settings: "nav_settings",
    };
    document.querySelectorAll(".sidebar nav a[data-view]").forEach((el) => {
      const v = el.dataset.view;
      const key = map[v];
      if (!key) return;
      const icon = el.querySelector(".nav-icon");
      el.innerHTML = (icon ? icon.outerHTML : "") + " " + t(key, el.textContent.trim());
    });
  }

  function setLanguage(lang, persist = true) {
    if (!DICT[lang]) lang = "en";
    activeLang = lang;
    applyDirection(lang);
    if (persist) {
      try { localStorage.setItem("hl_lang", lang); } catch (_) {}
    }
    const sel = document.getElementById("hl-lang-select");
    if (sel && sel.value !== lang) sel.value = lang;
    applyNavTranslations(window.__hlIsDriver === true);
  }

  function applyLocale(branding) {
    if (!branding) return;
    if (branding.currency_symbol) currencySymbol = branding.currency_symbol;
    if (branding.currency_code) currencyCode = branding.currency_code;
    if (branding.unit_system) unitSystem = branding.unit_system;
    let userOverride = null;
    try { userOverride = localStorage.getItem("hl_lang"); } catch (_) {}
    const targetLang = userOverride && DICT[userOverride] ? userOverride : (branding.default_language || "en");
    setLanguage(targetLang, false);
  }

  function formatMoney(amount) {
    const num = Number(amount || 0);
    return `${currencySymbol}${num.toFixed(2)}`;
  }

  function weightUnit() {
    return unitSystem === "metric" ? "kg" : "lbs";
  }

  applyDirection(activeLang);

  window.HarborlightI18n = {
    t,
    setLanguage,
    applyLocale,
    applyNavTranslations,
    formatMoney,
    weightUnit,
    getLanguage: () => activeLang,
    getCurrencySymbol: () => currencySymbol,
    getCurrencyCode: () => currencyCode,
    getUnitSystem: () => unitSystem,
    LANGUAGES: [
      { code: "en", label: "English" },
      { code: "es", label: "Español" },
      { code: "fr", label: "Français" },
      { code: "pt", label: "Português" },
      { code: "ar", label: "العربية (RTL)" },
      { code: "zh", label: "中文" },
    ],
  };
})();
