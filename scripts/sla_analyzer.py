#!/usr/bin/env python3
"""
SLA, CSKH Performance & Clinical Demand Analyzer for PK 4women Clinic (Pancake Multi-Page).

Core guarantees:
1. Exact working-hours SLA calculation across 3 shifts:
   - Ca Sáng:  08:00 – 12:00
   - Ca Chiều: 13:00 – 17:00
   - Ca Tối:   18:00 – 22:00
   Breaks (12:00–13:00, 17:00–18:00, 22:00–08:00) are paused automatically.
2. Clinical intelligence from conversation transcripts & tags:
   - Phân tách nhu cầu đặt lịch: Khám mới (Lần đầu) vs Tái khám (Đã từng khám)
   - Thống kê Dịch vụ / Bệnh lý quan tâm (Phụ khoa, Thai sản, Nội tiết, Hiếm muộn, Xét nghiệm/Tầm soát...)
   - Lọc nhu cầu đặt lịch theo Bác sĩ (BS. Phan Chí Thành, BS. Hằng, BS. Thiệp, BS. Nam, BS. Quyết, BS. Dũng...)
3. Single Source of Truth aggregation: KPI totals == sum(Pages) == sum(Hourly) == sum(Table).
4. Automatic Hotspot Detection (KHẨN / LƯU Ý / THEO DÕI) + PII masking for medical privacy.
"""

from __future__ import annotations

import hashlib
import re
import statistics
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from pancake_client import parse_utc_iso


PHONE_REGEX = re.compile(r"(?<!\d)((?:\+?84|0)\d{2,3}[\s.\-]?\d{3}[\s.\-]?\d{3,4})(?!\d)")
HTML_TAG_REGEX = re.compile(r"<[^>]+>")


def parse_hhmm(hhmm: str) -> time:
    h, m = hhmm.strip().split(":")
    return time(int(h), int(m))


def strip_html(text: str) -> str:
    if not text:
        return ""
    cleaned = HTML_TAG_REGEX.sub(" ", text)
    return re.sub(r"\s+", " ", cleaned).strip()


def mask_phone_numbers(text: str) -> str:
    def _repl(match: re.Match) -> str:
        digits = re.sub(r"\D", "", match.group(1))
        if len(digits) >= 7:
            return f"{digits[:3]}****{digits[-3:]}"
        return "***"

    return PHONE_REGEX.sub(_repl, text)


def anonymize_customer_name(name: str, conv_id: str, enabled: bool = True) -> str:
    raw = (name or "").strip()
    short_code = hashlib.md5(str(conv_id).encode("utf-8")).hexdigest()[:4].upper()
    if not enabled:
        return raw or f"KH #{short_code}"
    if not raw:
        return f"KH #{short_code}"
    parts = [p for p in re.split(r"\s+", raw) if p]
    initials = ".".join(p[0].upper() for p in parts[:3])
    return f"KH {initials}. (#{short_code})"


def working_seconds_between(
    start_local: datetime,
    end_local: datetime,
    shifts: List[Dict[str, str]],
) -> float:
    """
    Compute exact elapsed seconds strictly inside configured working shifts.
    Handles lunch break (12–13h), dinner break (17–18h), and overnight (22–08h).
    """
    if end_local <= start_local:
        return 0.0

    tz = start_local.tzinfo
    total_sec = 0.0
    cur_date = start_local.date()
    last_date = end_local.date()
    parsed_shifts = [(parse_hhmm(s["start"]), parse_hhmm(s["end"])) for s in shifts]

    while cur_date <= last_date:
        for s_start, s_end in parsed_shifts:
            win_start = datetime.combine(cur_date, s_start, tzinfo=tz)
            win_end = datetime.combine(cur_date, s_end, tzinfo=tz)
            ov_start = max(start_local, win_start)
            ov_end = min(end_local, win_end)
            if ov_end > ov_start:
                total_sec += (ov_end - ov_start).total_seconds()
        cur_date += timedelta(days=1)

    return total_sec


def classify_shift(dt_local: datetime, shifts: List[Dict[str, str]]) -> Tuple[str, str]:
    t = dt_local.time()
    for s in shifts:
        s_start = parse_hhmm(s["start"])
        s_end = parse_hhmm(s["end"])
        if s_start <= t < s_end:
            return s["id"], s["name"]
    return "ngoai_gio", "Ngoài giờ"


def next_working_shift_for(
    dt_local: datetime, shifts: List[Dict[str, str]]
) -> Tuple[str, str]:
    sid, sname = classify_shift(dt_local, shifts)
    if sid != "ngoai_gio":
        return sid, sname
    t = dt_local.time()
    for s in shifts:
        if t < parse_hhmm(s["start"]):
            return s["id"], s["name"]
    return shifts[0]["id"], shifts[0]["name"]


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None:
        return "—"
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{sec}s"
    if sec < 3600:
        mins = sec / 60.0
        return f"{mins:.1f}p".replace(".", ",")
    hrs = sec // 3600
    rem_mins = (sec % 3600) // 60
    return f"{hrs}g{rem_mins:02d}p"


ZALO_SYSTEM_MARKERS = (
    "hãy gửi lời chúc tốt đẹp",
    "đã trở thành bạn bè",
    "đã đồng ý kết bạn",
    "bạn đã gửi lời mời kết bạn",
    "bạn vừa gửi lời mời kết bạn",
    "bạn nhận được lời mời kết bạn",
    "bạn vừa kết bạn với",
    "đã chấp nhận lời mời kết bạn",
    "hiện giờ các bạn đã có thể gọi điện và nhắn tin",
)

CLOSING_ACK_EXACT = {
    "ok", "oki", "okii", "okie", "ukie", "uk", "oke", "ok ạ", "ok em", "ok e", "ok bs", "ok b",
    "ukie b", "okie em", "ok chị", "ok c", "uh", "uh e", "uh em", "ừ", "ừ em", "ừ e",
    "dạ", "dạ ạ", "da", "da a", "vâng", "vâng ạ", "vang", "vang a", "vâng a", "dạ vâng",
    "dạ vâng ạ", "vâng bs", "vâng em", "vâng ạ cảm ơn", "cảm ơn", "cám ơn", "cam on", "thanks",
    "thank", "tks", "tk", "em cảm ơn", "em cám ơn", "chị cảm ơn", "c cám ơn", "c cảm ơn",
    "mình cảm ơn", "cảm ơn bs", "cảm ơn bác sĩ", "cảm ơn em", "cảm ơn e", "cảm ơn ạ",
    "cám ơn ạ", "cám ơn em", "cám ơn bs", "rồi ạ", "được rồi ạ", "đã nhận", "đã nhận ạ",
    "👍", "❤", "❤️", "🙏", "👌", "😊", "🥰", "💐", ".",
}

CLOSING_ACK_PHRASES = (
    "cảm ơn", "cám ơn", "cam on", "thank", "tks", "dạ vâng", "vâng ạ", "vâng a", "vang a",
    "ok ạ", "ok em", "ok e", "ok nhé", "ok nha", "ok chị", "oke", "oki", "okii", "ukie",
    "okie", "rồi ạ", "dạ rồi",
)


def _is_system_noise_message(raw_text: str) -> bool:
    low = (raw_text or "").strip().lower()
    if not low:
        return True
    if "sinh nhật của" in low and "lời chúc" in low:
        return True
    return any(m in low for m in ZALO_SYSTEM_MARKERS)


def _is_closing_acknowledgment(text: str) -> bool:
    """Return True if a short trailing customer message is purely a polite closing/thanks."""
    cleaned = re.sub(r"[^\w\sà-ỹđ❤👍🙏👌😊🥰]", " ", (text or "").lower())
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return True
    if "?" in (text or ""):
        return False
    if cleaned in CLOSING_ACK_EXACT:
        return True
    if len(cleaned) <= 38 and any(p in cleaned for p in CLOSING_ACK_PHRASES):
        # Ensure it's not also asking a new question or giving a symptom/date
        question_cues = ("hỏi", "mấy giờ", "bao nhiêu", "đặt", "khám", "thuốc", "đau", "máu", "khi nào", "không ạ", "ko ạ", "được không", "địa chỉ")
        if not any(q in cleaned for q in question_cues):
            return True
    return False


def _is_page_or_staff_message(msg: Dict[str, Any], page_id: str) -> bool:
    sender = msg.get("from") or {}
    if isinstance(sender, dict):
        if sender.get("admin_id") or sender.get("admin_name"):
            return True
        from_id = str(sender.get("id") or "")
        if from_id and from_id == str(page_id):
            return True
    if msg.get("is_page") is True or msg.get("sender_role") == "staff":
        return True
    return False


def _is_automated_message(msg: Dict[str, Any], auto_markers: List[str]) -> bool:
    if msg.get("is_automated") is True or msg.get("ai_generated") is True:
        return True
    sender = msg.get("from") or {}
    if isinstance(sender, dict):
        if sender.get("is_automated") is True or sender.get("ai_generated") is True:
            return True
    text = strip_html(str(msg.get("original_message") or msg.get("message") or "")).lower()
    for marker in auto_markers:
        if marker and marker.lower() in text:
            return True
    return False


def _extract_staff_name(
    msg: Dict[str, Any],
    conv: Dict[str, Any],
    users_by_id: Dict[str, str],
) -> str:
    sender = msg.get("from") or {}
    if isinstance(sender, dict):
        if sender.get("admin_name"):
            return str(sender["admin_name"]).strip()
        aid = str(sender.get("admin_id") or "")
        if aid and aid in users_by_id:
            return users_by_id[aid].strip()
    if msg.get("staff_name"):
        return str(msg["staff_name"]).strip()
    assigns = conv.get("current_assign_users") or []
    if isinstance(assigns, list) and assigns:
        first = assigns[0]
        if isinstance(first, dict):
            return str(first.get("name") or users_by_id.get(str(first.get("id") or ""), "")).strip() or "Chưa gán NV"
    last_by = conv.get("last_sent_by") or {}
    if isinstance(last_by, dict) and last_by.get("admin_name"):
        return str(last_by["admin_name"]).strip()
    return "Chưa gán NV"


def _extract_tags(conv: Dict[str, Any], tags_by_id: Dict[str, str]) -> List[str]:
    raw_tags = conv.get("tags") or []
    out: List[str] = []
    for item in raw_tags:
        if item is None:
            continue
        if isinstance(item, dict):
            name = str(item.get("text") or item.get("name") or "").strip()
            if not name and item.get("id") is not None:
                name = tags_by_id.get(str(item["id"]), "")
            if name:
                out.append(name)
        elif isinstance(item, (str, int)):
            name = tags_by_id.get(str(item), str(item)).strip()
            if name:
                out.append(name)
    return list(dict.fromkeys(out))


def _detect_doctor(
    joined_all: str,
    lower_tags: set,
    doctors_cfg: List[Dict[str, Any]],
) -> Tuple[str, str]:
    """Match requested/assigned doctor from transcript + tags."""
    tag_text = " ".join(lower_tags)
    combined = f"{joined_all} {tag_text}"
    for doc in doctors_cfg:
        for alias in doc.get("aliases") or []:
            if alias and alias.lower() in combined:
                return str(doc["id"]), str(doc["name"])
    return "chua_chi_dinh", "Chưa chỉ định BS"


def _detect_services(
    joined_all: str,
    lower_tags: set,
    services_cfg: List[Dict[str, Any]],
) -> List[Dict[str, str]]:
    """Multi-label detection of clinical services / pathologies discussed in the thread."""
    combined = f"{joined_all} {' '.join(lower_tags)}"
    matched: List[Dict[str, str]] = []
    fallback = {"id": "khac", "name": "Hậu mãi / Tư vấn khác"}

    for cat in services_cfg:
        kws = [k.lower() for k in (cat.get("keywords") or []) if k]
        if not kws:
            fallback = {"id": str(cat["id"]), "name": str(cat["name"])}
            continue
        if any(kw in combined for kw in kws):
            matched.append({"id": str(cat["id"]), "name": str(cat["name"])})

    if not matched:
        matched.append(fallback)
    return matched


def _classify_visit_type(
    has_booking_intent: bool,
    joined_all: str,
    lower_tags: set,
    conv: Dict[str, Any],
    returning_kws: List[str],
    returning_tags: set,
    first_tags: set,
    prior_visit_evidence: bool = False,
) -> Tuple[str, str]:
    """
    Classify booking demand into:
    - ('tai_kham', 'Tái khám')
    - ('kham_moi', 'Khám mới (Lần đầu)')
    - ('tai_kham_tu_van', 'Hậu mãi / Khách cũ')
    - ('tu_van', 'Tư vấn chung')
    """
    is_returning_signal = (
        prior_visit_evidence
        or bool(lower_tags & returning_tags)
        or any(kw in joined_all for kw in returning_kws)
        or conv.get("is_returning") is True
    )

    if not has_booking_intent:
        if is_returning_signal:
            return "tai_kham_tu_van", "Hậu mãi / Khách cũ"
        return "tu_van", "Tư vấn chung"

    if is_returning_signal and not (lower_tags & first_tags):
        return "tai_kham", "Tái khám"
    return "kham_moi", "Khám mới (Lần đầu)"


def analyze_dataset(
    raw_pages: List[Dict[str, Any]],
    config: Dict[str, Any],
    report_date: date,
    cutoff_local: Optional[datetime] = None,
    is_demo: bool = False,
) -> Dict[str, Any]:
    tz_name = config.get("timezone", "Asia/Ho_Chi_Minh")
    tz = ZoneInfo(tz_name)
    shifts = config.get("working_shifts", [])
    sla_cfg = config.get("sla", {})
    kw_cfg = config.get("keywords", {})
    tag_cfg = config.get("tags", {})
    doctors_cfg = config.get("doctors", [])
    services_cfg = config.get("service_categories", [])

    fast_sec = float(sla_cfg.get("fast_minutes", 2)) * 60.0
    target_sec = float(sla_cfg.get("target_minutes", 5)) * 60.0
    severe_sec = float(sla_cfg.get("severe_minutes", 15)) * 60.0
    unreplied_urgent_sec = float(sla_cfg.get("unreplied_urgent_minutes", 5)) * 60.0
    exclude_auto = bool(sla_cfg.get("exclude_auto_replies", True))
    anonymize_pii = bool(sla_cfg.get("anonymize_customer_pii", True))

    day_start = datetime.combine(report_date, time(0, 0, 0), tzinfo=tz)
    day_end = datetime.combine(report_date, time(23, 59, 59), tzinfo=tz)
    if cutoff_local is None:
        cutoff_local = datetime.combine(report_date, time(22, 0, 0), tzinfo=tz)
    elif cutoff_local.tzinfo is None:
        cutoff_local = cutoff_local.replace(tzinfo=tz)

    auto_markers = kw_cfg.get("auto_reply_markers", [])
    intent_kws = [k.lower() for k in kw_cfg.get("booking_intent", [])]
    confirm_kws = [k.lower() for k in kw_cfg.get("booking_confirmed", [])]
    returning_kws = [k.lower() for k in kw_cfg.get("returning_visit", [])]
    urgent_kws = [k.lower() for k in kw_cfg.get("urgent_hotspot", [])]

    confirm_tags = {t.lower() for t in tag_cfg.get("booking_confirmed", [])}
    intent_tags = {t.lower() for t in tag_cfg.get("booking_intent", [])}
    returning_tags = {t.lower() for t in tag_cfg.get("returning_visit", [])}
    first_tags = {t.lower() for t in tag_cfg.get("first_visit", [])}
    complaint_tags = {t.lower() for t in tag_cfg.get("complaint", [])}

    # Hourly buckets (00..23)
    hourly = [
        {"hour": h, "label": f"{h:02d}h", "customer_msgs": 0, "staff_msgs": 0, "auto_msgs": 0, "total_msgs": 0, "in_shift": False}
        for h in range(24)
    ]
    for h in range(24):
        probe = datetime.combine(report_date, time(h, 30), tzinfo=tz)
        sid, _ = classify_shift(probe, shifts)
        hourly[h]["in_shift"] = sid != "ngoai_gio"

    page_summaries: List[Dict[str, Any]] = []
    staff_stats: Dict[str, Dict[str, Any]] = {}
    shift_stats: Dict[str, Dict[str, Any]] = {
        s["id"]: {
            "id": s["id"],
            "name": s["name"],
            "window": f"{s['start']} – {s['end']}",
            "customer_turns": 0,
            "replied_turns": 0,
            "unreplied_turns": 0,
            "within_fast": 0,
            "within_sla": 0,
            "slow_5_15": 0,
            "severe_over_15": 0,
            "response_secs": [],
            "customer_msgs": 0,
            "staff_msgs": 0,
        }
        for s in shifts
    }
    shift_stats["ngoai_gio"] = {
        "id": "ngoai_gio",
        "name": "Ngoài giờ",
        "window": "12–13h • 17–18h • 22–08h",
        "customer_turns": 0,
        "replied_turns": 0,
        "unreplied_turns": 0,
        "within_fast": 0,
        "within_sla": 0,
        "slow_5_15": 0,
        "severe_over_15": 0,
        "response_secs": [],
        "customer_msgs": 0,
        "staff_msgs": 0,
    }

    # Clinical aggregators: Services / Pathologies & Doctors
    service_stats: Dict[str, Dict[str, Any]] = {
        str(cat["id"]): {
            "id": str(cat["id"]),
            "name": str(cat["name"]),
            "total_convs": 0,
            "booking_intent": 0,
            "kham_moi": 0,
            "tai_kham": 0,
            "booking_confirmed": 0,
        }
        for cat in services_cfg
    }
    if "khac" not in service_stats:
        service_stats["khac"] = {
            "id": "khac",
            "name": "Hậu mãi / Tư vấn khác",
            "total_convs": 0,
            "booking_intent": 0,
            "kham_moi": 0,
            "tai_kham": 0,
            "booking_confirmed": 0,
        }

    doctor_stats: Dict[str, Dict[str, Any]] = {
        str(d["id"]): {
            "id": str(d["id"]),
            "name": str(d["name"]),
            "total_intent": 0,
            "kham_moi": 0,
            "tai_kham": 0,
            "booking_confirmed": 0,
            "pending": 0,
        }
        for d in doctors_cfg
    }
    doctor_stats["chua_chi_dinh"] = {
        "id": "chua_chi_dinh",
        "name": "Chưa chỉ định BS",
        "total_intent": 0,
        "kham_moi": 0,
        "tai_kham": 0,
        "booking_confirmed": 0,
        "pending": 0,
    }

    all_conversations: List[Dict[str, Any]] = []
    all_turns: List[Dict[str, Any]] = []
    hotspots: List[Dict[str, Any]] = []
    tag_counter: Dict[str, int] = {}

    def _ensure_staff(name: str) -> Dict[str, Any]:
        key = name or "Chưa gán NV"
        if key not in staff_stats:
            staff_stats[key] = {
                "name": key,
                "conversations": set(),
                "pages": set(),
                "total_turns": 0,
                "replied_turns": 0,
                "unreplied_turns": 0,
                "within_fast": 0,
                "within_sla": 0,
                "slow_5_15": 0,
                "severe_over_15": 0,
                "staff_msgs": 0,
                "response_secs": [],
                "bookings_confirmed": 0,
                "hotspots_count": 0,
                "by_shift": {
                    s["id"]: {"turns": 0, "within_sla": 0, "response_secs": []}
                    for s in shifts
                },
            }
        return staff_stats[key]

    for page in raw_pages:
        page_id = str(page["page_id"])
        page_label = str(page.get("label") or page.get("name") or page_id)
        platform = str(page.get("platform") or "facebook").lower()

        users_by_id = {
            str(u.get("id")): str(u.get("name") or u.get("id"))
            for u in (page.get("users") or [])
            if u.get("id") is not None
        }
        tags_by_id = {
            str(t.get("id")): str(t.get("text") or t.get("name") or t.get("id"))
            for t in (page.get("tags") or [])
            if t.get("id") is not None
        }

        p_convs = 0
        p_cust_msgs = 0
        p_staff_msgs = 0
        p_auto_msgs = 0
        p_turns = 0
        p_within_sla = 0
        p_slow = 0
        p_severe = 0
        p_unreplied = 0
        p_intent = 0
        p_booked = 0
        p_kham_moi = 0
        p_tai_kham = 0
        p_hotspots = 0
        p_resp_secs: List[float] = []

        for conv in page.get("conversations") or []:
            cid = str(conv.get("id") or "")
            conv_type = str(conv.get("type") or "INBOX").upper()
            raw_customer_name = str(
                conv.get("customer_name")
                or (conv.get("from") or {}).get("name")
                or ((conv.get("customers") or [{}])[0].get("name") if conv.get("customers") else "")
                or ""
            )
            # Skip internal Zalo group chats (e.g. pzl_g_* groups, CSKH dr4women, lab partner groups "[...]")
            is_zalo_group = (
                cid.startswith("pzl_g_")
                or bool((conv.get("last_sent_by") or {}).get("is_group"))
                or raw_customer_name.strip().startswith("[")
            )
            if is_zalo_group and "zalo" in platform:
                continue
            display_customer = anonymize_customer_name(raw_customer_name, cid, anonymize_pii)
            conv_tags = _extract_tags(conv, tags_by_id)

            day_msgs: List[Dict[str, Any]] = []
            prior_visit_evidence = False
            for m in conv.get("messages") or []:
                dt_utc = parse_utc_iso(m.get("inserted_at"))
                if not dt_utc:
                    continue
                dt_local = dt_utc.astimezone(tz)
                raw_text = strip_html(
                    str(m.get("original_message") or m.get("message") or "")
                )
                if dt_local < day_start:
                    low_prior = raw_text.lower()
                    if any(kw in low_prior for kw in confirm_kws) or "stt khám" in low_prior or "đơn thuốc" in low_prior:
                        prior_visit_evidence = True
                    continue
                if dt_local > day_end:
                    continue
                if _is_system_noise_message(raw_text) and not m.get("attachments"):
                    continue
                is_staff = _is_page_or_staff_message(m, page_id)
                is_auto = is_staff and _is_automated_message(m, auto_markers)
                if not raw_text and m.get("attachments"):
                    raw_text = "[Đính kèm hình ảnh / tệp]"
                if not raw_text:
                    continue
                safe_text = mask_phone_numbers(raw_text) if anonymize_pii else raw_text
                staff_name = _extract_staff_name(m, conv, users_by_id) if (is_staff and not is_auto) else ""
                day_msgs.append(
                    {
                        "dt_local": dt_local,
                        "is_staff": is_staff,
                        "is_auto": is_auto,
                        "text": safe_text,
                        "text_lower": raw_text.lower(),
                        "staff_name": staff_name,
                    }
                )

            if not day_msgs:
                continue

            day_msgs.sort(key=lambda x: x["dt_local"])
            p_convs += 1

            for tname in conv_tags:
                tag_counter[tname] = tag_counter.get(tname, 0) + 1

            conv_cust_msgs = 0
            conv_staff_msgs = 0
            conv_auto_msgs = 0
            conv_cust_texts: List[str] = []
            conv_staff_texts: List[str] = []
            staff_involved: List[str] = []

            for dm in day_msgs:
                h_idx = dm["dt_local"].hour
                s_id, _ = classify_shift(dm["dt_local"], shifts)
                if dm["is_staff"]:
                    if dm["is_auto"]:
                        conv_auto_msgs += 1
                        p_auto_msgs += 1
                        hourly[h_idx]["auto_msgs"] += 1
                    else:
                        conv_staff_msgs += 1
                        p_staff_msgs += 1
                        hourly[h_idx]["staff_msgs"] += 1
                        shift_stats[s_id]["staff_msgs"] += 1
                        conv_staff_texts.append(dm["text_lower"])
                        if dm["staff_name"]:
                            staff_involved.append(dm["staff_name"])
                            _ensure_staff(dm["staff_name"])["staff_msgs"] += 1
                else:
                    conv_cust_msgs += 1
                    p_cust_msgs += 1
                    hourly[h_idx]["customer_msgs"] += 1
                    shift_stats[s_id]["customer_msgs"] += 1
                    conv_cust_texts.append(dm["text_lower"])
                hourly[h_idx]["total_msgs"] += 1

            assigned_staff = "Chưa gán NV"
            if staff_involved:
                assigned_staff = max(set(staff_involved), key=staff_involved.count)
            else:
                assigns = conv.get("current_assign_users") or []
                if isinstance(assigns, list) and assigns:
                    first = assigns[0]
                    if isinstance(first, dict):
                        assigned_staff = (
                            str(first.get("name") or users_by_id.get(str(first.get("id") or ""), "")).strip()
                            or "Chưa gán NV"
                        )

            # Clinical classification first so trivial comments can be excluded cleanly from unreplied SLA
            joined_cust = " ".join(conv_cust_texts)
            joined_staff = " ".join(conv_staff_texts)
            joined_all = f"{joined_cust} {joined_staff}"
            lower_tags = {t.lower() for t in conv_tags}

            # Verify same-day booking confirmation (transcript confirmation text OR booking tag added today)
            tag_booked_today = False
            tag_histories = conv.get("tag_histories") or []
            if isinstance(tag_histories, list) and tag_histories:
                for th in tag_histories:
                    if not isinstance(th, dict):
                        continue
                    th_dt = parse_utc_iso(th.get("inserted_at") or th.get("created_at") or th.get("updated_at"))
                    if not th_dt:
                        continue
                    th_local = th_dt.astimezone(tz)
                    if day_start <= th_local <= day_end:
                        payload = th.get("payload") or th
                        ttext = str(
                            payload.get("tag_text")
                            or payload.get("text")
                            or tags_by_id.get(str(payload.get("tag_id") or ""), "")
                        ).strip().lower()
                        action = str(payload.get("action") or "add").lower()
                        if ttext in confirm_tags and "remove" not in action and "delete" not in action:
                            tag_booked_today = True
            elif is_demo and bool(lower_tags & confirm_tags):
                tag_booked_today = True

            has_confirmed_booking = (
                any(kw in joined_staff for kw in confirm_kws)
                or tag_booked_today
                or (bool(lower_tags & confirm_tags) and not prior_visit_evidence and conv_staff_msgs > 0 and not tag_histories)
            )
            has_booking_intent = (
                has_confirmed_booking
                or bool(lower_tags & intent_tags)
                or any(kw in joined_cust for kw in intent_kws)
            )
            has_urgent_signal = bool(lower_tags & complaint_tags) or any(
                kw in joined_cust for kw in urgent_kws
            )

            # Segment customer turns & compute working-hours SLA
            conv_turns: List[Dict[str, Any]] = []
            pending_cust_start: Optional[datetime] = None
            pending_cust_snippets: List[str] = []

            for dm in day_msgs:
                if not dm["is_staff"]:
                    if pending_cust_start is None:
                        pending_cust_start = dm["dt_local"]
                        pending_cust_snippets = [dm["text"]]
                    else:
                        pending_cust_snippets.append(dm["text"])
                else:
                    if dm["is_auto"] and exclude_auto:
                        continue
                    if pending_cust_start is not None:
                        reply_dt = dm["dt_local"]
                        eff_sec = working_seconds_between(pending_cust_start, reply_dt, shifts)
                        raw_sec = max(0.0, (reply_dt - pending_cust_start).total_seconds())
                        turn_shift_id, turn_shift_name = classify_shift(pending_cust_start, shifts)
                        owner_shift_id, owner_shift_name = next_working_shift_for(pending_cust_start, shifts)
                        responder = dm["staff_name"] or assigned_staff
                        status = (
                            "fast"
                            if eff_sec <= fast_sec
                            else "ok"
                            if eff_sec <= target_sec
                            else "slow"
                            if eff_sec <= severe_sec
                            else "severe"
                        )
                        conv_turns.append(
                            {
                                "conv_id": cid,
                                "page_id": page_id,
                                "page_label": page_label,
                                "customer": display_customer,
                                "customer_at": pending_cust_start,
                                "reply_at": reply_dt,
                                "eff_sec": eff_sec,
                                "raw_sec": raw_sec,
                                "replied": True,
                                "status": status,
                                "shift_id": turn_shift_id,
                                "shift_name": turn_shift_name,
                                "owner_shift_id": owner_shift_id,
                                "owner_shift_name": owner_shift_name,
                                "staff": responder,
                                "customer_snippet": " | ".join(s for s in pending_cust_snippets if s)[:220],
                                "reply_snippet": dm["text"][:180],
                            }
                        )
                        pending_cust_start = None
                        pending_cust_snippets = []

            if pending_cust_start is not None:
                trailing_is_closing = all(_is_closing_acknowledgment(sn) for sn in pending_cust_snippets)
                trailing_is_casual_comment = (
                    conv_type != "INBOX" and not has_booking_intent and not has_urgent_signal
                )
                if not trailing_is_closing and not trailing_is_casual_comment:
                    wait_eff_sec = working_seconds_between(pending_cust_start, cutoff_local, shifts)
                    wait_raw_sec = max(0.0, (cutoff_local - pending_cust_start).total_seconds())
                    turn_shift_id, turn_shift_name = classify_shift(pending_cust_start, shifts)
                    owner_shift_id, owner_shift_name = next_working_shift_for(pending_cust_start, shifts)
                    conv_turns.append(
                        {
                            "conv_id": cid,
                            "page_id": page_id,
                            "page_label": page_label,
                            "customer": display_customer,
                            "customer_at": pending_cust_start,
                            "reply_at": None,
                            "eff_sec": wait_eff_sec,
                            "raw_sec": wait_raw_sec,
                            "replied": False,
                            "status": "unreplied",
                            "shift_id": turn_shift_id,
                            "shift_name": turn_shift_name,
                            "owner_shift_id": owner_shift_id,
                            "owner_shift_name": owner_shift_name,
                            "staff": assigned_staff,
                            "customer_snippet": " | ".join(s for s in pending_cust_snippets if s)[:220],
                            "reply_snippet": "",
                        }
                    )

            visit_type_id, visit_type_label = _classify_visit_type(
                has_booking_intent=has_booking_intent,
                joined_all=joined_all,
                lower_tags=lower_tags,
                conv=conv,
                returning_kws=returning_kws,
                returning_tags=returning_tags,
                first_tags=first_tags,
                prior_visit_evidence=prior_visit_evidence,
            )
            matched_services = _detect_services(joined_all, lower_tags, services_cfg)
            doctor_id, doctor_name = _detect_doctor(joined_all, lower_tags, doctors_cfg)

            if has_booking_intent:
                p_intent += 1
                if visit_type_id == "kham_moi":
                    p_kham_moi += 1
                elif visit_type_id == "tai_kham":
                    p_tai_kham += 1

                # Roll up doctor demand
                drec = doctor_stats.setdefault(
                    doctor_id,
                    {"id": doctor_id, "name": doctor_name, "total_intent": 0, "kham_moi": 0, "tai_kham": 0, "booking_confirmed": 0, "pending": 0},
                )
                drec["total_intent"] += 1
                if visit_type_id == "kham_moi":
                    drec["kham_moi"] += 1
                elif visit_type_id == "tai_kham":
                    drec["tai_kham"] += 1
                if has_confirmed_booking:
                    drec["booking_confirmed"] += 1
                else:
                    drec["pending"] += 1

            if has_confirmed_booking:
                p_booked += 1

            # Roll up services/pathologies (for ALL conversations)
            for svc in matched_services:
                srec = service_stats.setdefault(
                    svc["id"],
                    {"id": svc["id"], "name": svc["name"], "total_convs": 0, "booking_intent": 0, "kham_moi": 0, "tai_kham": 0, "booking_confirmed": 0},
                )
                srec["total_convs"] += 1
                if has_booking_intent:
                    srec["booking_intent"] += 1
                    if visit_type_id == "kham_moi":
                        srec["kham_moi"] += 1
                    elif visit_type_id == "tai_kham":
                        srec["tai_kham"] += 1
                if has_confirmed_booking:
                    srec["booking_confirmed"] += 1

            # Roll up turn metrics
            first_turn = conv_turns[0] if conv_turns else None
            worst_turn = None
            has_unreplied_turn = False
            for tr in conv_turns:
                all_turns.append(tr)
                p_turns += 1
                st_rec = _ensure_staff(tr["staff"])
                st_rec["conversations"].add(cid)
                st_rec["pages"].add(page_label)
                st_rec["total_turns"] += 1

                sh_rec = shift_stats[tr["shift_id"]]
                sh_rec["customer_turns"] += 1

                owner_sh_id = tr["owner_shift_id"]
                if owner_sh_id in st_rec["by_shift"]:
                    st_rec["by_shift"][owner_sh_id]["turns"] += 1

                if tr["replied"]:
                    p_resp_secs.append(tr["eff_sec"])
                    st_rec["replied_turns"] += 1
                    st_rec["response_secs"].append(tr["eff_sec"])
                    sh_rec["replied_turns"] += 1
                    sh_rec["response_secs"].append(tr["eff_sec"])
                    if owner_sh_id in st_rec["by_shift"]:
                        st_rec["by_shift"][owner_sh_id]["response_secs"].append(tr["eff_sec"])
                    if tr["eff_sec"] <= fast_sec:
                        st_rec["within_fast"] += 1
                        sh_rec["within_fast"] += 1
                    if tr["eff_sec"] <= target_sec:
                        p_within_sla += 1
                        st_rec["within_sla"] += 1
                        sh_rec["within_sla"] += 1
                        if owner_sh_id in st_rec["by_shift"]:
                            st_rec["by_shift"][owner_sh_id]["within_sla"] += 1
                    elif tr["eff_sec"] <= severe_sec:
                        p_slow += 1
                        st_rec["slow_5_15"] += 1
                        sh_rec["slow_5_15"] += 1
                    else:
                        p_severe += 1
                        st_rec["severe_over_15"] += 1
                        sh_rec["severe_over_15"] += 1
                else:
                    has_unreplied_turn = True
                    p_unreplied += 1
                    st_rec["unreplied_turns"] += 1
                    sh_rec["unreplied_turns"] += 1

                if worst_turn is None or (
                    (not tr["replied"] and worst_turn["replied"])
                    or (tr["replied"] == worst_turn["replied"] and tr["eff_sec"] > worst_turn["eff_sec"])
                ):
                    worst_turn = tr

            if has_confirmed_booking and assigned_staff != "Chưa gán NV":
                _ensure_staff(assigned_staff)["bookings_confirmed"] += 1

            if not conv_turns:
                conv_sla_status = "outbound"
                conv_sla_label = "Page chủ động"
            elif has_unreplied_turn and worst_turn and worst_turn["eff_sec"] >= unreplied_urgent_sec:
                conv_sla_status = "unreplied"
                conv_sla_label = f"Chưa reply ({format_duration(worst_turn['eff_sec'])})"
            elif worst_turn and worst_turn["eff_sec"] > severe_sec:
                conv_sla_status = "severe"
                conv_sla_label = f"Vi phạm >15p ({format_duration(worst_turn['eff_sec'])})"
            elif worst_turn and worst_turn["eff_sec"] > target_sec:
                conv_sla_status = "slow"
                conv_sla_label = f"Chậm 5–15p ({format_duration(worst_turn['eff_sec'])})"
            else:
                conv_sla_status = "ok"
                conv_sla_label = f"Đạt ≤5p ({format_duration(first_turn['eff_sec'] if first_turn else 0)})"

            # Hotspot detection
            ignore_cmt_tags = {t.lower() for t in tag_cfg.get("ignore_comment_hotspot", [])}
            is_trivial_comment = (
                conv_type == "COMMENT"
                and (bool(lower_tags & ignore_cmt_tags) or (not has_booking_intent and not has_urgent_signal))
            )
            hotspot_level = None
            hotspot_reason = ""
            hotspot_action = ""

            if has_unreplied_turn and worst_turn and worst_turn["eff_sec"] >= unreplied_urgent_sec and not is_trivial_comment:
                hotspot_level = "KHẨN"
                reason_parts = [f"Khách nhắn lúc {worst_turn['customer_at'].strftime('%H:%M')} ({worst_turn['shift_name']}) chưa có NV phản hồi ({format_duration(worst_turn['eff_sec'])} giờ làm việc)"]
                if has_urgent_signal:
                    reason_parts.append("có dấu hiệu gấp/khiếu nại")
                elif has_booking_intent:
                    reason_parts.append(f"nhu cầu {visit_type_label.lower()}")
                hotspot_reason = " — ".join(reason_parts)
                hotspot_action = f"Phân công {assigned_staff if assigned_staff != 'Chưa gán NV' else 'trưởng ca'} phản hồi ngay, xin lỗi chờ lâu và hỗ trợ chốt lịch/tư vấn."
            elif worst_turn and worst_turn["replied"] and worst_turn["eff_sec"] > severe_sec and (has_urgent_signal or has_booking_intent):
                hotspot_level = "KHẨN"
                hotspot_reason = (
                    f"Phản hồi chậm {format_duration(worst_turn['eff_sec'])} trong {worst_turn['owner_shift_name']} "
                    f"(lượt {worst_turn['customer_at'].strftime('%H:%M')} → {worst_turn['reply_at'].strftime('%H:%M')}) "
                    f"trên ca {'khiếu nại/khẩn' if has_urgent_signal else visit_type_label.lower()}"
                )
                hotspot_action = "Kiểm tra nguyên nhân nghẽn ca, rà soát chất lượng giải đáp và bám sát chốt STT nếu chưa lên lịch."
            elif worst_turn and worst_turn["replied"] and worst_turn["eff_sec"] > severe_sec and not is_trivial_comment:
                hotspot_level = "LƯU Ý"
                hotspot_reason = (
                    f"Vi phạm SLA nặng: phản hồi sau {format_duration(worst_turn['eff_sec'])} trong {worst_turn['owner_shift_name']} "
                    f"({worst_turn['customer_at'].strftime('%H:%M')} → {worst_turn['reply_at'].strftime('%H:%M')})"
                )
                hotspot_action = f"Nhắc nhở NV {worst_turn['staff']} kiểm tra hộp thư đều hơn trong {worst_turn['owner_shift_name']}."
            elif has_urgent_signal:
                hotspot_level = "LƯU Ý"
                hotspot_reason = "Hội thoại xuất hiện từ khóa/tag nhạy cảm (phàn nàn, triệu chứng gấp hoặc hủy lịch)"
                hotspot_action = "Trưởng nhóm CSKH đọc lại luồng hội thoại để đảm bảo khách đã được xử lý thỏa đáng."
            elif has_booking_intent and not has_confirmed_booking and worst_turn and worst_turn["eff_sec"] > target_sec:
                hotspot_level = "THEO DÕI"
                hotspot_reason = (
                    f"Khách {visit_type_label.lower()} bị trễ phản hồi {format_duration(worst_turn['eff_sec'])} và chưa chốt được STT khám"
                )
                hotspot_action = "Nhắn tin follow-up nhẹ nhàng đầu ca kế tiếp, gợi ý khung giờ bác sĩ còn trống."

            if hotspot_level:
                p_hotspots += 1
                _ensure_staff(worst_turn["staff"] if worst_turn else assigned_staff)["hotspots_count"] += 1
                hotspots.append(
                    {
                        "level": hotspot_level,
                        "priority": 1 if hotspot_level == "KHẨN" else 2 if hotspot_level == "LƯU Ý" else 3,
                        "conv_id": cid,
                        "customer": display_customer,
                        "page_id": page_id,
                        "page_label": page_label,
                        "platform": platform,
                        "staff": (worst_turn["staff"] if worst_turn else assigned_staff),
                        "shift_id": (worst_turn["shift_id"] if worst_turn else "ngoai_gio"),
                        "shift_name": (worst_turn["shift_name"] if worst_turn else "Ngoài giờ"),
                        "visit_type": visit_type_label,
                        "doctor": doctor_name,
                        "services": [s["name"] for s in matched_services],
                        "customer_time": worst_turn["customer_at"].strftime("%H:%M") if worst_turn else day_msgs[0]["dt_local"].strftime("%H:%M"),
                        "reply_time": worst_turn["reply_at"].strftime("%H:%M") if (worst_turn and worst_turn["reply_at"]) else "Chưa reply",
                        "eff_sec": worst_turn["eff_sec"] if worst_turn else 0.0,
                        "eff_fmt": format_duration(worst_turn["eff_sec"]) if worst_turn else "—",
                        "reason": hotspot_reason,
                        "action": hotspot_action,
                        "snippet": (worst_turn["customer_snippet"] if worst_turn else day_msgs[0]["text"])[:200],
                        "tags": conv_tags,
                    }
                )

            timeline = [
                {
                    "time": m["dt_local"].strftime("%H:%M"),
                    "role": "Auto" if m["is_auto"] else ("NV" if m["is_staff"] else "KH"),
                    "sender": m["staff_name"] if (m["is_staff"] and not m["is_auto"]) else ("Bot" if m["is_auto"] else display_customer),
                    "text": m["text"][:220],
                }
                for m in day_msgs[-8:]
            ]

            first_msg_shift_id, first_msg_shift_name = classify_shift(
                (first_turn["customer_at"] if first_turn else day_msgs[0]["dt_local"]), shifts
            )

            all_conversations.append(
                {
                    "id": cid,
                    "page_id": page_id,
                    "page_label": page_label,
                    "platform": platform,
                    "type": conv_type,
                    "customer": display_customer,
                    "staff": assigned_staff,
                    "shift_id": first_msg_shift_id,
                    "shift_name": first_msg_shift_name,
                    "first_time": day_msgs[0]["dt_local"].strftime("%H:%M"),
                    "last_time": day_msgs[-1]["dt_local"].strftime("%H:%M"),
                    "customer_msgs": conv_cust_msgs,
                    "staff_msgs": conv_staff_msgs,
                    "auto_msgs": conv_auto_msgs,
                    "total_msgs": conv_cust_msgs + conv_staff_msgs + conv_auto_msgs,
                    "turns_count": len(conv_turns),
                    "first_sla_sec": first_turn["eff_sec"] if first_turn else None,
                    "first_sla_fmt": format_duration(first_turn["eff_sec"]) if first_turn else "—",
                    "worst_sla_sec": worst_turn["eff_sec"] if worst_turn else None,
                    "worst_sla_fmt": format_duration(worst_turn["eff_sec"]) if worst_turn else "—",
                    "sla_status": conv_sla_status,
                    "sla_label": conv_sla_label,
                    "hotspot_level": hotspot_level or "",
                    "hotspot_reason": hotspot_reason,
                    "hotspot_action": hotspot_action,
                    "booking_intent": has_booking_intent,
                    "booking_confirmed": has_confirmed_booking,
                    "visit_type_id": visit_type_id,
                    "visit_type_label": visit_type_label,
                    "doctor_id": doctor_id,
                    "doctor_name": doctor_name,
                    "service_ids": [s["id"] for s in matched_services],
                    "service_names": [s["name"] for s in matched_services],
                    "tags": conv_tags,
                    "summary": (first_turn["customer_snippet"] if first_turn else day_msgs[0]["text"])[:160],
                    "timeline": timeline,
                }
            )

        page_sla_pct = (p_within_sla / p_turns * 100.0) if p_turns > 0 else 100.0
        page_median_sec = statistics.median(p_resp_secs) if p_resp_secs else None
        page_summaries.append(
            {
                "page_id": page_id,
                "label": page_label,
                "platform": platform,
                "conversations": p_convs,
                "customer_msgs": p_cust_msgs,
                "staff_msgs": p_staff_msgs,
                "auto_msgs": p_auto_msgs,
                "total_msgs": p_cust_msgs + p_staff_msgs + p_auto_msgs,
                "turns": p_turns,
                "within_sla": p_within_sla,
                "slow_5_15": p_slow,
                "severe_over_15": p_severe,
                "unreplied": p_unreplied,
                "sla_pct": round(page_sla_pct, 1),
                "median_sec": page_median_sec,
                "median_fmt": format_duration(page_median_sec),
                "booking_intent": p_intent,
                "booking_confirmed": p_booked,
                "kham_moi": p_kham_moi,
                "tai_kham": p_tai_kham,
                "hotspots": p_hotspots,
            }
        )

    # Finalize Staff performance table
    staff_rows: List[Dict[str, Any]] = []
    for name, st in staff_stats.items():
        if st["total_turns"] == 0 and st["staff_msgs"] == 0:
            continue
        t_total = st["total_turns"]
        sla_pct = (st["within_sla"] / t_total * 100.0) if t_total > 0 else 100.0
        med_sec = statistics.median(st["response_secs"]) if st["response_secs"] else None
        avg_sec = statistics.mean(st["response_secs"]) if st["response_secs"] else None
        max_sec = max(st["response_secs"]) if st["response_secs"] else None

        shift_breakdown = {}
        for s in shifts:
            sid = s["id"]
            sb = st["by_shift"][sid]
            sb_turns = sb["turns"]
            sb_pct = round(sb["within_sla"] / sb_turns * 100.0, 1) if sb_turns > 0 else None
            sb_med = format_duration(statistics.median(sb["response_secs"])) if sb["response_secs"] else "—"
            shift_breakdown[sid] = {
                "turns": sb_turns,
                "within_sla": sb["within_sla"],
                "sla_pct": sb_pct,
                "median_fmt": sb_med,
            }

        if t_total == 0:
            grade = "Hỗ trợ"
        elif sla_pct >= 90 and st["unreplied_turns"] == 0 and st["severe_over_15"] == 0:
            grade = "Xuất sắc"
        elif sla_pct >= 80 and st["unreplied_turns"] == 0:
            grade = "Tốt"
        elif sla_pct >= 65:
            grade = "Cần cải thiện"
        else:
            grade = "Cảnh báo"

        staff_rows.append(
            {
                "name": name,
                "conversations": len(st["conversations"]),
                "pages": sorted(st["pages"]),
                "total_turns": t_total,
                "replied_turns": st["replied_turns"],
                "unreplied_turns": st["unreplied_turns"],
                "within_fast": st["within_fast"],
                "within_sla": st["within_sla"],
                "within_2_5": max(0, st["within_sla"] - st["within_fast"]),
                "slow_5_15": st["slow_5_15"],
                "severe_over_15": st["severe_over_15"],
                "staff_msgs": st["staff_msgs"],
                "sla_pct": round(sla_pct, 1),
                "median_sec": med_sec,
                "median_fmt": format_duration(med_sec),
                "avg_sec": avg_sec,
                "avg_fmt": format_duration(avg_sec),
                "max_sec": max_sec,
                "max_fmt": format_duration(max_sec),
                "bookings_confirmed": st["bookings_confirmed"],
                "hotspots_count": st["hotspots_count"],
                "grade": grade,
                "by_shift": shift_breakdown,
            }
        )

    staff_rows.sort(key=lambda r: (r["name"] == "Chưa gán NV", -r["total_turns"], -r["sla_pct"]))

    # Finalize Shift summaries
    shift_rows: List[Dict[str, Any]] = []
    for key in [s["id"] for s in shifts] + ["ngoai_gio"]:
        sh = shift_stats[key]
        ct = sh["customer_turns"]
        spct = round(sh["within_sla"] / ct * 100.0, 1) if ct > 0 else 100.0
        smed = statistics.median(sh["response_secs"]) if sh["response_secs"] else None
        shift_rows.append(
            {
                "id": sh["id"],
                "name": sh["name"],
                "window": sh["window"],
                "customer_turns": ct,
                "replied_turns": sh["replied_turns"],
                "unreplied_turns": sh["unreplied_turns"],
                "within_fast": sh["within_fast"],
                "within_sla": sh["within_sla"],
                "slow_5_15": sh["slow_5_15"],
                "severe_over_15": sh["severe_over_15"],
                "sla_pct": spct,
                "median_sec": smed,
                "median_fmt": format_duration(smed),
                "customer_msgs": sh["customer_msgs"],
                "staff_msgs": sh["staff_msgs"],
            }
        )

    hotspots.sort(key=lambda h: (h["priority"], -h["eff_sec"]))
    all_conversations.sort(
        key=lambda c: (
            0 if c["hotspot_level"] == "KHẨN" else 1 if c["hotspot_level"] == "LƯU Ý" else 2 if c["hotspot_level"] == "THEO DÕI" else 3,
            -(c["worst_sla_sec"] or 0),
        )
    )

    # Overall KPIs (100% single-source consistency)
    total_convs = sum(p["conversations"] for p in page_summaries)
    total_cust_msgs = sum(p["customer_msgs"] for p in page_summaries)
    total_staff_msgs = sum(p["staff_msgs"] for p in page_summaries)
    total_auto_msgs = sum(p["auto_msgs"] for p in page_summaries)
    total_msgs = total_cust_msgs + total_staff_msgs + total_auto_msgs

    total_turns = len(all_turns)
    total_replied_turns = sum(1 for t in all_turns if t["replied"])
    total_unreplied_turns = total_turns - total_replied_turns
    total_fast = sum(1 for t in all_turns if t["replied"] and t["eff_sec"] <= fast_sec)
    total_within_sla = sum(1 for t in all_turns if t["replied"] and t["eff_sec"] <= target_sec)
    total_2_5 = max(0, total_within_sla - total_fast)
    total_5_15 = sum(1 for t in all_turns if t["replied"] and target_sec < t["eff_sec"] <= severe_sec)
    total_over_15 = sum(1 for t in all_turns if t["replied"] and t["eff_sec"] > severe_sec)

    all_resp_secs = [t["eff_sec"] for t in all_turns if t["replied"]]
    overall_sla_pct = round(total_within_sla / total_turns * 100.0, 1) if total_turns > 0 else 100.0
    overall_median = statistics.median(all_resp_secs) if all_resp_secs else None
    overall_avg = statistics.mean(all_resp_secs) if all_resp_secs else None

    # Visit Type summary (Khám mới vs Tái khám)
    kham_moi_convs = [c for c in all_conversations if c["visit_type_id"] == "kham_moi"]
    tai_kham_convs = [c for c in all_conversations if c["visit_type_id"] == "tai_kham"]
    tu_van_convs = [c for c in all_conversations if c["visit_type_id"] not in ("kham_moi", "tai_kham")]

    km_intent = len(kham_moi_convs)
    km_booked = sum(1 for c in kham_moi_convs if c["booking_confirmed"])
    tk_intent = len(tai_kham_convs)
    tk_booked = sum(1 for c in tai_kham_convs if c["booking_confirmed"])
    total_intent = km_intent + tk_intent
    total_booked = km_booked + tk_booked
    booking_conv_rate = (total_booked / total_intent * 100.0) if total_intent > 0 else 0.0

    visit_summary = {
        "total_intent": total_intent,
        "total_booked": total_booked,
        "kham_moi": {
            "intent": km_intent,
            "booked": km_booked,
            "pending": km_intent - km_booked,
            "share_pct": round(km_intent / total_intent * 100.0, 1) if total_intent else 0.0,
            "conv_rate": round(km_booked / km_intent * 100.0, 1) if km_intent else 0.0,
        },
        "tai_kham": {
            "intent": tk_intent,
            "booked": tk_booked,
            "pending": tk_intent - tk_booked,
            "share_pct": round(tk_intent / total_intent * 100.0, 1) if total_intent else 0.0,
            "conv_rate": round(tk_booked / tk_intent * 100.0, 1) if tk_intent else 0.0,
        },
        "other_convs": len(tu_van_convs),
    }

    # Finalize Services / Pathologies summary
    service_rows: List[Dict[str, Any]] = []
    for rec in service_stats.values():
        if rec["total_convs"] == 0:
            continue
        rec_copy = dict(rec)
        rec_copy["share_pct"] = round(rec["total_convs"] / total_convs * 100.0, 1) if total_convs else 0.0
        rec_copy["conv_rate"] = round(rec["booking_confirmed"] / rec["booking_intent"] * 100.0, 1) if rec["booking_intent"] else 0.0
        service_rows.append(rec_copy)
    service_rows.sort(key=lambda r: (r["id"] == "khac", -r["total_convs"]))

    # Finalize Doctors summary (sorted by demand desc, unassigned last)
    doctor_rows: List[Dict[str, Any]] = []
    for rec in doctor_stats.values():
        if rec["total_intent"] == 0:
            continue
        rec_copy = dict(rec)
        rec_copy["share_pct"] = round(rec["total_intent"] / total_intent * 100.0, 1) if total_intent else 0.0
        rec_copy["conv_rate"] = round(rec["booking_confirmed"] / rec["total_intent"] * 100.0, 1) if rec["total_intent"] else 0.0
        doctor_rows.append(rec_copy)
    doctor_rows.sort(key=lambda r: (r["id"] == "chua_chi_dinh", -r["total_intent"], -r["booking_confirmed"]))

    urgent_hotspots = sum(1 for h in hotspots if h["level"] == "KHẨN")
    warn_hotspots = sum(1 for h in hotspots if h["level"] == "LƯU Ý")
    watch_hotspots = sum(1 for h in hotspots if h["level"] == "THEO DÕI")

    top_tags = sorted(tag_counter.items(), key=lambda x: -x[1])[:10]
    weekday_vn = ["Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật"][report_date.weekday()]

    return {
        "meta": {
            "brand": config.get("brand", {}),
            "report_date": report_date.strftime("%d/%m/%Y"),
            "report_date_iso": report_date.isoformat(),
            "weekday": weekday_vn,
            "cutoff_time": cutoff_local.strftime("%H:%M"),
            "generated_at": datetime.now(tz).strftime("%H:%M ngày %d/%m/%Y"),
            "timezone": tz_name,
            "shifts_text": " • ".join(f"{s['name']} ({s['start']}–{s['end']})" for s in shifts),
            "sla_target_min": int(sla_cfg.get("target_minutes", 5)),
            "fast_min": int(sla_cfg.get("fast_minutes", 2)),
            "severe_min": int(sla_cfg.get("severe_minutes", 15)),
            "exclude_auto_replies": exclude_auto,
            "anonymize_pii": anonymize_pii,
            "is_demo": is_demo,
            "source_label": "Dữ liệu mẫu minh họa (Demo Mode)" if is_demo else "Pancake Public API (pages.fm)",
        },
        "kpi": {
            "total_pages": len(page_summaries),
            "total_conversations": total_convs,
            "total_messages": total_msgs,
            "customer_messages": total_cust_msgs,
            "staff_messages": total_staff_msgs,
            "auto_messages": total_auto_msgs,
            "total_turns": total_turns,
            "replied_turns": total_replied_turns,
            "unreplied_turns": total_unreplied_turns,
            "within_fast": total_fast,
            "within_2_5": total_2_5,
            "within_sla": total_within_sla,
            "slow_5_15": total_5_15,
            "severe_over_15": total_over_15,
            "sla_pct": overall_sla_pct,
            "median_sec": overall_median,
            "median_fmt": format_duration(overall_median),
            "avg_sec": overall_avg,
            "avg_fmt": format_duration(overall_avg),
            "booking_intent": total_intent,
            "booking_confirmed": total_booked,
            "booking_rate": round(booking_conv_rate, 1),
            "kham_moi_intent": km_intent,
            "kham_moi_booked": km_booked,
            "tai_kham_intent": tk_intent,
            "tai_kham_booked": tk_booked,
            "urgent_hotspots": urgent_hotspots,
            "warn_hotspots": warn_hotspots,
            "watch_hotspots": watch_hotspots,
            "total_hotspots": len(hotspots),
            "active_staff": len([r for r in staff_rows if r["name"] != "Chưa gán NV"]),
        },
        "pages": page_summaries,
        "shifts": shift_rows,
        "staff": staff_rows,
        "hourly": hourly,
        "funnel": [
            {"label": "Tổng hội thoại tương tác", "count": total_convs, "pct": 100.0},
            {
                "label": "Có nhân viên phản hồi",
                "count": sum(1 for c in all_conversations if c["staff_msgs"] > 0),
                "pct": round(sum(1 for c in all_conversations if c["staff_msgs"] > 0) / total_convs * 100.0, 1) if total_convs else 0.0,
            },
            {
                "label": "Đạt chuẩn SLA ≤ 5 phút",
                "count": sum(1 for c in all_conversations if c["sla_status"] == "ok"),
                "pct": round(sum(1 for c in all_conversations if c["sla_status"] == "ok") / total_convs * 100.0, 1) if total_convs else 0.0,
            },
            {
                "label": f"Có nhu cầu đặt lịch ({km_intent} Khám mới • {tk_intent} Tái khám)",
                "count": total_intent,
                "pct": round(total_intent / total_convs * 100.0, 1) if total_convs else 0.0,
            },
            {
                "label": f"Đặt lịch thành công có STT ({km_booked} mới • {tk_booked} tái khám)",
                "count": total_booked,
                "pct": round(total_booked / total_convs * 100.0, 1) if total_convs else 0.0,
            },
        ],
        "visit_summary": visit_summary,
        "services": service_rows,
        "doctors": doctor_rows,
        "hotspots": hotspots,
        "tags": [{"name": k, "count": v} for k, v in top_tags],
        "conversations": all_conversations,
    }


def build_demo_dataset(config: Dict[str, Any], report_date: date) -> List[Dict[str, Any]]:
    """Realistic PK 4women Clinic demo dataset spanning 4 pages, 6 staff, 6 doctors, New vs Returning visits, and 5 clinical service groups."""
    tz = ZoneInfo(config.get("timezone", "Asia/Ho_Chi_Minh"))

    def _iso(hh: int, mm: int, ss: int = 0) -> str:
        local_dt = datetime(report_date.year, report_date.month, report_date.day, hh, mm, ss, tzinfo=tz)
        return local_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")

    def _msg_cust(hh: int, mm: int, text: str, ss: int = 0) -> Dict[str, Any]:
        return {"inserted_at": _iso(hh, mm, ss), "from": {"id": "cust_1", "name": "Khách hàng"}, "original_message": text}

    def _msg_auto(hh: int, mm: int, text: str, ss: int = 5) -> Dict[str, Any]:
        return {
            "inserted_at": _iso(hh, mm, ss),
            "is_page": True,
            "is_automated": True,
            "from": {"id": "bot", "name": "4Women Bot"},
            "original_message": text,
        }

    def _msg_staff(hh: int, mm: int, staff_name: str, text: str, ss: int = 0) -> Dict[str, Any]:
        return {
            "inserted_at": _iso(hh, mm, ss),
            "is_page": True,
            "from": {"id": "page", "admin_id": staff_name.lower().replace(" ", "_"), "admin_name": staff_name},
            "original_message": text,
        }

    staff_list = [
        {"id": "lan_anh", "name": "Lan Anh"},
        {"id": "minh_thu", "name": "Minh Thư"},
        {"id": "ngoc_ha", "name": "Ngọc Hà"},
        {"id": "thao_vy", "name": "Thảo Vy"},
        {"id": "khanh_linh", "name": "Khánh Linh"},
        {"id": "thu_trang", "name": "Thu Trang"},
    ]

    p1_convs = [
        {
            "id": "conv_101",
            "type": "INBOX",
            "customer_name": "Nguyễn Thị Mai",
            "tags": ["Đã đặt lịch", "Khám phụ khoa", "Khám mới"],
            "messages": [
                _msg_cust(8, 12, "Chào phòng khám, em muốn khám mới lần đầu BS Thành chiều nay về viêm phụ khoa ạ?"),
                _msg_auto(8, 12, "Cảm ơn bạn đã nhắn tin cho PK 4women Clinic, hệ thống đã tiếp nhận."),
                _msg_staff(8, 13, "Lan Anh", "Dạ chào chị ạ, chiều nay BS Thành khám từ 17h30 tại 24 ngõ 168 Hào Nam chị nhé. Em hỗ trợ đặt lịch giúp chị ạ?"),
                _msg_cust(8, 15, "Vâng cho em đặt 18h nhé, SĐT em 0987654321"),
                _msg_staff(8, 16, "Lan Anh", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 18h00 hôm nay, STT khám: 08."),
            ],
        },
        {
            "id": "conv_102",
            "type": "INBOX",
            "customer_name": "Trần Thu Hương",
            "tags": ["Đã đặt lịch", "Siêu âm thai"],
            "messages": [
                _msg_cust(8, 40, "Phòng khám có siêu âm 5D tuần 22 BS Dũng không ạ? Chi phí khám lần đầu thế nào?"),
                _msg_staff(8, 42, "Lan Anh", "Dạ có chị nhé, BS Dũng trực tiếp siêu âm 5D ạ. Chị muốn đặt khung giờ sáng hay chiều ạ?"),
                _msg_cust(8, 45, "Cho mình đặt sáng mai 9h30 nhé"),
                _msg_staff(8, 47, "Lan Anh", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 09h30 ngày 11/12, STT khám: 04."),
            ],
        },
        {
            "id": "conv_103",
            "type": "INBOX",
            "customer_name": "Lê Hoàng Yến",
            "tags": ["Tái khám", "Khiếu nại"],
            "messages": [
                _msg_cust(9, 15, "Chị ơi em nhắn từ hôm qua hỏi đổi lịch tái khám BS Hằng mà chưa thấy ai xác nhận, chờ lâu quá ạ!"),
                _msg_staff(9, 39, "Thảo Vy", "Dạ em rất xin lỗi chị vì để chị chờ lâu ạ. Em kiểm tra lịch BS Hằng và đổi sang 18h30 cho chị ngay nhé!"),
                _msg_cust(9, 42, "Ok em báo sớm giúp chị vì chị xin nghỉ làm để đi khám lại"),
                _msg_staff(9, 44, "Thảo Vy", "Dạ vâng em đã ghi nhận và gửi lại STT cho chị trong 5 phút nữa ạ."),
            ],
        },
        {
            "id": "conv_104",
            "type": "INBOX",
            "customer_name": "Phạm Bảo Ngọc",
            "tags": ["Quan tâm khám", "Nội tiết"],
            "messages": [
                _msg_cust(10, 5, "Em bị rối loạn kinh nguyệt 3 tháng nay, lần đầu qua khám nội tiết ở phòng khám mất khoảng bao lâu ạ?"),
                _msg_staff(10, 7, "Minh Thư", "Chào chị, khám và siêu âm nội tiết khoảng 45–60 phút ạ. Chị muốn đặt lịch BS Thành hay BS Hằng ạ?"),
                _msg_cust(10, 12, "Để em xem cuối tuần qua BS Hằng nhé"),
                _msg_staff(10, 14, "Minh Thư", "Dạ cuối tuần BS Hằng có lịch cả sáng và chiều, khi nào chốt giờ chị nhắn em giữ STT sớm nhé!"),
            ],
        },
        {
            "id": "conv_105",
            "type": "INBOX",
            "customer_name": "Đặng Thùy Linh",
            "tags": ["Đã đặt lịch", "Tái khám"],
            "messages": [
                _msg_cust(11, 58, "Chị ơi em đặt lịch tái khám lấy kết quả xét nghiệm HPV chiều nay 14h BS Nam ạ"),
                _msg_staff(13, 2, "Minh Thư", "Chào chị, em đã xác nhận lịch tái khám BS Nam lúc 14h00 chiều nay cho chị. Thời gian khám: 14h00, STT khám: 12 ạ."),
            ],
        },
        {
            "id": "conv_106",
            "type": "INBOX",
            "customer_name": "Vũ Thanh Hằng",
            "tags": ["Hỏi lịch khám"],
            "messages": [
                _msg_cust(13, 20, "Cho em hỏi bảng giá gói khám tiền hôn nhân và xét nghiệm bên mình ạ"),
                _msg_staff(13, 28, "Ngọc Hà", "Dạ em gửi chị chi tiết gói khám tiền hôn nhân và lịch bác sĩ tuần này chị tham khảo ạ."),
                _msg_cust(13, 35, "Có cần nhịn ăn sáng không em?"),
                _msg_staff(13, 37, "Ngọc Hà", "Dạ nên nhịn ăn sáng 6–8 tiếng trước khi lấy máu xét nghiệm chị nhé."),
            ],
        },
        {
            "id": "conv_107",
            "type": "INBOX",
            "customer_name": "Hoàng Mỹ Duyên",
            "tags": ["Cần xử lý gấp", "Siêu âm thai"],
            "messages": [
                _msg_cust(14, 15, "Chị ơi em bầu 10 tuần bị ra máu nâu và hơi đau bụng dưới, tối nay có BS Thành khám không ạ? Em cần đặt lịch gấp!"),
                _msg_staff(14, 38, "Thảo Vy", "Chị ơi trường hợp ra máu khi mang thai chị qua phòng khám sớm nhất lúc 17h30 nhé, em ưu tiên xếp lịch gặp BS Thành luôn ạ!"),
                _msg_cust(14, 40, "Vâng em chuẩn bị qua luôn ạ"),
                _msg_staff(14, 41, "Thảo Vy", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 17h30 ưu tiên, STT khám: 01."),
            ],
        },
        {
            "id": "conv_108",
            "type": "INBOX",
            "customer_name": "Bùi Quỳnh Anh",
            "tags": ["Đã đặt lịch", "Khám phụ khoa"],
            "messages": [
                _msg_cust(15, 10, "Em muốn đặt lịch khám phụ khoa khí hư bất thường với BS Hằng tối nay 19h"),
                _msg_staff(15, 11, "Ngọc Hà", "Dạ tối nay 19h BS Hằng còn lịch ạ. Chị cho em xin họ tên và SĐT để em lên STT nhé!"),
                _msg_cust(15, 13, "Bùi Quỳnh Anh - 0912345678"),
                _msg_staff(15, 14, "Ngọc Hà", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 19h00, STT khám: 15."),
            ],
        },
        {
            "id": "conv_109",
            "type": "INBOX",
            "customer_name": "Nguyễn Khánh Chi",
            "tags": ["Quan tâm khám", "Khám phụ khoa"],
            "current_assign_users": [{"id": "thu_trang", "name": "Thu Trang"}],
            "messages": [
                _msg_cust(19, 12, "Phòng khám ơi tối nay còn nhận khám nấm phụ khoa không ạ? Em đang ở ngay Hào Nam muốn qua khám luôn!"),
                _msg_auto(19, 12, "Cảm ơn bạn đã nhắn tin cho PK 4women Clinic, hệ thống đã tiếp nhận."),
                _msg_cust(19, 25, "Alo không ai trả lời ạ? Em gọi không nghe máy nữa"),
            ],
        },
        {
            "id": "conv_110",
            "type": "INBOX",
            "customer_name": "Đỗ Hải Yến",
            "tags": ["Hỏi lịch khám", "Nội tiết"],
            "messages": [
                _msg_cust(18, 25, "Cho em hỏi tối mai BS Thiệp có lịch khám nội tiết không ạ?"),
                _msg_staff(18, 49, "Thu Trang", "Dạ em xin lỗi phản hồi chậm ạ, tối mai BS Thiệp có ca từ 18h–21h chị nhé. Chị đặt khung mấy giờ ạ?"),
            ],
        },
        {
            "id": "conv_111",
            "type": "INBOX",
            "customer_name": "Ngô Thị Phương",
            "tags": ["Đã đặt lịch", "Nội tiết"],
            "messages": [
                _msg_cust(20, 5, "Em muốn đặt lịch khám tiền mãn kinh khô hạn với BS Thành sáng thứ 7 ạ"),
                _msg_staff(20, 7, "Khánh Linh", "Dạ thứ 7 BS Thành nhận lịch từ 8h30 sáng ạ. Em giữ cho chị khung 9h00 nhé?"),
                _msg_cust(20, 9, "Ok em nhé"),
                _msg_staff(20, 10, "Khánh Linh", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 09h00 Thứ 7, STT khám: 06."),
            ],
        },
        {
            "id": "conv_112",
            "type": "COMMENT",
            "customer_name": "Trịnh Lan Phương",
            "tags": ["Hỏi lịch khám"],
            "messages": [
                _msg_cust(21, 10, "Địa chỉ phòng khám ở đâu vậy bác sĩ? Em muốn qua khám phụ khoa lần đầu"),
                _msg_staff(21, 13, "Khánh Linh", "Dạ PK 4women Clinic ở số 24 ngõ 168 Hào Nam, Hà Nội chị nhé. Em inbox chi tiết lịch khám bác sĩ cho chị ạ!"),
            ],
        },
    ]

    p2_convs = [
        {
            "id": "conv_201",
            "type": "INBOX",
            "customer_name": "Lương Minh Châu",
            "tags": ["Đã đặt lịch", "IVF / Hiếm muộn"],
            "messages": [
                _msg_cust(8, 25, "Bác sĩ ơi vợ chồng em thả 1 năm chưa có bé, muốn đặt lịch tư vấn hiếm muộn trực tiếp BS Thành ạ"),
                _msg_staff(8, 26, "Lan Anh", "Dạ chào chị, hai vợ chồng nên mang các xét nghiệm gần nhất (nếu có) qua gặp BS Thành ạ. Chị tiện qua buổi nào tuần này?"),
                _msg_cust(8, 30, "Chiều thứ 6 lúc 18h được không em?"),
                _msg_staff(8, 32, "Lan Anh", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 18h00 Thứ 6, STT khám: 03."),
            ],
        },
        {
            "id": "conv_202",
            "type": "INBOX",
            "customer_name": "Phan Thu Thảo",
            "tags": ["Quan tâm khám", "Nội tiết"],
            "messages": [
                _msg_cust(9, 50, "Em xem video TikTok của BS Thành về suy giảm nội tiết sau sinh, muốn hỏi chi phí khám lần đầu ạ"),
                _msg_staff(9, 53, "Minh Thư", "Dạ chào chị, chi phí khám nội tiết và tư vấn trực tiếp với BS Thành từ 300k chưa gồm xét nghiệm chị nhé."),
                _msg_cust(9, 58, "Để em sắp xếp rồi nhắn đặt lịch nhé"),
                _msg_staff(10, 0, "Minh Thư", "Dạ vâng ạ, cần hỗ trợ thêm chị cứ nhắn cho phòng khám nhé!"),
            ],
        },
        {
            "id": "conv_203",
            "type": "INBOX",
            "customer_name": "Chu Thị Nga",
            "tags": ["Tái khám", "Đã đặt lịch"],
            "messages": [
                _msg_cust(12, 20, "Chị ơi tháng trước em khám ở phòng khám rồi, chiều nay em muốn tái khám phụ khoa BS Nam ạ"),
                _msg_staff(13, 3, "Ngọc Hà", "Dạ phòng khám làm việc ca chiều từ 13h ạ. Em hỗ trợ đặt lịch tái khám BS Nam chiều nay lúc 15h cho chị nhé?"),
                _msg_cust(13, 6, "Ok 15h nhé em"),
                _msg_staff(13, 7, "Ngọc Hà", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 15h00 hôm nay, STT khám: 19."),
            ],
        },
        {
            "id": "conv_204",
            "type": "INBOX",
            "customer_name": "Nguyễn Hồng Nhung",
            "tags": ["Hỏi lịch khám", "Nội tiết"],
            "messages": [
                _msg_cust(15, 40, "Bác sĩ cho em hỏi uống thuốc nội tiết có ảnh hưởng tuyến giáp không? Em muốn đặt lịch khám BS Thành kiểm tra"),
                _msg_staff(15, 51, "Thảo Vy", "Dạ u tuyến giáp lành tính vẫn có thể thăm khám đánh giá chỉ định nội tiết an toàn chị nhé. Chị đặt lịch tuần này không ạ?"),
            ],
        },
        {
            "id": "conv_205",
            "type": "INBOX",
            "customer_name": "Tạ Bích Ngọc",
            "tags": ["Quan tâm khám", "IVF / Hiếm muộn"],
            "current_assign_users": [{"id": "thu_trang", "name": "Thu Trang"}],
            "messages": [
                _msg_cust(19, 45, "Em cần đặt lịch khám hiếm muộn ngày mai cho 2 vợ chồng với BS Thành, nhắn từ nãy chưa thấy phản hồi ạ"),
                _msg_auto(19, 45, "Cảm ơn bạn đã nhắn tin cho BS. Phan Chí Thành, hệ thống đã tiếp nhận."),
            ],
        },
        {
            "id": "conv_206",
            "type": "INBOX",
            "customer_name": "Đinh Mai Anh",
            "tags": ["Đã đặt lịch", "Khám phụ khoa"],
            "messages": [
                _msg_cust(20, 20, "Cho em đặt lịch khám phụ khoa viêm lộ tuyến BS Quyết 18h30 ngày mai ạ"),
                _msg_staff(20, 22, "Khánh Linh", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 18h30 ngày 11/12, STT khám: 05."),
            ],
        },
    ]

    p3_convs = [
        {
            "id": "conv_301",
            "type": "INBOX",
            "customer_name": "Cao Thị Thanh",
            "tags": ["Đã đặt lịch", "Siêu âm thai"],
            "messages": [
                _msg_cust(10, 22, "Cho em đặt lịch siêu âm đầu dò kiểm tra thai sớm BS Dũng sáng mai ạ"),
                _msg_staff(10, 25, "Minh Thư", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 09h00 ngày 11/12, STT khám: 02."),
            ],
        },
        {
            "id": "conv_302",
            "type": "INBOX",
            "customer_name": "Lý Thu Hoài",
            "tags": ["Tái khám", "Khám phụ khoa"],
            "messages": [
                _msg_cust(14, 5, "Chị ơi tuần trước khám bên mình xong giờ em vẫn hơi ngứa rát sau khi đặt thuốc, em muốn khám lại với BS Hằng ạ"),
                _msg_staff(14, 14, "Ngọc Hà", "Dạ em xếp lịch tái khám với BS Hằng luôn ạ. Chị muốn qua chiều nay hay tối nay ạ?"),
                _msg_cust(14, 18, "Tối nay 19h30 nhé em"),
                _msg_staff(14, 20, "Ngọc Hà", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 19h30 hôm nay, STT khám: 21."),
            ],
        },
        {
            "id": "conv_303",
            "type": "INBOX",
            "customer_name": "Hà Kim Oanh",
            "tags": ["Tư vấn chung"],
            "messages": [
                _msg_cust(18, 5, "Chị ơi gần phòng khám có chỗ gửi ô tô tiện không ạ?"),
                _msg_staff(18, 24, "Thu Trang", "Dạ ngay đầu ngõ 168 Hào Nam có bãi gửi ô tô rộng và có bảo vệ hướng dẫn chị nhé!"),
            ],
        },
        {
            "id": "conv_304",
            "type": "COMMENT",
            "customer_name": "Dương Thị Hoa",
            "tags": ["Tư vấn y khoa"],
            "messages": [
                _msg_cust(20, 45, "Cho mình xin bảng giá xét nghiệm HPV và tầm soát ung thư cổ tử cung nhé"),
                _msg_staff(20, 47, "Khánh Linh", "Dạ em đã gửi chi tiết bảng giá tầm soát HPV qua tin nhắn cho chị rồi ạ."),
            ],
        },
    ]

    p4_convs = [
        {
            "id": "conv_401",
            "type": "INBOX",
            "customer_name": "Võ Thị Minh",
            "tags": ["Hậu mãi"],
            "messages": [
                _msg_cust(8, 55, "Em ơi chị vừa khám hôm qua, uống thuốc sáng nay hơi buồn nôn thì có uống tiếp không?"),
                _msg_staff(8, 57, "Lan Anh", "Dạ chị nên uống sau ăn no 30 phút để đỡ kích ứng dạ dày ạ. Em báo lại bác sĩ điều trị gọi tư vấn thêm cho chị ngay nhé!"),
            ],
        },
        {
            "id": "conv_402",
            "type": "INBOX",
            "customer_name": "Trương Ngọc Ánh",
            "tags": ["Đã đặt lịch", "Tái khám"],
            "messages": [
                _msg_cust(11, 10, "Cho chị đặt lịch tái khám siêu âm canh trứng sáng mai 10h BS Thành nhé"),
                _msg_staff(11, 12, "Minh Thư", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 10h00 ngày 11/12, STT khám: 07."),
            ],
        },
        {
            "id": "conv_403",
            "type": "INBOX",
            "customer_name": "Nguyễn Kiều Trang",
            "tags": ["Hậu mãi", "Khiếu nại"],
            "messages": [
                _msg_cust(16, 15, "Em ơi chị chờ gửi file kết quả xét nghiệm từ trưa tới giờ vẫn chưa thấy Zalo gửi, chậm quá!"),
                _msg_staff(16, 36, "Thảo Vy", "Dạ em thành thật xin lỗi chị ạ, phòng lab vừa trả bản ký số lúc 16h25. Em gửi file PDF kết quả và dặn dò của bác sĩ cho chị ngay đây ạ."),
            ],
        },
        {
            "id": "conv_404",
            "type": "INBOX",
            "customer_name": "Phùng Thanh Tâm",
            "tags": ["Đã đặt lịch", "Tái khám", "Siêu âm thai"],
            "messages": [
                _msg_cust(18, 40, "Em đặt lịch tái khám thai 12 tuần đo độ mờ da gáy tối thứ 5 tuần này BS Thiệp ạ"),
                _msg_staff(18, 42, "Khánh Linh", "4Women Clinic đã đặt lịch thành công cho chị ạ. Thời gian khám: 18h30 Thứ 5, STT khám: 11."),
            ],
        },
    ]

    pages_cfg = config.get("pages", [])
    def _page_meta(idx: int, fallback_id: str, fallback_label: str, fallback_plat: str) -> Tuple[str, str, str]:
        if idx < len(pages_cfg):
            p = pages_cfg[idx]
            return str(p.get("page_id", fallback_id)), str(p.get("label", fallback_label)), str(p.get("platform", fallback_plat))
        return fallback_id, fallback_label, fallback_plat

    p1_id, p1_lb, p1_pl = _page_meta(0, "106787724377545", "4Women Clinic (Page Chính)", "facebook")
    p2_id, p2_lb, p2_pl = _page_meta(1, "115437756834868", "BS. Phan Chí Thành — Dr4Women", "facebook")
    p3_id, p3_lb, p3_pl = _page_meta(2, "115642078300742", "4Women Sản Phụ Khoa Hà Nội", "facebook")
    p4_id, p4_lb, p4_pl = _page_meta(3, "zl_pk4women_cskh", "Zalo CSKH — PK 4women Clinic", "zalo")

    return [
        {"page_id": p1_id, "label": p1_lb, "platform": p1_pl, "users": staff_list, "tags": [], "conversations": p1_convs},
        {"page_id": p2_id, "label": p2_lb, "platform": p2_pl, "users": staff_list, "tags": [], "conversations": p2_convs},
        {"page_id": p3_id, "label": p3_lb, "platform": p3_pl, "users": staff_list, "tags": [], "conversations": p3_convs},
        {"page_id": p4_id, "label": p4_lb, "platform": p4_pl, "users": staff_list, "tags": [], "conversations": p4_convs},
    ]
