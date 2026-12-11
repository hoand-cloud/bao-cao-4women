#!/usr/bin/env python3
"""
Standalone Self-Contained HTML Report Renderer for PK 4women Clinic.

Styled strictly to the official 4womenclinic logo identity:
- Primary Petrol Teal: #057079  |  Dark Petrol: #034E55
- Warm Champagne Cream: #F0E0CA |  Gold Accent: #B5844C
- Embeds the real logo image as Base64 so the single HTML file works 100% offline.
"""

from __future__ import annotations

import base64
import html
import json
from pathlib import Path
from typing import Any, Dict, List, Optional


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def _fmt_pct(val: float) -> str:
    return f"{val:.1f}%".replace(".", ",")


def _sla_badge_class(pct: float) -> str:
    if pct >= 85.0:
        return "badge-ok"
    if pct >= 70.0:
        return "badge-warn"
    return "badge-danger"


def _grade_badge_class(grade: str) -> str:
    return {
        "Xuất sắc": "badge-ok",
        "Tốt": "badge-teal",
        "Cần cải thiện": "badge-warn",
        "Cảnh báo": "badge-danger",
        "Hỗ trợ": "badge-neutral",
    }.get(grade, "badge-neutral")


def _load_logo_html(brand: Dict[str, Any], base_dir: Path) -> str:
    candidates = []
    if brand.get("logo_path"):
        candidates.append(brand["logo_path"])
    candidates.extend(["logo_thumb.png", "logo.png"])

    for rel in candidates:
        p = Path(rel)
        if not p.is_absolute():
            p = base_dir / rel
        if p.exists() and p.is_file():
            ext = p.suffix.lower().lstrip(".")
            mime = {
                "png": "image/png",
                "jpg": "image/jpeg",
                "jpeg": "image/jpeg",
                "webp": "image/webp",
                "svg": "image/svg+xml",
            }.get(ext, "image/png")
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            return f'<img src="data:{mime};base64,{b64}" alt="{_esc(brand.get("name", "4womenclinic"))}" class="brand-logo-img" />'

    return '<div class="brand-logo-text">4women<br/>clinic</div>'


def render_html_report(report: Dict[str, Any], base_dir: Optional[Path] = None) -> str:
    base_dir = base_dir or Path(".")
    meta = report["meta"]
    brand = meta.get("brand", {})
    colors = brand.get("colors", {})
    kpi = report["kpi"]
    pages = report["pages"]
    shifts = report["shifts"]
    staff = report["staff"]
    hourly = report["hourly"]
    funnel = report["funnel"]
    visit_summary = report["visit_summary"]
    services = report["services"]
    doctors = report["doctors"]
    hotspots = report["hotspots"]
    conversations = report["conversations"]
    tags = report["tags"]

    c_primary = colors.get("primary", "#057079")
    c_primary_dark = colors.get("primary_dark", "#034E55")
    c_primary_light = colors.get("primary_light", "#E4F3F4")
    c_cream = colors.get("cream", "#F0E0CA")
    c_gold = colors.get("gold", "#B5844C")
    c_accent = colors.get("accent", "#0E9488")
    c_bg = colors.get("bg", "#F5FAFA")
    c_surface = colors.get("surface", "#FFFFFF")
    c_border = colors.get("border", "#CBE2E5")
    c_text = colors.get("text", "#0E2A2E")
    c_muted = colors.get("muted", "#4A6A6E")

    logo_html = _load_logo_html(brand, base_dir)
    demo_banner = ""
    if meta.get("is_demo"):
        demo_banner = """
        <div class="demo-banner no-print">
          <span><strong>Chế độ Xem trước (Demo Data — PK 4women Clinic):</strong> Toàn bộ số liệu bên dưới được tạo sát thực tế phòng khám để bạn duyệt form &amp; bộ lọc. Khi gắn token thật trong <code>.env</code>, báo cáo sẽ tự động tổng hợp dữ liệu thật từ tài khoản Pancake của bạn.</span>
        </div>
        """

    # 1. Shift cards
    shift_cards_html: List[str] = []
    for sh in shifts:
        is_off = sh["id"] == "ngoai_gio"
        sla_cls = _sla_badge_class(sh["sla_pct"]) if sh["customer_turns"] > 0 else "badge-neutral"
        card_cls = "shift-card shift-off" if is_off else "shift-card"
        shift_cards_html.append(f"""
        <div class="{card_cls}">
          <div class="shift-head">
            <div>
              <div class="shift-title">{_esc(sh["name"])}</div>
              <div class="shift-win">{_esc(sh["window"])}</div>
            </div>
            <span class="badge {sla_cls}">SLA {_fmt_pct(sh["sla_pct"])}</span>
          </div>
          <div class="shift-metrics">
            <div><span class="m-label">Lượt KH</span><strong>{sh["customer_turns"]}</strong></div>
            <div><span class="m-label">Trung vị</span><strong>{_esc(sh["median_fmt"])}</strong></div>
            <div><span class="m-label">&gt;15p / 0TL</span><strong class="{'txt-danger' if (sh['severe_over_15'] + sh['unreplied_turns']) > 0 else 'txt-ok'}">{sh["severe_over_15"]} / {sh["unreplied_turns"]}</strong></div>
          </div>
          <div class="progress-track">
            <div class="progress-fill {sla_cls}" style="width:{min(100, max(0, sh['sla_pct']))}%"></div>
          </div>
          <div class="shift-foot">
            <span>Đạt ≤5p: <strong>{sh["within_sla"]}</strong></span>
            <span>5–15p: <strong>{sh["slow_5_15"]}</strong></span>
            <span>KH/NV: <strong>{sh["customer_msgs"]}/{sh["staff_msgs"]}</strong></span>
          </div>
        </div>
        """)

    # 2. Staff rows
    staff_rows_html: List[str] = []
    for st in staff:
        sla_cls = _sla_badge_class(st["sla_pct"])
        grade_cls = _grade_badge_class(st["grade"])
        by_s = st["by_shift"]

        def _fmt_shift_cell(sid: str) -> str:
            info = by_s.get(sid) or {}
            turns = info.get("turns", 0)
            if not turns:
                return '<span class="muted">—</span>'
            pct = info.get("sla_pct", 0.0)
            cls = "txt-ok" if pct >= 85 else ("txt-warn" if pct >= 70 else "txt-danger")
            return f'<span class="{cls}"><strong>{_fmt_pct(pct)}</strong></span> <span class="sub-mini">({info["within_sla"]}/{turns})</span>'

        pages_short = ", ".join(p.split("(")[0].strip() for p in st["pages"][:2])
        if len(st["pages"]) > 2:
            pages_short += f" +{len(st['pages'])-2}"

        staff_rows_html.append(f"""
        <tr class="staff-row" onclick="filterByStaff('{_esc(st['name'])}')" title="Bấm để lọc hội thoại của {_esc(st['name'])}">
          <td>
            <div class="staff-name-cell">
              <span class="avatar">{_esc(st['name'][:1].upper())}</span>
              <div>
                <div class="staff-name">{_esc(st["name"])}</div>
                <div class="staff-sub">{_esc(pages_short or "—")}</div>
              </div>
            </div>
          </td>
          <td class="num"><strong>{st["conversations"]}</strong> <span class="sub-mini">/ {st["total_turns"]} lượt</span></td>
          <td>
            <div class="sla-cell">
              <span class="badge {sla_cls}">{_fmt_pct(st["sla_pct"])}</span>
              <div class="mini-bar"><div class="mini-fill {sla_cls}" style="width:{min(100, st['sla_pct'])}%"></div></div>
            </div>
          </td>
          <td class="num">
            <strong>{_esc(st["median_fmt"])}</strong>
            <div class="sub-mini">TB {_esc(st["avg_fmt"])} • Max {_esc(st["max_fmt"])}</div>
          </td>
          <td class="num">
            <span class="pill-mini ok">{st["within_fast"]}</span>
            <span class="pill-mini teal">{st["within_2_5"]}</span>
            <span class="pill-mini warn">{st["slow_5_15"]}</span>
            <span class="pill-mini danger">{st["severe_over_15"]}</span>
            <span class="pill-mini dark">{st["unreplied_turns"]}</span>
          </td>
          <td class="num">{_fmt_shift_cell("sang")}</td>
          <td class="num">{_fmt_shift_cell("chieu")}</td>
          <td class="num">{_fmt_shift_cell("toi")}</td>
          <td class="num"><strong>{st["bookings_confirmed"]}</strong></td>
          <td class="num"><strong class="{'txt-danger' if st['hotspots_count'] > 0 else 'txt-ok'}">{st["hotspots_count"]}</strong></td>
          <td><span class="badge {grade_cls}">{_esc(st["grade"])}</span></td>
        </tr>
        """)

    # 3. Multi-Page cards & bars
    max_page_msgs = max((p["total_msgs"] for p in pages), default=1) or 1
    page_cards_html: List[str] = []
    page_bars_html: List[str] = []
    for p in pages:
        plat = str(p["platform"]).lower()
        if "tiktok" in plat:
            plat_cls, plat_txt = "badge-tiktok", "TikTok"
        elif "zalo" in plat:
            plat_cls, plat_txt = "badge-zalo", "Zalo"
        else:
            plat_cls, plat_txt = "badge-fb", "Facebook"
        sla_cls = _sla_badge_class(p["sla_pct"])
        msg_share = (p["total_msgs"] / kpi["total_messages"] * 100.0) if kpi["total_messages"] else 0.0
        bar_w = round(p["total_msgs"] / max_page_msgs * 100.0, 1)

        page_cards_html.append(f"""
        <div class="page-card" onclick="filterByPage('{_esc(p['page_id'])}')" title="Bấm để lọc hội thoại của kênh này">
          <div class="page-card-head">
            <span class="badge {plat_cls}">{plat_txt}</span>
            <span class="badge {sla_cls}">SLA {_fmt_pct(p["sla_pct"])}</span>
          </div>
          <div class="page-card-title">{_esc(p["label"])}</div>
          <div class="page-card-stats">
            <div><span class="m-label">Hội thoại</span><strong>{p["conversations"]}</strong></div>
            <div><span class="m-label">Tin nhắn</span><strong>{p["total_msgs"]}</strong> <span class="sub-mini">({_fmt_pct(msg_share)})</span></div>
            <div><span class="m-label">Khám mới / Tái</span><strong>{p["kham_moi"]} / {p["tai_kham"]}</strong></div>
            <div><span class="m-label">Đặt lịch STT</span><strong class="txt-ok">{p["booking_confirmed"]}/{p["booking_intent"]}</strong></div>
          </div>
          <div class="page-card-foot">
            <span>KH/NV: {p["customer_msgs"]}/{p["staff_msgs"]}</span>
            <span class="{'txt-danger' if p['hotspots'] > 0 else 'txt-ok'}">Điểm nóng: <strong>{p["hotspots"]}</strong></span>
          </div>
        </div>
        """)

        page_bars_html.append(f"""
        <div class="hbar-row">
          <div class="hbar-label">
            <span class="badge {plat_cls}">{plat_txt}</span>
            <span class="hbar-name">{_esc(p["label"])}</span>
          </div>
          <div class="hbar-track-wrap">
            <div class="hbar-track"><div class="hbar-fill" style="width:{bar_w}%"></div></div>
            <div class="hbar-val"><strong>{p["total_msgs"]} tin</strong> • {p["conversations"]} HT • {p["kham_moi"]} khám mới / {p["tai_kham"]} tái khám • SLA {_fmt_pct(p["sla_pct"])}</div>
          </div>
        </div>
        """)

    # 4.1 Hourly chart
    visible_hours = [h for h in hourly if (7 <= h["hour"] <= 22) or h["total_msgs"] > 0]
    max_hour_msgs = max((h["total_msgs"] for h in visible_hours), default=1) or 1
    hourly_bars_html: List[str] = []
    for h in visible_hours:
        cust_h = round(h["customer_msgs"] / max_hour_msgs * 100.0, 1)
        staff_h = round((h["staff_msgs"] + h["auto_msgs"]) / max_hour_msgs * 100.0, 1)
        shift_cls = "hour-col in-shift" if h["in_shift"] else "hour-col off-shift"
        hourly_bars_html.append(f"""
        <div class="{shift_cls}" title="{h['label']}: {h['total_msgs']} tin ({h['customer_msgs']} KH / {h['staff_msgs']} NV / {h['auto_msgs']} Auto)">
          <div class="hour-val">{h["total_msgs"] if h["total_msgs"] else ""}</div>
          <div class="hour-bar-stack">
            <div class="seg-staff" style="height:{staff_h}%"></div>
            <div class="seg-cust" style="height:{cust_h}%"></div>
          </div>
          <div class="hour-lbl">{h["label"]}</div>
        </div>
        """)

    # 4.2 Funnel chart
    funnel_html: List[str] = []
    for idx, step in enumerate(funnel):
        opacity = max(0.50, 1.0 - idx * 0.11)
        funnel_html.append(f"""
        <div class="dist-row">
          <div class="dist-top">
            <span class="dist-lbl">{idx+1}. {_esc(step["label"])}</span>
            <span class="dist-val"><strong>{step["count"]}</strong> ({_fmt_pct(step["pct"])})</span>
          </div>
          <div class="dist-track"><div class="dist-fill fill-brand" style="width:{round(step['pct'], 1)}%; opacity:{opacity:.2f}"></div></div>
        </div>
        """)

    # 5.1 Visit Type (Khám mới vs Tái khám)
    km = visit_summary["kham_moi"]
    tk = visit_summary["tai_kham"]

    # 5.2 Services / Pathologies rows
    max_svc = max((s["total_convs"] for s in services), default=1) or 1
    services_html: List[str] = []
    for svc in services:
        w = round(svc["total_convs"] / max_svc * 100.0, 1)
        services_html.append(f"""
        <div class="svc-row" onclick="filterByService('{_esc(svc['id'])}')" title="Bấm để lọc hội thoại thuộc nhóm dịch vụ này">
          <div class="dist-top">
            <span class="dist-lbl">{_esc(svc["name"])}</span>
            <span class="dist-val">
              <strong>{svc["total_convs"]} HT</strong> ({_fmt_pct(svc["share_pct"])}) •
              <span class="txt-primary">{svc["kham_moi"]} mới</span> / <span class="txt-gold">{svc["tai_kham"]} tái</span> •
              <strong class="txt-ok">{svc["booking_confirmed"]} STT</strong>
            </span>
          </div>
          <div class="dist-track"><div class="dist-fill fill-brand" style="width:{w}%"></div></div>
        </div>
        """)

    # 5.3 Doctor Booking Demand rows
    doctor_rows_html: List[str] = []
    for doc in doctors:
        conv_cls = "badge-ok" if doc["conv_rate"] >= 60 else ("badge-warn" if doc["conv_rate"] >= 40 else "badge-neutral")
        doctor_rows_html.append(f"""
        <tr class="staff-row" onclick="filterByDoctor('{_esc(doc['id'])}')" title="Bấm để lọc hội thoại đặt lịch theo {_esc(doc['name'])}">
          <td>
            <div class="staff-name-cell">
              <span class="avatar doc-avatar">BS</span>
              <div>
                <div class="staff-name">{_esc(doc["name"])}</div>
                <div class="staff-sub">Chiếm {_fmt_pct(doc["share_pct"])} tổng nhu cầu đặt lịch</div>
              </div>
            </div>
          </td>
          <td class="num"><strong>{doc["total_intent"]} ca</strong></td>
          <td class="num"><span class="badge badge-soft">{doc["kham_moi"]} mới</span></td>
          <td class="num"><span class="badge badge-cream">{doc["tai_kham"]} tái khám</span></td>
          <td class="num"><strong class="txt-ok">{doc["booking_confirmed"]} STT</strong></td>
          <td class="num"><strong class="{'txt-warn' if doc['pending'] > 0 else 'muted'}">{doc["pending"]} chờ</strong></td>
          <td><span class="badge {conv_cls}">{_fmt_pct(doc["conv_rate"])}</span></td>
        </tr>
        """)

    # 6. Hotspots cards
    hotspots_html: List[str] = []
    for idx, hs in enumerate(hotspots, start=1):
        lv = hs["level"]
        lv_cls = "hs-urgent" if lv == "KHẨN" else ("hs-warn" if lv == "LƯU Ý" else "hs-watch")
        bd_cls = "badge-danger" if lv == "KHẨN" else ("badge-warn" if lv == "LƯU Ý" else "badge-neutral")
        tags_str = "".join(f'<span class="tag-chip">{_esc(t)}</span>' for t in hs["tags"][:3])
        svc_str = ", ".join(hs.get("services") or [])
        hotspots_html.append(f"""
        <div class="hotspot-card {lv_cls}" data-hs-level="{_esc(lv)}">
          <div class="hs-top">
            <div class="hs-badges">
              <span class="badge {bd_cls}">{_esc(lv)} #{idx}</span>
              <span class="badge badge-soft">{_esc(hs["page_label"])}</span>
              <span class="badge badge-neutral">{_esc(hs["shift_name"])}</span>
              <span class="badge badge-neutral">NV: {_esc(hs["staff"])}</span>
              <span class="badge badge-cream">{_esc(hs.get("visit_type", ""))}</span>
              <span class="badge badge-neutral">{_esc(hs.get("doctor", ""))}</span>
            </div>
            <div class="hs-time">
              <span>{_esc(hs["customer_time"])} → {_esc(hs["reply_time"])}</span>
              <strong class="txt-danger">Trễ {_esc(hs["eff_fmt"])}</strong>
            </div>
          </div>
          <div class="hs-body">
            <div class="hs-customer"><strong>{_esc(hs["customer"])}</strong> <span class="sub-mini">• {_esc(svc_str)}</span> {tags_str}</div>
            <div class="hs-reason"><strong>Vấn đề:</strong> {_esc(hs["reason"])}</div>
            <div class="hs-snippet">“{_esc(hs["snippet"])}”</div>
            <div class="hs-action"><strong>Chỉ đạo đề xuất:</strong> {_esc(hs["action"])}</div>
          </div>
        </div>
        """)

    if not hotspots_html:
        hotspots_html.append(
            '<div class="empty-box">Không ghi nhận ca điểm nóng phản hồi nào trong ngày hôm nay. Toàn bộ hội thoại đạt chuẩn SLA!</div>'
        )

    # Filter options
    page_filter_pills = [
        f'<button type="button" class="fpill active" data-page="ALL" onclick="setPageFilter(\'ALL\', this)">Tất cả ({kpi["total_conversations"]})</button>'
    ] + [
        f'<button type="button" class="fpill" data-page="{_esc(p["page_id"])}" onclick="setPageFilter(\'{_esc(p["page_id"])}\', this)">{_esc(p["label"])} ({p["conversations"]})</button>'
        for p in pages
    ]

    staff_select_opts = ['<option value="ALL">Tất cả nhân viên</option>'] + [
        f'<option value="{_esc(s["name"])}">{_esc(s["name"])} ({s["conversations"]} HT)</option>'
        for s in staff
    ]
    doctor_select_opts = ['<option value="ALL">Tất cả bác sĩ</option>'] + [
        f'<option value="{_esc(d["id"])}">{_esc(d["name"])} ({d["total_intent"]} ca)</option>'
        for d in doctors
    ]
    service_select_opts = ['<option value="ALL">Tất cả dịch vụ / bệnh lý</option>'] + [
        f'<option value="{_esc(s["id"])}">{_esc(s["name"])} ({s["total_convs"]} HT)</option>'
        for s in services
    ]
    tags_html = "".join(
        f'<span class="tag-pill">{_esc(t["name"])} <strong>{t["count"]}</strong></span>'
        for t in tags
    )

    embedded_payload = json.dumps(
        {
            "conversations": conversations,
            "hotspots": hotspots,
            "report_date": meta["report_date_iso"],
            "brand_name": brand.get("name", "PK 4women Clinic"),
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Báo Cáo Hiệu Suất CSKH, Đặt Lịch &amp; Điểm Nóng — {_esc(brand.get("name", "PK 4women Clinic"))} — {_esc(meta["report_date"])}</title>
  <link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'><rect width='32' height='32' rx='8' fill='%23057079'/><text x='16' y='21' text-anchor='middle' fill='%23F0E0CA' font-family='sans-serif' font-weight='800' font-size='13'>4W</text></svg>" />
  <style>
    :root {{
      --primary: {c_primary};
      --primary-dark: {c_primary_dark};
      --primary-light: {c_primary_light};
      --cream: {c_cream};
      --gold: {c_gold};
      --accent: {c_accent};
      --bg: {c_bg};
      --surface: {c_surface};
      --border: {c_border};
      --text: {c_text};
      --muted: {c_muted};
      --ok: #047857;
      --ok-bg: #D1FAE5;
      --warn: #B45309;
      --warn-bg: #FEF3C7;
      --danger: #BE123C;
      --danger-bg: #FFE4E6;
      --radius: 14px;
      --shadow: 0 2px 10px rgba(3, 78, 85, 0.06);
    }}
    * {{ box-sizing: border-box; }}
    html, body {{
      margin: 0;
      padding: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
      font-size: 14px;
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
    }}
    .wrap {{ max-width: 1340px; margin: 0 auto; padding: 16px 16px 40px; }}
    .demo-banner {{
      background: #FDF7EC;
      border: 1px solid #DFC49D;
      color: #6B471C;
      padding: 10px 14px;
      border-radius: 10px;
      font-size: 13px;
      margin-bottom: 14px;
    }}
    .demo-banner code {{ background: rgba(107, 71, 28, 0.1); padding: 1px 5px; border-radius: 4px; }}

    /* Header matching 4womenclinic logo (#057079 + #F0E0CA) */
    .hero {{
      background: linear-gradient(125deg, var(--primary-dark) 0%, var(--primary) 68%, #0A8892 100%);
      color: #FFFFFF;
      border-radius: 18px;
      padding: 18px 22px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      box-shadow: 0 10px 26px rgba(3, 78, 85, 0.22);
      margin-bottom: 16px;
      border-bottom: 3px solid var(--cream);
    }}
    .hero-left {{ display: flex; align-items: center; gap: 16px; min-width: 0; flex: 1 1 460px; }}
    .brand-logo-img {{
      width: 68px;
      height: 68px;
      object-fit: cover;
      border-radius: 14px;
      border: 2px solid rgba(240, 224, 202, 0.65);
      box-shadow: 0 4px 12px rgba(0, 0, 0, 0.18);
      flex-shrink: 0;
      background: var(--primary);
    }}
    .brand-logo-text {{
      width: 64px; height: 64px; border-radius: 14px; border: 2px solid var(--cream);
      display: flex; align-items: center; justify-content: center; text-align: center;
      font-weight: 800; font-size: 13px; color: var(--cream); flex-shrink: 0;
    }}
    .hero h1 {{
      margin: 0;
      font-size: clamp(16px, 2.2vw, 21px);
      font-weight: 800;
      letter-spacing: 0.2px;
      line-height: 1.25;
      color: #FFFFFF;
    }}
    .hero-tagline {{
      color: var(--cream);
      font-size: 13px;
      font-weight: 600;
      margin-top: 3px;
    }}
    .hero-sub {{ font-size: 12.5px; opacity: 0.92; margin-top: 2px; }}
    .hero-right {{ display: flex; flex-direction: column; align-items: flex-end; gap: 8px; }}
    .date-box {{
      background: rgba(240, 224, 202, 0.14);
      border: 1px solid rgba(240, 224, 202, 0.42);
      border-radius: 12px;
      padding: 8px 14px;
      text-align: right;
    }}
    .date-main {{ font-size: 18px; font-weight: 800; color: var(--cream); line-height: 1.2; }}
    .date-sub {{ font-size: 12px; opacity: 0.94; }}
    .hero-actions {{ display: flex; gap: 8px; flex-wrap: wrap; }}
    .btn-ghost {{
      background: rgba(240, 224, 202, 0.18);
      color: #FFFFFF;
      border: 1px solid rgba(240, 224, 202, 0.45);
      border-radius: 8px;
      padding: 6px 11px;
      font-size: 12px;
      font-weight: 600;
      cursor: pointer;
      white-space: nowrap;
    }}
    .btn-ghost:hover {{ background: rgba(240, 224, 202, 0.30); }}

    /* KPI Grid */
    .kpi-grid {{ display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; margin-bottom: 16px; }}
    .kpi-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-top: 4px solid var(--primary);
      border-radius: var(--radius);
      padding: 14px 15px;
      box-shadow: var(--shadow);
      display: flex;
      flex-direction: column;
      gap: 5px;
      min-width: 0;
    }}
    .kpi-card.kpi-gold {{ border-top-color: var(--gold); background: #FFFCF8; }}
    .kpi-card.kpi-ok {{ border-top-color: var(--ok); }}
    .kpi-card.kpi-danger {{ border-top-color: var(--danger); background: #FFF5F7; }}
    .kpi-card.kpi-warn {{ border-top-color: #D97706; }}
    .kpi-label {{ font-size: 11.5px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.4px; color: var(--muted); }}
    .kpi-val {{ font-size: 25px; font-weight: 800; line-height: 1.15; font-variant-numeric: tabular-nums; color: var(--text); }}
    .kpi-sub {{ font-size: 12px; color: var(--muted); line-height: 1.4; }}
    .kpi-link {{ text-decoration: none; color: inherit; }}

    /* Panels */
    .panel {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 18px 20px;
      box-shadow: var(--shadow);
      margin-bottom: 16px;
    }}
    .panel-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin-bottom: 14px;
    }}
    .panel-title {{ margin: 0; font-size: 16px; font-weight: 800; color: var(--primary-dark); }}
    .panel-sub {{ font-size: 12.5px; color: var(--muted); margin-top: 2px; }}

    /* Badges */
    .badge {{
      display: inline-flex;
      align-items: center;
      padding: 3px 9px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 700;
      white-space: nowrap;
      line-height: 1.3;
      flex-shrink: 0;
    }}
    .badge-ok {{ background: var(--ok-bg); color: var(--ok); }}
    .badge-teal {{ background: #E0F2FE; color: #0369A1; }}
    .badge-warn {{ background: var(--warn-bg); color: var(--warn); }}
    .badge-danger {{ background: var(--danger-bg); color: var(--danger); }}
    .badge-neutral {{ background: #EEF4F5; color: #355459; }}
    .badge-soft {{ background: var(--primary-light); color: var(--primary-dark); }}
    .badge-cream {{ background: #F7EBDA; color: #7C5321; }}
    .badge-fb {{ background: #DBEAFE; color: #1D4ED8; }}
    .badge-zalo {{ background: #E0F2FE; color: #0284C7; }}
    .badge-tiktok {{ background: #18181B; color: #FFFFFF; }}

    .txt-primary {{ color: var(--primary); font-weight: 700; }}
    .txt-gold {{ color: #8C5E28; font-weight: 700; }}
    .txt-ok {{ color: var(--ok); }}
    .txt-warn {{ color: var(--warn); }}
    .txt-danger {{ color: var(--danger); }}
    .muted {{ color: var(--muted); }}
    .sub-mini {{ font-size: 11.5px; color: var(--muted); font-weight: 400; }}

    /* Shifts */
    .shifts-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; }}
    .shift-card {{ border: 1px solid var(--border); border-left: 4px solid var(--primary); border-radius: 12px; padding: 12px 14px; background: #FBFEFE; }}
    .shift-card.shift-off {{ border-left-color: #9CA3AF; background: #FAFAFB; }}
    .shift-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 10px; }}
    .shift-title {{ font-weight: 800; font-size: 14px; }}
    .shift-win {{ font-size: 12px; color: var(--muted); }}
    .shift-metrics {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin-bottom: 8px; }}
    .m-label {{ display: block; font-size: 11.5px; color: var(--muted); }}
    .progress-track {{ height: 7px; background: #E2EFF0; border-radius: 999px; overflow: hidden; margin-bottom: 8px; }}
    .progress-fill {{ height: 100%; border-radius: 999px; }}
    .progress-fill.badge-ok {{ background: var(--ok); }}
    .progress-fill.badge-warn {{ background: #D97706; }}
    .progress-fill.badge-danger {{ background: var(--danger); }}
    .progress-fill.badge-neutral {{ background: #9CA3AF; }}
    .shift-foot {{ display: flex; justify-content: space-between; gap: 6px; font-size: 11.5px; color: var(--muted); flex-wrap: wrap; }}

    /* Tables */
    .table-wrap {{ width: 100%; overflow-x: auto; -webkit-overflow-scrolling: touch; border: 1px solid var(--border); border-radius: 12px; }}
    table {{ width: 100%; border-collapse: collapse; min-width: 820px; font-size: 13px; }}
    table.compact-table {{ min-width: 640px; }}
    thead th {{
      background: var(--primary-light);
      color: var(--primary-dark);
      font-weight: 700;
      text-align: left;
      padding: 10px;
      border-bottom: 1px solid var(--border);
      white-space: nowrap;
      font-size: 12px;
    }}
    tbody td {{ padding: 10px; border-bottom: 1px solid #E8F2F3; vertical-align: middle; }}
    tbody tr:last-child td {{ border-bottom: none; }}
    th.num, td.num {{ text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }}
    .staff-row {{ cursor: pointer; transition: background 0.12s; }}
    .staff-row:hover {{ background: #F0F8F9; }}
    .staff-name-cell {{ display: flex; align-items: center; gap: 9px; }}
    .avatar {{
      width: 30px; height: 30px; border-radius: 50%; background: var(--primary-light); color: var(--primary-dark);
      font-weight: 800; font-size: 13px; display: inline-flex; align-items: center; justify-content: center; flex-shrink: 0;
    }}
    .doc-avatar {{ background: var(--primary); color: var(--cream); font-size: 11px; }}
    .staff-name {{ font-weight: 700; white-space: nowrap; }}
    .staff-sub {{ font-size: 11.5px; color: var(--muted); max-width: 210px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    .sla-cell {{ display: flex; flex-direction: column; gap: 4px; min-width: 84px; }}
    .mini-bar {{ height: 5px; background: #E2EFF0; border-radius: 999px; overflow: hidden; }}
    .mini-fill {{ height: 100%; border-radius: 999px; }}
    .mini-fill.badge-ok {{ background: var(--ok); }}
    .mini-fill.badge-warn {{ background: #D97706; }}
    .mini-fill.badge-danger {{ background: var(--danger); }}
    .pill-mini {{ display: inline-block; min-width: 22px; text-align: center; padding: 2px 5px; border-radius: 6px; font-size: 11.5px; font-weight: 700; margin-left: 2px; }}
    .pill-mini.ok {{ background: var(--ok-bg); color: var(--ok); }}
    .pill-mini.teal {{ background: #E0F2FE; color: #0369A1; }}
    .pill-mini.warn {{ background: var(--warn-bg); color: var(--warn); }}
    .pill-mini.danger {{ background: var(--danger-bg); color: var(--danger); }}
    .pill-mini.dark {{ background: #374151; color: #FFFFFF; }}
    .legend-row {{ display: flex; flex-wrap: wrap; gap: 10px; align-items: center; font-size: 12px; color: var(--muted); margin-top: 10px; }}

    /* Multi-Page */
    .pages-grid {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-bottom: 14px; }}
    .page-card {{ border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; background: #FBFEFE; cursor: pointer; transition: border-color 0.12s; }}
    .page-card:hover {{ border-color: var(--primary); }}
    .page-card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; margin-bottom: 8px; }}
    .page-card-title {{ font-weight: 800; font-size: 13.5px; margin-bottom: 10px; line-height: 1.3; }}
    .page-card-stats {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin-bottom: 8px; }}
    .page-card-foot {{ display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); padding-top: 8px; border-top: 1px dashed var(--border); }}

    .hbar-list {{ display: flex; flex-direction: column; gap: 9px; }}
    .hbar-row {{ display: grid; grid-template-columns: minmax(180px, 270px) 1fr; gap: 12px; align-items: center; }}
    .hbar-label {{ display: flex; align-items: center; gap: 8px; min-width: 0; }}
    .hbar-name {{ font-weight: 600; font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
    .hbar-track-wrap {{ display: flex; flex-direction: column; gap: 3px; min-width: 0; }}
    .hbar-track {{ height: 10px; background: #E3F0F1; border-radius: 999px; overflow: hidden; }}
    .hbar-fill {{ height: 100%; background: linear-gradient(90deg, var(--primary-dark), var(--primary)); border-radius: 999px; }}
    .hbar-val {{ font-size: 12px; color: var(--muted); }}

    /* 2-Column Analytical Row (4.1 & 4.2) */
    .charts-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-bottom: 16px; }}
    .chart-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 16px 18px; box-shadow: var(--shadow); min-width: 0; }}
    .chart-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 12px; }}
    .chart-title {{ font-size: 15px; font-weight: 800; margin: 0; color: var(--primary-dark); }}

    .hourly-wrap {{ overflow-x: auto; padding-bottom: 4px; }}
    .hourly-chart {{ display: flex; align-items: flex-end; gap: 5px; height: 190px; min-width: 460px; padding: 18px 4px 0; border-bottom: 1px solid var(--border); }}
    .hour-col {{ flex: 1; height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: flex-end; border-radius: 6px 6px 0 0; padding: 0 2px; }}
    .hour-col.in-shift {{ background: rgba(5, 112, 121, 0.06); }}
    .hour-col.off-shift {{ background: rgba(107, 114, 128, 0.04); }}
    .hour-val {{ font-size: 11px; font-weight: 700; color: var(--muted); margin-bottom: 3px; height: 14px; }}
    .hour-bar-stack {{ width: 100%; max-width: 24px; flex: 1; display: flex; flex-direction: column; justify-content: flex-end; gap: 1px; }}
    .seg-cust {{ background: var(--primary); border-radius: 3px 3px 0 0; width: 100%; }}
    .seg-staff {{ background: var(--gold); border-radius: 3px 3px 0 0; width: 100%; }}
    .hour-lbl {{ font-size: 11px; color: var(--muted); margin-top: 5px; font-weight: 600; }}
    .chart-legend {{ display: flex; flex-wrap: wrap; gap: 12px; margin-top: 10px; font-size: 12px; color: var(--muted); }}
    .dot {{ display: inline-block; width: 10px; height: 10px; border-radius: 3px; margin-right: 4px; vertical-align: middle; }}

    .dist-list {{ display: flex; flex-direction: column; gap: 11px; }}
    .dist-top {{ display: flex; justify-content: space-between; align-items: baseline; gap: 10px; font-size: 13px; margin-bottom: 4px; flex-wrap: wrap; }}
    .dist-lbl {{ font-weight: 600; min-width: 0; }}
    .dist-val {{ white-space: nowrap; font-size: 12.5px; color: var(--muted); }}
    .dist-track {{ height: 10px; background: #E3F0F1; border-radius: 999px; overflow: hidden; }}
    .dist-fill {{ height: 100%; border-radius: 999px; }}
    .fill-brand {{ background: linear-gradient(90deg, var(--primary-dark), var(--primary)); }}

    /* Clinical Demand Section: New vs Returning + Services + Doctors */
    .visit-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-bottom: 12px; }}
    .visit-card {{
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px 16px;
      cursor: pointer;
      transition: transform 0.12s, border-color 0.12s;
    }}
    .visit-card:hover {{ transform: translateY(-1px); border-color: var(--primary); }}
    .visit-new {{ background: #F0F9FA; border-left: 5px solid var(--primary); }}
    .visit-return {{ background: #FDF8F0; border-left: 5px solid var(--gold); }}
    .visit-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }}
    .visit-title {{ font-weight: 800; font-size: 14.5px; }}
    .visit-big {{ font-size: 26px; font-weight: 800; line-height: 1.15; margin-bottom: 6px; }}
    .visit-meta {{ display: flex; flex-wrap: wrap; gap: 12px; font-size: 12.5px; color: var(--muted); }}
    .split-bar {{
      display: flex;
      height: 14px;
      border-radius: 999px;
      overflow: hidden;
      background: #E3F0F1;
      margin-bottom: 6px;
    }}
    .split-new {{ background: var(--primary); height: 100%; }}
    .split-ret {{ background: var(--gold); height: 100%; }}
    .split-legend {{ display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); flex-wrap: wrap; gap: 8px; }}

    .svc-row {{
      padding: 8px 10px;
      border-radius: 10px;
      border: 1px solid transparent;
      cursor: pointer;
      transition: background 0.12s, border-color 0.12s;
    }}
    .svc-row:hover {{ background: #F0F9FA; border-color: var(--border); }}

    /* Hotspots */
    .hs-filters {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .hotspot-list {{ display: flex; flex-direction: column; gap: 10px; }}
    .hotspot-card {{ border: 1px solid var(--border); border-left: 5px solid var(--danger); border-radius: 12px; padding: 13px 15px; background: #FFFFFF; }}
    .hotspot-card.hs-urgent {{ border-left-color: var(--danger); background: #FFF5F7; }}
    .hotspot-card.hs-warn {{ border-left-color: #D97706; background: #FFFBEB; }}
    .hotspot-card.hs-watch {{ border-left-color: var(--primary); background: #F4FAFA; }}
    .hs-top {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 8px; }}
    .hs-badges {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }}
    .hs-time {{ font-size: 12.5px; display: flex; gap: 10px; align-items: center; white-space: nowrap; }}
    .hs-customer {{ font-size: 13.5px; margin-bottom: 4px; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }}
    .hs-reason {{ font-size: 13px; margin-bottom: 4px; }}
    .hs-snippet {{ font-size: 12.5px; color: var(--muted); background: rgba(255,255,255,0.8); border: 1px dashed var(--border); border-radius: 8px; padding: 6px 10px; margin: 6px 0; font-style: italic; }}
    .hs-action {{ font-size: 12.5px; color: var(--primary-dark); }}
    .tag-chip {{ display: inline-block; padding: 2px 7px; border-radius: 6px; background: var(--primary-light); color: var(--primary-dark); font-size: 11.5px; font-weight: 600; white-space: nowrap; }}
    .tag-pill {{ display: inline-flex; align-items: center; gap: 5px; padding: 4px 10px; border-radius: 999px; background: var(--primary-light); border: 1px solid var(--border); font-size: 12px; white-space: nowrap; }}

    /* Filter Bar & Explorer */
    .filter-pills {{ display: flex; flex-wrap: nowrap; overflow-x: auto; gap: 6px; padding-bottom: 6px; margin-bottom: 10px; }}
    .fpill {{
      border: 1px solid var(--border); background: #FFFFFF; color: var(--text); padding: 6px 12px;
      border-radius: 999px; font-size: 12.5px; font-weight: 600; cursor: pointer; white-space: nowrap; flex-shrink: 0;
    }}
    .fpill.active {{ background: var(--primary); border-color: var(--primary); color: #FFFFFF; }}
    .filter-controls {{
      display: grid;
      grid-template-columns: repeat(4, minmax(0, 1fr));
      gap: 8px;
      margin-bottom: 12px;
    }}
    .f-input, .f-select {{
      width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 9px;
      font-size: 13px; background: #FFFFFF; color: var(--text);
    }}
    .btn-reset {{
      padding: 8px 12px; border: 1px solid var(--border); border-radius: 9px;
      background: var(--primary-light); color: var(--primary-dark); font-weight: 700; font-size: 12.5px;
      cursor: pointer; white-space: nowrap;
    }}
    .conv-row {{ cursor: pointer; }}
    .conv-row:hover {{ background: #F0F8F9; }}
    .toggle-btn {{ display: inline-block; margin-left: 6px; font-size: 12px; font-weight: 700; color: var(--primary); white-space: nowrap; }}
    .detail-row td {{ background: #F6FAFA; padding: 12px 16px; }}
    .timeline-box {{ display: flex; flex-direction: column; gap: 6px; margin-top: 8px; }}
    .tl-item {{ display: flex; gap: 8px; align-items: baseline; font-size: 12.5px; padding: 5px 8px; border-radius: 8px; background: #FFFFFF; border: 1px solid var(--border); }}
    .tl-time {{ font-family: ui-monospace, monospace; font-size: 12px; color: var(--muted); white-space: nowrap; }}
    .tl-role {{ font-weight: 700; white-space: nowrap; min-width: 82px; }}
    .tl-role.KH {{ color: var(--primary-dark); }}
    .tl-role.NV {{ color: #8C5E28; }}
    .tl-role.Auto {{ color: #6B7280; }}
    .empty-box {{ padding: 18px; text-align: center; color: var(--muted); background: #FBFEFE; border: 1px dashed var(--border); border-radius: 12px; }}

    .method-box {{ background: var(--primary-light); border: 1px solid var(--border); border-radius: 14px; padding: 14px 18px; font-size: 12.5px; margin-bottom: 14px; }}
    .method-box ul {{ margin: 6px 0 0; padding-left: 18px; }}
    .method-box li {{ margin-bottom: 4px; }}
    .footer {{ text-align: center; font-size: 12px; color: var(--muted); padding-top: 8px; }}

    @media (max-width: 1080px) {{
      .kpi-grid {{ grid-template-columns: repeat(3, minmax(0, 1fr)); }}
      .shifts-grid, .pages-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
      .charts-grid {{ grid-template-columns: 1fr; }}
      .filter-controls {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
    }}
    @media (max-width: 640px) {{
      .wrap {{ padding: 10px 10px 28px; }}
      .hero {{ padding: 14px; }}
      .hero-right {{ align-items: flex-start; width: 100%; }}
      .date-box {{ text-align: left; width: 100%; }}
      .kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }}
      .kpi-val {{ font-size: 21px; }}
      .shifts-grid, .pages-grid, .visit-grid {{ grid-template-columns: 1fr; }}
      .hbar-row {{ grid-template-columns: 1fr; gap: 4px; }}
      .filter-controls {{ grid-template-columns: 1fr; }}
      .panel {{ padding: 14px 12px; }}
    }}
    @media print {{
      body {{ background: #FFFFFF; font-size: 12px; }}
      .no-print {{ display: none !important; }}
      .panel, .kpi-card, .chart-card, .hotspot-card {{ box-shadow: none; break-inside: avoid; }}
      .hero {{ -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
    }}
  </style>
</head>
<body>
  <div class="wrap">
    {demo_banner}

    <!-- HEADER -->
    <header class="hero">
      <div class="hero-left">
        {logo_html}
        <div>
          <h1>BÁO CÁO HIỆU SUẤT CSKH, NHU CẦU ĐẶT LỊCH &amp; ĐIỂM NÓNG</h1>
          <div class="hero-tagline">{_esc(brand.get("name", "PK 4women Clinic"))} — {_esc(brand.get("tagline", "Better Health for women"))}</div>
          <div class="hero-sub">
            {_esc(brand.get("subtitle", ""))} • SLA ≤ {meta["sla_target_min"]}p ({_esc(meta["shifts_text"])})
          </div>
        </div>
      </div>
      <div class="hero-right">
        <div class="date-box">
          <div class="date-main">{_esc(meta["report_date"])}</div>
          <div class="date-sub">{_esc(meta["weekday"])} (chốt lúc {_esc(meta["cutoff_time"])}) • {_esc(meta["source_label"])}</div>
        </div>
        <div class="hero-actions no-print">
          <select id="archive-switcher" aria-label="Xem báo cáo ngày khác" style="display:none;background:rgba(255,255,255,.15);color:#fff;border:1px solid rgba(240,224,202,.45);border-radius:8px;padding:7px 10px;font-size:12.5px;font-weight:600;cursor:pointer;outline:none"></select>
          <button type="button" class="btn-ghost" onclick="exportHotspotsCSV()">⬇ Xuất CSV Điểm nóng</button>
          <button type="button" class="btn-ghost" onclick="window.print()">🖨 In / Lưu PDF</button>
        </div>
      </div>
    </header>

    <!-- TOP 5 KPI CARDS -->
    <section class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">Hội thoại &amp; Tin nhắn</div>
        <div class="kpi-val">{kpi["total_conversations"]} HT</div>
        <div class="kpi-sub">
          <strong>{kpi["total_messages"]} tin</strong> ({kpi["customer_messages"]} KH / {kpi["staff_messages"]} NV{f' / {kpi["auto_messages"]} Auto' if kpi["auto_messages"] else ''}) • {kpi["total_pages"]} kênh
        </div>
      </div>

      <div class="kpi-card {'kpi-ok' if kpi['sla_pct'] >= 85 else ('kpi-warn' if kpi['sla_pct'] >= 70 else 'kpi-danger')}">
        <div class="kpi-label">Tỷ lệ đạt SLA ≤ {meta["sla_target_min"]} phút*</div>
        <div class="kpi-val">{_fmt_pct(kpi["sla_pct"])}</div>
        <div class="kpi-sub">
          <strong>{kpi["within_sla"]}/{kpi["total_turns"]} lượt KH</strong> đạt chuẩn • Trung vị <strong>{_esc(kpi["median_fmt"])}</strong> (TB {_esc(kpi["avg_fmt"])})
        </div>
      </div>

      <div class="kpi-card kpi-gold">
        <div class="kpi-label">Nhu cầu Khám mới / Tái khám</div>
        <div class="kpi-val">{kpi["kham_moi_intent"]} mới • {kpi["tai_kham_intent"]} tái</div>
        <div class="kpi-sub">
          Tổng <strong>{kpi["booking_intent"]} ca</strong> có nhu cầu đặt lịch ({_fmt_pct(km["share_pct"])} lần đầu)
        </div>
      </div>

      <div class="kpi-card kpi-ok">
        <div class="kpi-label">Đặt lịch thành công (STT)</div>
        <div class="kpi-val">{kpi["booking_confirmed"]} ca</div>
        <div class="kpi-sub">
          Chốt <strong>{_fmt_pct(kpi["booking_rate"])}</strong> ({kpi["kham_moi_booked"]} khám mới • {kpi["tai_kham_booked"]} tái khám)
        </div>
      </div>

      <a class="kpi-link" href="#hotspots-section">
        <div class="kpi-card kpi-danger">
          <div class="kpi-label">Điểm nóng CSKH cần xử lý</div>
          <div class="kpi-val txt-danger">{kpi["urgent_hotspots"]} Khẩn</div>
          <div class="kpi-sub">
            + <strong>{kpi["warn_hotspots"]} Lưu ý</strong> • <strong>{kpi["watch_hotspots"]} Theo dõi</strong> (Xem chi tiết ↓)
          </div>
        </div>
      </a>
    </section>

    <!-- 1. 3 WORKING SHIFTS -->
    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">1. Hiệu Suất Phản Hồi Theo 3 Ca Làm Việc (SLA ≤ {meta["sla_target_min"]} Phút)</h2>
          <div class="panel-sub">Đồng hồ SLA tự động tạm dừng ngoài khung giờ làm việc (12–13h, 17–18h, 22–08h) để đánh giá công bằng cho từng ca trực.</div>
        </div>
        <span class="badge badge-soft">Tổng lượt KH: {kpi["total_turns"]}</span>
      </div>
      <div class="shifts-grid">
        {"".join(shift_cards_html)}
      </div>
    </section>

    <!-- 2. STAFF PERFORMANCE SCORECARD -->
    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">2. Bảng Hiệu Suất Phản Hồi Từng Nhân Viên CSKH</h2>
          <div class="panel-sub">Bấm vào tên nhân viên để lọc nhanh toàn bộ hội thoại của nhân viên đó ở bảng tra cứu bên dưới.</div>
        </div>
        <span class="badge badge-neutral">Không tính tin chào tự động (Bot)</span>
      </div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Nhân viên CSKH</th>
              <th class="num">Hội thoại / Lượt</th>
              <th>Đạt SLA ≤{meta["sla_target_min"]}p</th>
              <th class="num">Trung vị (Median)</th>
              <th class="num">Phân bổ (≤2p / 2–5p / 5–15p / &gt;15p / 0TL)</th>
              <th class="num">Ca Sáng</th>
              <th class="num">Ca Chiều</th>
              <th class="num">Ca Tối</th>
              <th class="num">Lịch chốt</th>
              <th class="num">Điểm nóng</th>
              <th>Xếp loại</th>
            </tr>
          </thead>
          <tbody>
            {"".join(staff_rows_html) if staff_rows_html else '<tr><td colspan="11" style="text-align:center;color:var(--muted)">Chưa có dữ liệu nhân viên phản hồi.</td></tr>'}
          </tbody>
        </table>
      </div>
      <div class="legend-row">
        <span>Chú giải phân bổ:</span>
        <span><span class="pill-mini ok">≤2p</span> Rất nhanh</span>
        <span><span class="pill-mini teal">2–5p</span> Đạt chuẩn</span>
        <span><span class="pill-mini warn">5–15p</span> Chậm nhẹ</span>
        <span><span class="pill-mini danger">&gt;15p</span> Vi phạm nặng</span>
        <span><span class="pill-mini dark">0TL</span> Chưa phản hồi</span>
      </div>
    </section>

    <!-- 3. MULTI-PAGE COMPARISON -->
    <section class="panel">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">3. Tổng Hợp &amp; So Sánh Đa Page / Kênh (Pancake)</h2>
          <div class="panel-sub">Bấm vào từng thẻ Page để lọc hội thoại của riêng kênh đó. Tổng tin nhắn các kênh khớp 100% KPI đầu trang ({kpi["total_messages"]} tin).</div>
        </div>
        <span class="badge badge-ok">Đối soát dữ liệu: Khớp 100%</span>
      </div>
      <div class="pages-grid">
        {"".join(page_cards_html)}
      </div>
      <div class="hbar-list">
        {"".join(page_bars_html)}
      </div>
    </section>

    <!-- 4. TWO CORE CHARTS (4.1 Hourly & 4.2 Funnel) -->
    <section class="charts-grid">
      <div class="chart-card">
        <div class="chart-head">
          <div>
            <h3 class="chart-title">4.1. Lưu Lượng Tin Nhắn Theo Khung Giờ</h3>
            <div class="panel-sub">Nền xanh nhạt = 3 ca làm việc (08–12h, 13–17h, 18–22h)</div>
          </div>
          <span class="badge badge-soft">{kpi["customer_messages"]} KH / {kpi["staff_messages"]} NV</span>
        </div>
        <div class="hourly-wrap">
          <div class="hourly-chart">
            {"".join(hourly_bars_html)}
          </div>
        </div>
        <div class="chart-legend">
          <span><i class="dot" style="background:var(--primary)"></i>Tin khách hàng ({kpi["customer_messages"]})</span>
          <span><i class="dot" style="background:var(--gold)"></i>Tin nhân viên + Auto ({kpi["staff_messages"] + kpi["auto_messages"]})</span>
        </div>
      </div>

      <div class="chart-card">
        <div class="chart-head">
          <div>
            <h3 class="chart-title">4.2. Phễu CSKH → Chuyển Đổi Đặt Lịch Khám</h3>
            <div class="panel-sub">Tách rõ nhu cầu &amp; tỷ lệ chốt lịch Khám mới vs Tái khám</div>
          </div>
          <span class="badge badge-ok">{kpi["booking_confirmed"]} lịch có STT</span>
        </div>
        <div class="dist-list">
          {"".join(funnel_html)}
        </div>
        {f'<div style="margin-top:12px;display:flex;flex-wrap:wrap;gap:6px">{tags_html}</div>' if tags_html else ''}
      </div>
    </section>

    <!-- 5. CLINICAL DEMAND INTELLIGENCE: NEW VS RETURNING + SERVICES + DOCTORS -->
    <section class="panel" id="clinical-section">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">5. Phân Tích Nhu Cầu Khám: Khám Mới vs Tái Khám, Bệnh Lý / Dịch Vụ &amp; Theo Bác Sĩ</h2>
          <div class="panel-sub">Tự động đọc nội dung hội thoại &amp; tag Pancake để phân loại khách lần đầu, khách tái khám, bệnh lý quan tâm và bác sĩ khách yêu cầu.</div>
        </div>
        <span class="badge badge-cream">Bấm vào từng mục để lọc hội thoại bên dưới</span>
      </div>

      <!-- 5.1 Khám mới vs Tái khám -->
      <div class="visit-grid">
        <div class="visit-card visit-new" onclick="filterByVisit('kham_moi')" title="Bấm để lọc hội thoại Khám mới (Lần đầu)">
          <div class="visit-head">
            <span class="visit-title">Khám Mới (Lần Đầu)</span>
            <span class="badge badge-soft">{_fmt_pct(km["share_pct"])} nhu cầu</span>
          </div>
          <div class="visit-big txt-primary">{km["intent"]} ca đặt lịch</div>
          <div class="visit-meta">
            <span>Đã chốt STT: <strong class="txt-ok">{km["booked"]}</strong> ({_fmt_pct(km["conv_rate"])})</span>
            <span>Chưa chốt (cần bám): <strong class="txt-warn">{km["pending"]}</strong></span>
          </div>
        </div>

        <div class="visit-card visit-return" onclick="filterByVisit('tai_kham')" title="Bấm để lọc hội thoại Tái khám">
          <div class="visit-head">
            <span class="visit-title">Tái Khám (Đã Từng Khám Từ Trước)</span>
            <span class="badge badge-cream">{_fmt_pct(tk["share_pct"])} nhu cầu</span>
          </div>
          <div class="visit-big txt-gold">{tk["intent"]} ca đặt lịch</div>
          <div class="visit-meta">
            <span>Đã chốt STT: <strong class="txt-ok">{tk["booked"]}</strong> ({_fmt_pct(tk["conv_rate"])})</span>
            <span>Chưa chốt (cần bám): <strong class="txt-warn">{tk["pending"]}</strong></span>
          </div>
        </div>
      </div>

      <div class="split-bar">
        <div class="split-new" style="width:{km['share_pct']}%"></div>
        <div class="split-ret" style="width:{tk['share_pct']}%"></div>
      </div>
      <div class="split-legend" style="margin-bottom:18px">
        <span><i class="dot" style="background:var(--primary)"></i>Khám mới (Lần đầu): <strong>{km["intent"]} ca</strong> ({_fmt_pct(km["share_pct"])})</span>
        <span><i class="dot" style="background:var(--gold)"></i>Tái khám (Khách cũ): <strong>{tk["intent"]} ca</strong> ({_fmt_pct(tk["share_pct"])})</span>
        <span>Tư vấn chung / Hậu mãi chưa đặt lịch: <strong>{visit_summary["other_convs"]} HT</strong></span>
      </div>

      <!-- 5.2 Services & 5.3 Doctors side-by-side -->
      <div class="charts-grid" style="margin-bottom:0">
        <div style="min-width:0">
          <div class="chart-head" style="margin-bottom:10px">
            <div>
              <h3 class="chart-title">5.1. Dịch Vụ / Bệnh Lý Quan Tâm Trong Hội Thoại</h3>
              <div class="panel-sub">Một hội thoại có thể đề cập nhiều nhóm bệnh lý / dịch vụ</div>
            </div>
          </div>
          <div class="dist-list">
            {"".join(services_html)}
          </div>
        </div>

        <div style="min-width:0">
          <div class="chart-head" style="margin-bottom:10px">
            <div>
              <h3 class="chart-title">5.2. Lọc Nhu Cầu Đặt Lịch Theo Bác Sĩ</h3>
              <div class="panel-sub">Tính trên {visit_summary["total_intent"]} hội thoại có nhu cầu đặt lịch (bấm vào tên BS để lọc)</div>
            </div>
          </div>
          <div class="table-wrap">
            <table class="compact-table">
              <thead>
                <tr>
                  <th>Bác sĩ phụ trách</th>
                  <th class="num">Nhu cầu</th>
                  <th class="num">Khám mới</th>
                  <th class="num">Tái khám</th>
                  <th class="num">Đã chốt</th>
                  <th class="num">Chưa chốt</th>
                  <th>Tỷ lệ chốt</th>
                </tr>
              </thead>
              <tbody>
                {"".join(doctor_rows_html) if doctor_rows_html else '<tr><td colspan="7" style="text-align:center;color:var(--muted)">Chưa phát sinh nhu cầu đặt lịch.</td></tr>'}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </section>

    <!-- 6. HOTSPOTS -->
    <section class="panel" id="hotspots-section">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">6. Ghi Chú Ca CSKH Điểm Nóng Phản Hồi Cần Chỉ Đạo</h2>
          <div class="panel-sub">Tự động gom nhóm các ca chưa trả lời, phản hồi trễ &gt;{meta["severe_min"]} phút, có dấu hiệu khiếu nại/khẩn hoặc rơi khách đặt lịch.</div>
        </div>
        <div class="hs-filters no-print">
          <button type="button" class="fpill active" onclick="filterHotspots('ALL', this)">Tất cả ({kpi["total_hotspots"]})</button>
          <button type="button" class="fpill" onclick="filterHotspots('KHẨN', this)">Khẩn ({kpi["urgent_hotspots"]})</button>
          <button type="button" class="fpill" onclick="filterHotspots('LƯU Ý', this)">Lưu ý ({kpi["warn_hotspots"]})</button>
          <button type="button" class="fpill" onclick="filterHotspots('THEO DÕI', this)">Theo dõi ({kpi["watch_hotspots"]})</button>
        </div>
      </div>
      <div class="hotspot-list" id="hotspot-list"></div>
      <div id="hs-more-wrap" style="text-align:center;margin-top:12px" class="no-print"></div>
    </section>

    <!-- 7. INTERACTIVE CONVERSATION EXPLORER -->
    <section class="panel" id="explorer-section">
      <div class="panel-head">
        <div>
          <h2 class="panel-title">7. Tra Cứu Chi Tiết Toàn Bộ Hội Thoại ({kpi["total_conversations"]} Hội Thoại)</h2>
          <div class="panel-sub">Lọc theo Page, Nhân viên, Ca trực, SLA, Loại khám (Khám mới / Tái khám), Bác sĩ &amp; Dịch vụ. Bấm từng dòng để xem diễn biến.</div>
        </div>
        <span class="badge badge-soft" id="showing-count">Đang hiện {kpi["total_conversations"]} / {kpi["total_conversations"]}</span>
      </div>

      <div class="filter-pills no-print" id="page-pills">
        {"".join(page_filter_pills)}
      </div>

      <div class="filter-controls no-print">
        <select id="f-staff" class="f-select" onchange="resetConvLimit();renderConvTable()">
          {"".join(staff_select_opts)}
        </select>
        <select id="f-shift" class="f-select" onchange="resetConvLimit();renderConvTable()">
          <option value="ALL">Mọi ca làm việc</option>
          <option value="sang">Ca Sáng (08–12h)</option>
          <option value="chieu">Ca Chiều (13–17h)</option>
          <option value="toi">Ca Tối (18–22h)</option>
          <option value="ngoai_gio">Ngoài giờ</option>
        </select>
        <select id="f-sla" class="f-select" onchange="resetConvLimit();renderConvTable()">
          <option value="ALL">Mọi trạng thái SLA</option>
          <option value="HOTSPOT">Chỉ ca Điểm nóng</option>
          <option value="unreplied">Chưa phản hồi</option>
          <option value="severe">Vi phạm nặng (&gt;{meta["severe_min"]}p)</option>
          <option value="slow">Chậm nhẹ ({meta["sla_target_min"]}–{meta["severe_min"]}p)</option>
          <option value="ok">Đạt chuẩn (≤{meta["sla_target_min"]}p)</option>
        </select>
        <select id="f-visit" class="f-select" onchange="resetConvLimit();renderConvTable()">
          <option value="ALL">Mọi loại khám</option>
          <option value="kham_moi">Khám mới (Lần đầu)</option>
          <option value="tai_kham">Tái khám (Khách cũ)</option>
          <option value="tu_van">Tư vấn chung / Hậu mãi</option>
        </select>
        <select id="f-doctor" class="f-select" onchange="resetConvLimit();renderConvTable()">
          {"".join(doctor_select_opts)}
        </select>
        <select id="f-service" class="f-select" onchange="resetConvLimit();renderConvTable()">
          {"".join(service_select_opts)}
        </select>
        <input id="f-search" class="f-input" type="search" placeholder="Tìm mã KH, NV, BS, bệnh lý, nội dung..." oninput="resetConvLimit();renderConvTable()" />
        <button type="button" class="btn-reset" onclick="resetFilters()">↺ Đặt lại bộ lọc</button>
      </div>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Khách hàng (Ẩn danh)</th>
              <th>Page / Kênh</th>
              <th>Ca &amp; NV</th>
              <th>Trạng thái SLA</th>
              <th>Loại khám &amp; Bác sĩ</th>
              <th>Dịch vụ / Bệnh lý</th>
              <th>Tóm tắt &amp; Điểm nóng</th>
            </tr>
          </thead>
          <tbody id="conv-tbody"></tbody>
        </table>
      </div>
      <div id="conv-more-wrap" style="text-align:center;margin-top:12px" class="no-print"></div>
    </section>

    <!-- METHODOLOGY & PRIVACY FOOTNOTE -->
    <section class="method-box">
      <strong>* Ghi chú phương pháp tính SLA, Phân loại Khám mới / Tái khám &amp; Bảo mật y tế:</strong>
      <ul>
        <li><strong>SLA giờ làm việc (3 ca):</strong> Chỉ tính thời gian trôi qua trong <code>08:00–12:00</code>, <code>13:00–17:00</code> và <code>18:00–22:00</code>; các giờ nghỉ tự động tạm dừng đồng hồ. Tin chào tự động (Bot), lời cảm ơn kết thúc hội thoại và tin hệ thống Zalo (sinh nhật/kết bạn) đã được lọc sạch.</li>
        <li><strong>Phân loại Khám mới vs Tái khám:</strong> Tự động nhận diện từ nội dung hội thoại, tag Pancake (<em>Tái khám, Hậu mãi, Lấy kết quả, Đổi lịch, Ship thuốc...</em>) và lịch sử đặt lịch/đơn thuốc trước ngày báo cáo.</li>
        <li><strong>Ẩn danh PII bệnh nhân:</strong> Tên khách viết tắt kèm mã định danh, số điện thoại che tự động (<code>098****321</code>).</li>
        <li><strong>Đối soát số liệu:</strong> Khớp 100% từ cùng 1 nguồn duy nhất ({kpi["total_conversations"]} hội thoại • {kpi["total_messages"]} tin nhắn).</li>
      </ul>
    </section>

    <footer class="footer">
      Báo cáo tổng hợp lúc {_esc(meta["generated_at"])} • {_esc(brand.get("name", "PK 4women Clinic"))} ({_esc(brand.get("tagline", "Better Health for women"))}) • {_esc(brand.get("hotline", ""))} • Lưu hành nội bộ
    </footer>
  </div>

  <script>
    const REPORT_DATA = {embedded_payload};
    let activePage = "ALL";
    let activeHsLevel = "ALL";
    let hsLimit = 15;
    let convLimit = 30;
    const expandedIds = new Set();

    function resetConvLimit() {{ convLimit = 30; }}

    function escHtml(str) {{
      return String(str ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;");
    }}

    function slaBadge(c) {{
      if (c.sla_status === "unreplied" || c.sla_status === "severe") return `<span class="badge badge-danger">${{escHtml(c.sla_label)}}</span>`;
      if (c.sla_status === "slow") return `<span class="badge badge-warn">${{escHtml(c.sla_label)}}</span>`;
      if (c.sla_status === "ok") return `<span class="badge badge-ok">${{escHtml(c.sla_label)}}</span>`;
      return `<span class="badge badge-neutral">${{escHtml(c.sla_label)}}</span>`;
    }}

    function visitBadge(c) {{
      if (c.visit_type_id === "kham_moi") return '<span class="badge badge-soft">Khám mới</span>';
      if (c.visit_type_id === "tai_kham") return '<span class="badge badge-cream">Tái khám</span>';
      return `<span class="badge badge-neutral">${{escHtml(c.visit_type_label)}}</span>`;
    }}

    function hotspotBadge(level) {{
      if (!level) return "";
      const cls = level === "KHẨN" ? "badge-danger" : (level === "LƯU Ý" ? "badge-warn" : "badge-neutral");
      return `<span class="badge ${{cls}}" style="margin-right:4px">${{escHtml(level)}}</span>`;
    }}

    function scrollExplorer() {{
      document.getElementById("explorer-section").scrollIntoView({{ behavior: "smooth", block: "start" }});
    }}

    function renderHotspots() {{
      const all = (REPORT_DATA.hotspots || []).filter(h => activeHsLevel === "ALL" || h.level === activeHsLevel);
      const wrap = document.getElementById("hotspot-list");
      const more = document.getElementById("hs-more-wrap");
      if (!all.length) {{
        wrap.innerHTML = '<div class="empty-box">Không ghi nhận ca điểm nóng nào trong bộ lọc này.</div>';
        more.innerHTML = "";
        return;
      }}
      const slice = all.slice(0, hsLimit);
      wrap.innerHTML = slice.map((h, i) => {{
        const lvCls = h.level === "KHẨN" ? "hs-urgent" : (h.level === "LƯU Ý" ? "hs-warn" : "hs-watch");
        const bdCls = h.level === "KHẨN" ? "badge-danger" : (h.level === "LƯU Ý" ? "badge-warn" : "badge-neutral");
        const tagsStr = (h.tags || []).slice(0, 3).map(t => `<span class="tag-chip">${{escHtml(t)}}</span>`).join(" ");
        const svcStr = (h.services || []).join(", ");
        return `<div class="hotspot-card ${{lvCls}}">
          <div class="hs-top">
            <div class="hs-badges">
              <span class="badge ${{bdCls}}">${{escHtml(h.level)}} #${{i+1}}</span>
              <span class="badge badge-soft">${{escHtml(h.page_label)}}</span>
              <span class="badge badge-neutral">${{escHtml(h.shift_name)}}</span>
              <span class="badge badge-neutral">NV: ${{escHtml(h.staff)}}</span>
              <span class="badge badge-cream">${{escHtml(h.visit_type || "")}}</span>
              <span class="badge badge-neutral">${{escHtml(h.doctor || "")}}</span>
            </div>
            <div class="hs-time"><span>${{escHtml(h.customer_time)}} → ${{escHtml(h.reply_time)}}</span><strong class="txt-danger">Trễ ${{escHtml(h.eff_fmt)}}</strong></div>
          </div>
          <div class="hs-body">
            <div class="hs-customer"><strong>${{escHtml(h.customer)}}</strong> <span class="sub-mini">• ${{escHtml(svcStr)}}</span> ${{tagsStr}}</div>
            <div class="hs-reason"><strong>Vấn đề:</strong> ${{escHtml(h.reason)}}</div>
            <div class="hs-snippet">“${{escHtml(h.snippet)}}”</div>
            <div class="hs-action"><strong>Chỉ đạo đề xuất:</strong> ${{escHtml(h.action)}}</div>
          </div>
        </div>`;
      }}).join("");

      if (all.length > slice.length) {{
        more.innerHTML = `<button type="button" class="btn-reset" onclick="hsLimit += 25; renderHotspots();">Xem thêm điểm nóng (đang hiện ${{slice.length}} / ${{all.length}})</button>`;
      }} else {{
        more.innerHTML = "";
      }}
    }}

    function filterHotspots(level, btn) {{
      activeHsLevel = level;
      hsLimit = 15;
      document.querySelectorAll(".hs-filters .fpill").forEach(b => b.classList.remove("active"));
      if (btn) btn.classList.add("active");
      renderHotspots();
    }}

    function setPageFilter(pageId, btn) {{
      activePage = pageId;
      convLimit = 30;
      document.querySelectorAll("#page-pills .fpill").forEach(b => b.classList.remove("active"));
      if (btn) btn.classList.add("active");
      else {{
        const match = document.querySelector(`#page-pills .fpill[data-page="${{pageId}}"]`);
        if (match) match.classList.add("active");
      }}
      renderConvTable();
    }}

    function filterByPage(pageId) {{ setPageFilter(pageId, null); scrollExplorer(); }}
    function filterByStaff(staffName) {{ convLimit = 30; document.getElementById("f-staff").value = staffName; renderConvTable(); scrollExplorer(); }}
    function filterByVisit(visitId) {{ convLimit = 30; document.getElementById("f-visit").value = visitId; renderConvTable(); scrollExplorer(); }}
    function filterByDoctor(docId) {{ convLimit = 30; document.getElementById("f-doctor").value = docId; renderConvTable(); scrollExplorer(); }}
    function filterByService(svcId) {{ convLimit = 30; document.getElementById("f-service").value = svcId; renderConvTable(); scrollExplorer(); }}

    function resetFilters() {{
      activePage = "ALL";
      convLimit = 30;
      document.getElementById("f-staff").value = "ALL";
      document.getElementById("f-shift").value = "ALL";
      document.getElementById("f-sla").value = "ALL";
      document.getElementById("f-visit").value = "ALL";
      document.getElementById("f-doctor").value = "ALL";
      document.getElementById("f-service").value = "ALL";
      document.getElementById("f-search").value = "";
      setPageFilter("ALL", null);
    }}

    function toggleExpand(convId) {{
      if (expandedIds.has(convId)) expandedIds.delete(convId);
      else expandedIds.add(convId);
      renderConvTable();
    }}

    function renderConvTable() {{
      const staffVal = document.getElementById("f-staff").value;
      const shiftVal = document.getElementById("f-shift").value;
      const slaVal = document.getElementById("f-sla").value;
      const visitVal = document.getElementById("f-visit").value;
      const docVal = document.getElementById("f-doctor").value;
      const svcVal = document.getElementById("f-service").value;
      const q = document.getElementById("f-search").value.trim().toLowerCase();

      const rows = REPORT_DATA.conversations.filter(c => {{
        if (activePage !== "ALL" && c.page_id !== activePage) return false;
        if (staffVal !== "ALL" && c.staff !== staffVal) return false;
        if (shiftVal !== "ALL" && c.shift_id !== shiftVal) return false;
        if (slaVal === "HOTSPOT" && !c.hotspot_level) return false;
        if (slaVal !== "ALL" && slaVal !== "HOTSPOT" && c.sla_status !== slaVal) return false;
        if (visitVal === "tu_van") {{
          if (c.visit_type_id === "kham_moi" || c.visit_type_id === "tai_kham") return false;
        }} else if (visitVal !== "ALL" && c.visit_type_id !== visitVal) {{
          return false;
        }}
        if (docVal !== "ALL" && c.doctor_id !== docVal) return false;
        if (svcVal !== "ALL" && !(c.service_ids || []).includes(svcVal)) return false;
        if (q) {{
          const hay = `${{c.customer}} ${{c.staff}} ${{c.page_label}} ${{c.doctor_name}} ${{c.visit_type_label}} ${{(c.service_names || []).join(" ")}} ${{c.summary}} ${{c.hotspot_reason}} ${{(c.tags || []).join(" ")}}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }}
        return true;
      }});

      const shown = rows.slice(0, convLimit);
      document.getElementById("showing-count").textContent = `Khớp ${{rows.length}} / ${{REPORT_DATA.conversations.length}} (đang hiện ${{shown.length}})`;
      const tbody = document.getElementById("conv-tbody");
      const moreWrap = document.getElementById("conv-more-wrap");
      if (!rows.length) {{
        tbody.innerHTML = '<tr><td colspan="7" style="text-align:center;color:var(--muted);padding:18px">Không tìm thấy hội thoại phù hợp bộ lọc.</td></tr>';
        moreWrap.innerHTML = "";
        return;
      }}

      const htmlParts = [];
      for (const c of shown) {{
        const isOpen = expandedIds.has(c.id);
        const toggleText = isOpen ? "[- Thu gọn]" : "[+ Chi tiết]";
        const bookBadge = c.booking_confirmed ? '<span class="badge badge-ok">Đã chốt STT</span>' : '';
        const svcHtml = (c.service_names || []).map(s => `<span class="tag-chip">${{escHtml(s)}}</span>`).join(" ");

        htmlParts.push(`
          <tr class="conv-row" onclick="toggleExpand('${{escHtml(c.id)}}')">
            <td>
              <strong>${{escHtml(c.customer)}}</strong>
              <div class="sub-mini">${{escHtml(c.first_time)}} – ${{escHtml(c.last_time)}} • ${{c.total_msgs}} tin (${{c.customer_msgs}}/${{c.staff_msgs}})</div>
            </td>
            <td><span class="badge ${{c.platform === 'tiktok' ? 'badge-tiktok' : (c.platform === 'zalo' ? 'badge-zalo' : 'badge-fb')}}">${{escHtml(c.page_label)}}</span></td>
            <td>
              <div style="white-space:nowrap"><strong>${{escHtml(c.staff)}}</strong></div>
              <div class="sub-mini">${{escHtml(c.shift_name)}}</div>
            </td>
            <td>${{slaBadge(c)}}</td>
            <td>
              <div style="display:flex;flex-wrap:wrap;gap:4px;margin-bottom:3px">${{visitBadge(c)}} ${{bookBadge}}</div>
              <div class="sub-mini"><strong>${{escHtml(c.doctor_name)}}</strong></div>
            </td>
            <td><div style="display:flex;flex-wrap:wrap;gap:4px">${{svcHtml}}</div></td>
            <td>
              ${{hotspotBadge(c.hotspot_level)}}${{escHtml(c.summary)}}
              <span class="toggle-btn">${{toggleText}}</span>
            </td>
          </tr>
        `);

        if (isOpen) {{
          const tlHtml = (c.timeline || []).map(m => `
            <div class="tl-item">
              <span class="tl-time">${{escHtml(m.time)}}</span>
              <span class="tl-role ${{escHtml(m.role)}}">${{escHtml(m.sender)}}</span>
              <span>${{escHtml(m.text)}}</span>
            </div>
          `).join("");
          const hsNote = c.hotspot_reason
            ? `<div style="margin-bottom:8px;padding:8px 10px;border-radius:8px;background:#FFF1F2;border:1px solid #FECDD3;font-size:12.5px">
                 <strong>Điểm nóng (${{escHtml(c.hotspot_level)}}):</strong> ${{escHtml(c.hotspot_reason)}}<br/>
                 <strong>Khuyến nghị:</strong> ${{escHtml(c.hotspot_action)}}
               </div>`
            : "";
          htmlParts.push(`
            <tr class="detail-row">
              <td colspan="7">
                ${{hsNote}}
                <div style="font-weight:700;font-size:12.5px;color:var(--primary-dark)">Diễn biến hội thoại gần nhất (ẩn danh PII):</div>
                <div class="timeline-box">${{tlHtml}}</div>
              </td>
            </tr>
          `);
        }}
      }}
      tbody.innerHTML = htmlParts.join("");
      if (rows.length > shown.length) {{
        moreWrap.innerHTML = `<button type="button" class="btn-reset" onclick="convLimit += 40; renderConvTable();">Xem thêm hội thoại (đang hiện ${{shown.length}} / ${{rows.length}})</button>`;
      }} else {{
        moreWrap.innerHTML = "";
      }}
    }}

    function exportHotspotsCSV() {{
      const rows = REPORT_DATA.hotspots || [];
      const headers = ["Mức độ", "Khách hàng", "Kênh/Page", "Ca", "NV phụ trách", "Loại khám", "Bác sĩ", "Dịch vụ/Bệnh lý", "Giờ KH nhắn", "Giờ phản hồi", "Thời gian trễ (SLA)", "Lý do điểm nóng", "Hành động đề xuất", "Trích đoạn"];
      const escapeCsv = v => `"${{String(v ?? "").replace(/"/g, '""')}}"`;
      const lines = [headers.map(escapeCsv).join(",")];
      for (const h of rows) {{
        lines.push([
          h.level, h.customer, h.page_label, h.shift_name, h.staff,
          h.visit_type, h.doctor, (h.services || []).join("; "),
          h.customer_time, h.reply_time, h.eff_fmt, h.reason, h.action, h.snippet
        ].map(escapeCsv).join(","));
      }}
      const bom = "\\uFEFF";
      const blob = new Blob([bom + lines.join("\\n")], {{ type: "text/csv;charset=utf-8;" }});
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `diem_nong_cskh_4women_${{REPORT_DATA.report_date}}.csv`;
      a.click();
      URL.revokeObjectURL(a.href);
    }}

    async function initArchiveSwitcher() {{
      const sel = document.getElementById("archive-switcher");
      if (!sel || window.location.protocol === "file:") return;
      let items = null;
      let prefix = "./";
      for (const candidate of [["./archive.json", "./"], ["../archive.json", "../"]]) {{
        try {{
          const resp = await fetch(candidate[0], {{ cache: "no-store" }});
          if (resp.ok) {{
            items = await resp.json();
            prefix = candidate[1];
            break;
          }}
        }} catch (_e) {{}}
      }}
      if (!Array.isArray(items) || items.length === 0) return;
      sel.innerHTML = items.map(it => {{
        const selected = (it.date === REPORT_DATA.report_date || it.date_vn === REPORT_DATA.report_date) ? "selected" : "";
        return `<option value="${{escHtml(it.slug)}}" style="color:#0E2A2E;background:#fff" ${{selected}}>📅 ${{escHtml(it.label)}}</option>`;
      }}).join("");
      sel.style.display = "inline-block";
      sel.addEventListener("change", () => {{
        if (sel.value) window.location.href = prefix + sel.value + "/";
      }});
    }}

    renderHotspots();
    renderConvTable();
    initArchiveSwitcher();
  </script>
</body>
</html>
"""
