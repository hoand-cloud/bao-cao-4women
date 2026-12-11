#!/usr/bin/env python3
"""
PK 4women Clinic — Pancake Multi-Page CSKH & SLA Daily Report Generator.

Usage examples:
  1) Preview with realistic demo data (no token needed):
       python3 generate_report.py --demo

  2) List all active pages in your Pancake account (needs PANCAKE_ACCESS_TOKEN in .env):
       python3 generate_report.py --list-pages

  3) Generate real daily report for today (or a specific date):
       python3 generate_report.py --date 2026-12-10
       python3 generate_report.py                     # defaults to today (Asia/Ho_Chi_Minh)

  4) Generate report & save JSON summary alongside HTML:
       python3 generate_report.py --date 2026-12-10 --json-out output/summary.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from pancake_client import PancakeAPIError, PancakeClient, load_dotenv
from report_renderer import render_html_report
from sla_analyzer import analyze_dataset, build_demo_dataset


BASE_DIR = Path(__file__).resolve().parent


def load_config(config_path: Path) -> Dict[str, Any]:
    return json.loads(config_path.read_text(encoding="utf-8"))


def parse_page_tokens_from_env() -> Dict[str, str]:
    raw = os.environ.get("PANCAKE_PAGE_TOKENS_JSON", "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return {
                str(k).strip(): str(v).strip()
                for k, v in parsed.items()
                if str(v).strip() and not str(v).startswith("PASTE_")
            }
    except json.JSONDecodeError as exc:
        print(f"[Cảnh báo] PANCAKE_PAGE_TOKENS_JSON không đúng định dạng JSON: {exc}", file=sys.stderr)
    return {}


def fetch_real_pages_data(
    client: PancakeClient,
    config: Dict[str, Any],
    report_date: date,
    generate_tokens: bool = False,
) -> List[Dict[str, Any]]:
    tz = ZoneInfo(config.get("timezone", "Asia/Ho_Chi_Minh"))
    # Fetch slightly wider window (start - 2h to end + 1h) then filter strictly by local report_date in analyzer
    local_start = datetime.combine(report_date, time(0, 0, 0), tzinfo=tz) - timedelta(hours=2)
    local_end = datetime.combine(report_date, time(23, 59, 59), tzinfo=tz) + timedelta(hours=1)
    since_utc = local_start.astimezone(timezone.utc)
    until_utc = local_end.astimezone(timezone.utc)
    since_ts = int(since_utc.timestamp())
    until_ts = int(until_utc.timestamp())
    # Pancake filters conversations by `updated_at`. Extend `conv_until_ts` up to now
    # (capped at +7 days after target date) so conversations active on target_date that
    # received follow-up messages later that night or the next morning are NEVER missed.
    # sla_analyzer.py strictly filters messages to [00:00 .. cutoff] of target_date.
    now_ts = int(datetime.now(timezone.utc).timestamp()) + 60
    conv_until_ts = min(max(until_ts, now_ts), until_ts + 7 * 86400)

    # Determine target pages from config.json + tokens
    configured_pages = [p for p in (config.get("pages") or []) if p.get("enabled", True)]
    pages_by_id: Dict[str, Dict[str, Any]] = {str(p["page_id"]): dict(p) for p in configured_pages}

    # Add any page_ids present in PANCAKE_PAGE_TOKENS_JSON even if not listed in config.json
    for pid in client.page_tokens:
        if pid not in pages_by_id:
            pages_by_id[pid] = {
                "page_id": pid,
                "label": f"Page {pid}",
                "platform": "zalo" if pid.startswith("zl_") else "facebook",
                "enabled": True,
            }

    # Optional auto-discovery via User Access Token (populate page tokens for configured pages;
    # only add extra pages if config.json has no pages defined).
    if client.user_access_token and (not client.page_tokens or generate_tokens):
        try:
            discovered = client.list_pages()
            has_configured = bool(configured_pages)
            for dp in discovered:
                pid = str(dp.get("id") or "")
                if not pid:
                    continue
                if has_configured and pid not in pages_by_id:
                    continue
                if pid not in pages_by_id:
                    pages_by_id[pid] = {
                        "page_id": pid,
                        "label": dp.get("name") or pid,
                        "platform": str(dp.get("platform") or "facebook").lower(),
                        "enabled": True,
                    }
                elif pages_by_id[pid]["label"].startswith("Page ") and dp.get("name"):
                    pages_by_id[pid]["label"] = dp["name"]
                if generate_tokens and pid not in client.page_tokens:
                    print(f"[Token] Đang tạo page_access_token cho {pages_by_id[pid]['label']} ({pid})...")
                    client.generate_page_access_token(pid)
        except PancakeAPIError as exc:
            print(f"[Cảnh báo] Không liệt kê được pages từ PANCAKE_ACCESS_TOKEN: {exc}", file=sys.stderr)

    include_comments = bool(config.get("sla", {}).get("include_comment_conversations", True))
    raw_pages: List[Dict[str, Any]] = []

    for pid, pmeta in pages_by_id.items():
        if pid not in client.page_tokens and not client.user_access_token:
            print(f"[Bỏ qua] {pmeta['label']} ({pid}): chưa có page_access_token hoặc PANCAKE_ACCESS_TOKEN trong .env", file=sys.stderr)
            continue

        print(f"[Đang tải] {pmeta['label']} ({pid})...")
        try:
            users = client.get_users(pid)
        except PancakeAPIError as exc:
            print(f"  [Cảnh báo] Không lấy được danh sách NV: {exc}", file=sys.stderr)
            users = []

        try:
            tags = client.get_tags(pid)
        except PancakeAPIError as exc:
            print(f"  [Cảnh báo] Không lấy được danh sách Tag: {exc}", file=sys.stderr)
            tags = []

        convs = client.get_conversations(
            page_id=pid,
            since_ts=since_ts,
            until_ts=conv_until_ts,
            conv_type=None if include_comments else "INBOX",
        )
        print(f"  -> Tìm thấy {len(convs)} hội thoại có hoạt động. Đang tải tin nhắn chi tiết...")

        enriched_convs: List[Dict[str, Any]] = []
        for idx, conv in enumerate(convs, start=1):
            cid = str(conv.get("id") or "")
            if not cid:
                continue
            custs = conv.get("customers") or []
            cust_id = str(custs[0].get("id") or "") if (isinstance(custs, list) and custs and isinstance(custs[0], dict)) else None
            try:
                msgs, _meta = client.get_messages(pid, cid, since_utc=since_utc, customer_id=cust_id)
            except PancakeAPIError as exc:
                print(f"    [Lỗi tải tin] conv={cid}: {exc}", file=sys.stderr)
                msgs = []
            conv_copy = dict(conv)
            conv_copy["messages"] = msgs
            enriched_convs.append(conv_copy)
            if idx % 25 == 0:
                print(f"    ... đã tải {idx}/{len(convs)} hội thoại")

        raw_pages.append(
            {
                "page_id": pid,
                "label": pmeta["label"],
                "platform": pmeta.get("platform", "facebook"),
                "users": users,
                "tags": tags,
                "conversations": enriched_convs,
            }
        )

    return raw_pages


def main() -> int:
    parser = argparse.ArgumentParser(
        description="PK 4women Clinic — Tự động kéo dữ liệu Pancake & xuất báo cáo HTML tương tác."
    )
    parser.add_argument("--config", default=str(BASE_DIR / "config.json"), help="Đường dẫn file config.json")
    parser.add_argument("--env", default=str(BASE_DIR / ".env"), help="Đường dẫn file .env chứa token")
    parser.add_argument("--date", default="", help="Ngày báo cáo định dạng YYYY-MM-DD (mặc định: hôm nay)")
    parser.add_argument("--cutoff", default="", help="Giờ chốt báo cáo HH:MM (mặc định: 22:00 hoặc giờ hiện tại nếu chạy trong ngày)")
    parser.add_argument("--demo", action="store_true", help="Chạy với dữ liệu mẫu PK 4women Clinic (không cần token)")
    parser.add_argument("--list-pages", action="store_true", help="Liệt kê danh sách Page đang hoạt động từ PANCAKE_ACCESS_TOKEN")
    parser.add_argument(
        "--generate-tokens",
        action="store_true",
        help="CẢNH BÁO: Tự gọi API tạo page_access_token mới (sẽ làm mất hiệu lực page_access_token cũ nếu đang dùng ở tool khác)",
    )
    parser.add_argument("--output", default="", help="Đường dẫn file HTML đầu ra (mặc định: output/bao_cao_cskh_YYYY-MM-DD.html)")
    parser.add_argument("--json-out", default="", help="Tùy chọn: xuất thêm file JSON số liệu tổng hợp")
    parser.add_argument("--save-raw", default="", help="Tùy chọn: lưu dữ liệu thô tải từ Pancake để tái xử lý offline")
    parser.add_argument("--from-raw", default="", help="Tùy chọn: dựng lại báo cáo từ file raw JSON đã lưu trước đó")
    args = parser.parse_args()

    load_dotenv(Path(args.env))
    config_path = Path(args.config)
    config = load_config(config_path)
    tz = ZoneInfo(config.get("timezone", "Asia/Ho_Chi_Minh"))

    # Resolve report date & cutoff
    now_local = datetime.now(tz)
    if args.date:
        report_date = date.fromisoformat(args.date)
    else:
        report_date = now_local.date()

    if args.cutoff:
        hh, mm = args.cutoff.split(":")
        cutoff_local = datetime(report_date.year, report_date.month, report_date.day, int(hh), int(mm), tzinfo=tz)
    elif report_date == now_local.date() and not args.demo:
        cutoff_local = now_local
    else:
        cutoff_local = datetime(report_date.year, report_date.month, report_date.day, 22, 0, tzinfo=tz)

    user_token = os.environ.get("PANCAKE_ACCESS_TOKEN", "").strip()
    page_tokens = parse_page_tokens_from_env()
    client = PancakeClient(user_access_token=user_token, page_tokens=page_tokens)

    if args.list_pages:
        try:
            pages = client.list_pages()
            print(f"Tìm thấy {len(pages)} Page đang kích hoạt trên Pancake:")
            for p in pages:
                print(f"  - ID: {p.get('id')} | Tên: {p.get('name')} | Nền tảng: {p.get('platform')}")
            return 0
        except PancakeAPIError as exc:
            print(f"[Lỗi] {exc}", file=sys.stderr)
            return 1

    if args.demo:
        raw_pages = build_demo_dataset(config, report_date)
    elif args.from_raw:
        raw_pages = json.loads(Path(args.from_raw).read_text(encoding="utf-8"))
    else:
        if not page_tokens and not user_token:
            print(
                "[Lỗi] Chưa cấu hình token trong file .env.\n"
                "Hãy sao chép .env.example -> .env và điền PANCAKE_PAGE_TOKENS_JSON (hoặc chạy --demo để xem trước).",
                file=sys.stderr,
            )
            return 2
        raw_pages = fetch_real_pages_data(client, config, report_date, generate_tokens=args.generate_tokens)
        if not raw_pages:
            print("[Lỗi] Không tải được dữ liệu từ bất kỳ Page nào. Kiểm tra lại page_id và token trong .env.", file=sys.stderr)
            return 3

    if args.save_raw:
        raw_out = Path(args.save_raw)
        raw_out.parent.mkdir(parents=True, exist_ok=True)
        raw_out.write_text(json.dumps(raw_pages, ensure_ascii=False, indent=2), encoding="utf-8")

    report_data = analyze_dataset(
        raw_pages=raw_pages,
        config=config,
        report_date=report_date,
        cutoff_local=cutoff_local,
        is_demo=args.demo,
    )

    html_content = render_html_report(report_data, base_dir=config_path.parent)
    out_path = Path(args.output) if args.output else (BASE_DIR / "output" / f"bao_cao_cskh_4women_{report_date.isoformat()}.html")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_content, encoding="utf-8")

    if args.json_out:
        json_path = Path(args.json_out)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(json.dumps(report_data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")

    kpi = report_data["kpi"]
    print(f"[Thành công] Đã xuất báo cáo: {out_path}")
    print(
        f"  -> {kpi['total_pages']} kênh | {kpi['total_conversations']} hội thoại | {kpi['total_messages']} tin nhắn "
        f"| SLA ≤5p: {kpi['sla_pct']:.1f}% ({kpi['within_sla']}/{kpi['total_turns']}) "
        f"| Điểm nóng: {kpi['urgent_hotspots']} Khẩn, {kpi['warn_hotspots']} Lưu ý"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
