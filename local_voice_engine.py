"""100% Local, Zero-Cloud Voice Engine (Ollama Local LLM + Local Faster-Whisper STT).

Designed for offline/power-outage resilience:
- Strictly enforces loopback-only URLs (127.0.0.1 / localhost / ::1) — NEVER calls any cloud LLM or cloud STT.
- Uses local Ollama (default: qwen3:8b) with constrained JSON output validated against WORKFLOW_REGISTRY.
- Uses local faster-whisper (tiny.en / base.en, int8 CPU) for offline microphone transcription with zero raw audio retention.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

DEFAULT_OLLAMA_URL = os.getenv("HARBORLIGHT_LOCAL_LLM_URL", "http://127.0.0.1:11434").strip()
DEFAULT_OLLAMA_MODEL = os.getenv("HARBORLIGHT_LOCAL_LLM_MODEL", "qwen2.5:3b").strip()
LOCAL_LLM_ENABLED = os.getenv("HARBORLIGHT_LOCAL_LLM_ENABLED", "1").strip().lower() not in ("0", "false", "no", "off")
LOCAL_WHISPER_MODEL = os.getenv("HARBORLIGHT_LOCAL_STT_MODEL", "tiny.en").strip()

_ALLOWED_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}

_OLLAMA_CACHE: Dict[str, Any] = {"checked_at": 0.0, "available": False, "model": DEFAULT_OLLAMA_MODEL}
_WHISPER_LOCK = threading.Lock()
_WHISPER_INSTANCE: Any = None
_WHISPER_FAILED: bool = False


def _is_loopback_url(url: str) -> bool:
    """Hard security & offline guarantee: reject any non-loopback host."""
    try:
        parsed = urlparse(url)
        host = (parsed.hostname or "").strip().lower()
        return parsed.scheme in ("http", "https") and host in _ALLOWED_LOOPBACK_HOSTS
    except Exception:
        return False


def is_local_ollama_available(force: bool = False) -> Tuple[bool, str]:
    """Check whether local Ollama is reachable on loopback with a usable model."""
    if not LOCAL_LLM_ENABLED or not _is_loopback_url(DEFAULT_OLLAMA_URL):
        return False, ""
    now = time.monotonic()
    if not force and (now - _OLLAMA_CACHE["checked_at"]) < 20.0:
        return bool(_OLLAMA_CACHE["available"]), str(_OLLAMA_CACHE["model"])
    try:
        with httpx.Client(timeout=1.2) as client:
            r = client.get(f"{DEFAULT_OLLAMA_URL.rstrip('/')}/api/tags")
            if r.status_code == 200:
                models = [str(m.get("name", "")) for m in (r.json().get("models") or []) if m.get("name")]
                chosen = DEFAULT_OLLAMA_MODEL
                if models and chosen not in models:
                    # Match prefix (e.g. "qwen3:8b") or pick first installed local model
                    pref = [m for m in models if m.startswith(chosen.split(":")[0])]
                    chosen = pref[0] if pref else models[0]
                avail = bool(models)
                _OLLAMA_CACHE.update({"checked_at": now, "available": avail, "model": chosen if avail else ""})
                return avail, (chosen if avail else "")
    except Exception:
        pass
    _OLLAMA_CACHE.update({"checked_at": now, "available": False, "model": ""})
    return False, ""


def is_local_stt_available() -> bool:
    """Return True if faster-whisper is installed locally for offline transcription."""
    if _WHISPER_FAILED:
        return False
    try:
        import faster_whisper  # noqa: F401
        return True
    except Exception:
        return False


def get_local_engine_status() -> Dict[str, Any]:
    llm_ok, llm_model = is_local_ollama_available()
    stt_ok = is_local_stt_available()
    return {
        "cloud_calls_blocked": True,
        "offline_capable": True,
        "llm_backend": "ollama_local" if llm_ok else "deterministic_local",
        "llm_available": llm_ok,
        "llm_model": llm_model if llm_ok else "deterministic-nlu",
        "stt_backend": "faster_whisper_local" if stt_ok else "browser_speech_fallback",
        "stt_available": stt_ok,
        "stt_model": LOCAL_WHISPER_MODEL if stt_ok else "",
    }


def _get_whisper_model():
    global _WHISPER_INSTANCE, _WHISPER_FAILED
    if _WHISPER_INSTANCE is not None:
        return _WHISPER_INSTANCE
    with _WHISPER_LOCK:
        if _WHISPER_INSTANCE is not None:
            return _WHISPER_INSTANCE
        try:
            from faster_whisper import WhisperModel
            _WHISPER_INSTANCE = WhisperModel(LOCAL_WHISPER_MODEL, device="cpu", compute_type="int8")
            return _WHISPER_INSTANCE
        except Exception:
            _WHISPER_FAILED = True
            return None


def transcribe_audio_locally(audio_bytes: bytes, content_type: str = "audio/webm", language: str = "en") -> Dict[str, Any]:
    """Transcribe raw audio bytes 100% locally using faster-whisper. Zero cloud calls; temp file deleted immediately."""
    if not audio_bytes:
        return {"ok": False, "transcript": "", "error": "Empty audio payload."}
    model = _get_whisper_model()
    if model is None:
        return {"ok": False, "transcript": "", "error": "Local Whisper STT model is not installed."}

    ext = ".webm"
    ct = (content_type or "").lower()
    if "wav" in ct:
        ext = ".wav"
    elif "ogg" in ct:
        ext = ".ogg"
    elif "mp4" in ct or "m4a" in ct:
        ext = ".m4a"

    lang_code = (language or "en").split("-")[0].lower()
    if lang_code not in ("en", "es"):
        lang_code = "en"

    tmp_path = ""
    try:
        with tempfile.NamedTemporaryFile(suffix=ext, delete=False) as tf:
            tf.write(audio_bytes)
            tmp_path = tf.name
        segments, _info = model.transcribe(
            tmp_path,
            language=lang_code,
            vad_filter=True,
            beam_size=1,
            initial_prompt="Harborlight food pantry: add volunteer, new household, check in family, ZIP code 92314, cans, bags, delivery driver.",
        )
        text = " ".join(str(seg.text or "").strip() for seg in segments).strip()
        return {"ok": True, "transcript": text, "engine": f"faster_whisper:{LOCAL_WHISPER_MODEL}"}
    except Exception as exc:
        return {"ok": False, "transcript": "", "error": f"Local transcription failed: {exc}"}
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def parse_with_local_llm(
    transcript: str,
    workflow_registry: Dict[str, Dict[str, Any]],
    current_view: Optional[str] = None,
    existing_workflow: Optional[str] = None,
    existing_fields: Optional[Dict[str, Any]] = None,
    tenant_context: Optional[Dict[str, Any]] = None,
    timeout_s: float = 15.0,
) -> Optional[Dict[str, Any]]:
    """Use local loopback Ollama model to extract constrained workflow_id + allowlisted fields.
    Returns None if Ollama is unavailable or output fails strict validation (never raises, never calls cloud).
    """
    avail, model_name = is_local_ollama_available()
    if not avail or not model_name or not _is_loopback_url(DEFAULT_OLLAMA_URL):
        return None

    if existing_workflow and existing_workflow in workflow_registry:
        target_wfs = [existing_workflow]
    else:
        # Include ALL finite workflows in WORKFLOW_REGISTRY so the local model knows the complete website
        target_wfs = list(workflow_registry.keys())

    wf_lines = [
        f"{wid}({','.join(workflow_registry[wid].get('required_fields', []))})"
        for wid in target_wfs
    ]

    known_items = (tenant_context or {}).get("inventory_items") or []
    items_hint = (
        "Known inventory items in system (match when close, or keep new item name if not listed): "
        + ", ".join(str(x) for x in known_items[:40]) + ". "
        if known_items else ""
    )

    system_prompt = (
        "You are the Harborlight Food Pantry local voice parser. "
        "Predict the exact workflow_id and extract ONLY spoken facts; never invent missing values. "
        "Website views/directories: home, households, distribution, inventory, volunteers, reports, contacts, settings. "
        "Volunteer positions/roles: Food Distribution Volunteer, Delivery Driver, Warehouse / Inventory Volunteer, Intake Volunteer. "
        + items_hint +
        "ASR & elder-speech normalization rules: "
        "'out'/'at'->'add'; 'chicken'->'check in'; 'in tech'->'intake'; "
        "strip trailing 'to the inventory'/'into stock'/'in the pantry' from food item_name; "
        "in 5-digit ZIP codes convert spoken digits & homophones ('oh'/'zero'->0, 'won'->1, 'to'/'too'->2, 'tree'/'free'->3, 'for'/'fore'->4, 'ate'->8, 'niner'->9) into exact 5-digit strings like '92315' or '02134'; "
        "for household_size: 'just me'/'only me'->1, 'me and my wife/husband'->2, '2 adults and 3 kids'->5, 'size 4'/'household size 4'/'four of us'->4; "
        "for dates: output ISO YYYY-MM-DD when day is given or YYYY-MM when only month+year is given. "
        "Examples: "
        "\"Register Jason Slaughter zip nine two three one five 4 people\" -> {\"workflow_id\":\"new_household\",\"fields\":{\"primary_contact\":\"Jason Slaughter\",\"zip_code\":\"92315\",\"household_size\":4}}; "
        "\"Chicken Elena Martinez 2 bags\" -> {\"workflow_id\":\"returning_checkin\",\"fields\":{\"household_name\":\"Elena Martinez\",\"bag_quantity\":2}}; "
        "\"Add 20 cans of corn to the inventory expires Oct 15 2027\" -> {\"workflow_id\":\"inventory_receive\",\"fields\":{\"quantity\":20,\"unit\":\"cans\",\"item_name\":\"Corn\",\"date_value\":\"2027-10-15\"}}; "
        "\"Delete corn from inventory\" -> {\"workflow_id\":\"delete_inventory_item\",\"fields\":{\"item_name\":\"Corn\"}}; "
        "\"Edit corn to 15 cans\" -> {\"workflow_id\":\"inventory_adjust\",\"fields\":{\"item_name\":\"Corn\",\"target_quantity\":15}}; "
        "\"Received 40 cans of beans from Stater Bros\" -> {\"workflow_id\":\"donation_record\",\"fields\":{\"quantity\":40,\"unit\":\"cans\",\"item_name\":\"beans\",\"donor_name\":\"Stater Bros\"}}; "
        "\"Add volunteer Susan Brooks driver\" -> {\"workflow_id\":\"manage_volunteer\",\"fields\":{\"name\":\"Susan Brooks\",\"role\":\"Delivery Driver\"}}; "
        "\"Spent 85 dollars at Stater Bros\" -> {\"workflow_id\":\"admin_expense\",\"fields\":{\"amount\":85,\"vendor\":\"Stater Bros\"}}. "
        "Return strict JSON {\"workflow_id\":str,\"fields\":{}}. Allowed workflows: " + "; ".join(wf_lines)
    )
    user_msg = f"view={current_view or 'home'}"
    if existing_workflow:
        user_msg += f" wf={existing_workflow} cur={json.dumps(existing_fields or {})} update={transcript}"
    else:
        user_msg += f" text={transcript}"

    payload = {
        "model": model_name,
        "stream": False,
        "keep_alive": "15m",
        "format": "json",
        "options": {"temperature": 0, "num_predict": 120},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_msg},
        ],
    }
    if model_name.lower().startswith("qwen3"):
        payload["think"] = False

    try:
        with httpx.Client(timeout=timeout_s) as client:
            resp = client.post(f"{DEFAULT_OLLAMA_URL.rstrip('/')}/api/chat", json=payload)
            if resp.status_code != 200:
                return None
            content = str(((resp.json().get("message") or {}).get("content")) or "").strip()
            if not content:
                return None
            parsed = json.loads(content)
            if not isinstance(parsed, dict):
                return None
            wf_id = str(parsed.get("workflow_id") or existing_workflow or "").strip()
            if wf_id not in workflow_registry:
                return None
            raw_fields = parsed.get("fields") or {}
            if not isinstance(raw_fields, dict):
                raw_fields = {}
            wf_meta = workflow_registry[wf_id]
            allowed = set(wf_meta.get("required_fields", [])) | set(wf_meta.get("optional_fields", []))
            int_fields = {"household_size", "individuals_served", "bag_quantity", "prepared_qty", "capacity"}
            float_fields = {"quantity", "amount", "monthly_budget", "delta", "reorder_at"}
            word_nums = {
                "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
                "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
            }
            placeholder_vals = {"none", "null", "n/a", "na", "unknown", "missing", ""}
            clean_fields: Dict[str, Any] = {}
            for k, v in raw_fields.items():
                if k not in allowed or v in (None, "", []):
                    continue
                if isinstance(v, str):
                    vs = v.strip()
                    vl = vs.lower()
                    if vl in placeholder_vals or vl == k.lower() or vl == k.replace("_", " ").lower():
                        continue
                    if k in int_fields:
                        if vl in word_nums:
                            v = word_nums[vl]
                        elif vs.isdigit():
                            v = int(vs)
                        else:
                            continue
                    elif k in float_fields:
                        if vl in word_nums:
                            v = float(word_nums[vl])
                        else:
                            try:
                                v = float(vs.replace("$", "").replace(",", ""))
                            except ValueError:
                                continue
                    else:
                        v = vs
                clean_fields[k] = v
            return {"workflow_id": wf_id, "fields": clean_fields, "model": model_name}
    except Exception:
        return None
