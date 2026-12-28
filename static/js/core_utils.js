/* Harborlight Core Frontend Utilities & Workspace Profiles (Phase 4 Modularization) */
const VIEW_ALIASES={overview:"home",requests:"households",donors:"inventory",people:"volunteers",privacy:"settings"};
const VALID_VIEWS=new Set(["home","households","distribution","inventory","volunteers","reports","contacts","settings","messages","providers"]);
function normalizeView(v){const mapped=VIEW_ALIASES[v]||v;return VALID_VIEWS.has(mapped)?mapped:"home"}
function todayIso(){const d=new Date();return [d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-")}
function todayReadable(){return new Date().toLocaleDateString(undefined,{weekday:"long",year:"numeric",month:"long",day:"numeric"})}
function shortReadableDate(){const d=new Date();return d.toLocaleDateString(undefined,{weekday:"long",month:"short",day:"numeric"})+" · "+d.toLocaleTimeString(undefined,{hour:"numeric",minute:"2-digit"})}
function timeOfDayGreeting(){const h=new Date().getHours();return h<12?"Good morning":h<17?"Good afternoon":"Good evening"}
function isSameDay(ts,iso){if(!ts)return false;return String(ts).slice(0,10)===iso}
function isLargeTextEnabled(){return false}
function applyLargeTextMode(){document.body.classList.remove("elderly-large-text");try{localStorage.removeItem("hl_large_text")}catch(_){}}
function bindLargeTextToggles(){applyLargeTextMode()}
function isInternationalMode(){try{return localStorage.getItem("hl_intl_mode")==="1"}catch(_){return false}}
function setInternationalMode(enabled){try{localStorage.setItem("hl_intl_mode",enabled?"1":"0")}catch(_){}if(!enabled){window.HarborlightI18n?.setLanguage?.("en",true)}}
