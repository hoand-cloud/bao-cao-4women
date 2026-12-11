#!/usr/bin/env python3
"""
Daily Automated Publisher & Zalo Group Notifier for PK 4women Clinic.

Workflow:
1. Determine target report date (default: yesterday in Asia/Ho_Chi_Minh).
2. Run generate_report.py to pull fresh Pancake data (or reuse --from-raw) and
   generate both the standalone HTML report and JSON summary.
3. Publish the HTML report to the public GitHub Pages repository:
   - index.html               (always shows the latest report)
   - <DDMM>/index.html        (short permalink, e.g. /1012/)
   - archive.json             (list of all available dates for the header switcher)
   - .nojekyll
4. Commit & push to GitHub (auto-deploys GitHub Pages).
5. Send a concise Vietnamese summary (Hội thoại, Thời gian phản hồi TB, Số ca đặt lịch,
   Điểm nóng + Link chi tiết) to the configured Zalo working group via Pancake API.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from pancake_client import PancakeClient, load_dotenv  # noqa: E402


def _fmt_pct(val: float) -> str:
    return f"{val:.1f}%".replace(".", ",")


def _run_cmd(cmd: List[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc


def format_zalo_summary(report: Dict[str, Any], report_url: str, latest_url: str) -> str:
    """Format the daily Vietnamese summary message for the Zalo working group."""
    meta = report["meta"]
    kpi = report["kpi"]
    shifts = {s["id"]: s for s in report.get("shifts", [])}
    sang = shifts.get("sang", {})
    chieu = shifts.get("chieu", {})
    toi = shifts.get("toi", {})

    # Format DD/MM/YYYY from meta
    report_date_iso = meta.get("report_date_iso") or meta["report_date"]
    date_vn = meta.get("report_date") or report_date_iso
    if "-" in date_vn:
        try:
            date_vn = datetime.strptime(date_vn, "%Y-%m-%d").strftime("%d/%m/%Y")
        except ValueError:
            pass

    weekday = meta.get("weekday", "")
    header_date = f"{weekday}, {date_vn}" if weekday else date_vn

    total_hotspots = kpi["urgent_hotspots"] + kpi["warn_hotspots"] + kpi["watch_hotspots"]
    pending_bookings = max(0, kpi["booking_intent"] - kpi["booking_confirmed"])

    lines = [
        f"📊 BÁO CÁO CSKH PK 4WOMEN CLINIC — {header_date.upper()}",
        f"(Tổng hợp {kpi['total_pages']} kênh: Fanpage FB, Zalo & TikTok)",
        "",
        f"💬 Hội thoại: {kpi['total_conversations']} hội thoại ({kpi['total_messages']:,} tin nhắn)".replace(",", "."),
        f"⏱ Phản hồi TB: {kpi['avg_fmt']} | Trung vị: {kpi['median_fmt']}",
        f"   • Đạt SLA ≤ {meta['sla_target_min']}p: {_fmt_pct(kpi['sla_pct'])} ({kpi['within_sla']}/{kpi['total_turns']} lượt KH)",
        (
            f"   • Ca Sáng: {_fmt_pct(sang.get('sla_pct', 0.0))} | "
            f"Ca Chiều: {_fmt_pct(chieu.get('sla_pct', 0.0))} | "
            f"Ca Tối: {_fmt_pct(toi.get('sla_pct', 0.0))}"
        ),
        f"📅 Số ca đặt lịch: {kpi['booking_intent']} ca nhu cầu ({kpi['kham_moi_intent']} Khám mới / {kpi['tai_kham_intent']} Tái khám)",
        f"   • Đã chốt STT: {kpi['booking_confirmed']} ca ({_fmt_pct(kpi['booking_rate'])}) | Đang chờ chốt: {pending_bookings} ca",
        f"🚨 Điểm nóng CSKH: {total_hotspots} ca ({kpi['urgent_hotspots']} Khẩn • {kpi['warn_hotspots']} Lưu ý • {kpi['watch_hotspots']} Theo dõi)",
        f"   • Chưa phản hồi: {kpi['unreplied_turns']} lượt cần kiểm tra & xử lý gấp",
        "",
        f"🔗 Xem báo cáo chi tiết ngày {date_vn}:",
        report_url,
    ]
    if latest_url and latest_url.rstrip("/") != report_url.rstrip("/"):
        lines.append(f"📌 Link cố định luôn cập nhật ngày mới nhất: {latest_url}")
    return "\n".join(lines)


def ensure_github_repo(repo_dir: Path, github_repo: str, branch: str, in_place: bool = False) -> None:
    """Clone or update the local GitHub Pages repository."""
    if not in_place:
        if not (repo_dir / ".git").exists():
            repo_dir.parent.mkdir(parents=True, exist_ok=True)
            clone_url = f"https://github.com/{github_repo}.git"
            _run_cmd(["git", "clone", clone_url, str(repo_dir)], cwd=repo_dir.parent)
        else:
            _run_cmd(["git", "fetch", "origin"], cwd=repo_dir, check=False)

    # Ensure git identity is configured locally in this repo
    _run_cmd(["git", "config", "user.name", "PK 4women Report Bot"], cwd=repo_dir)
    _run_cmd(["git", "config", "user.email", "report-bot@4womenclinic.vn"], cwd=repo_dir)

    if not in_place:
        ls_remote = _run_cmd(["git", "ls-remote", "--heads", "origin", branch], cwd=repo_dir, check=False)
        if ls_remote.stdout.strip():
            _run_cmd(["git", "checkout", "-B", branch, f"origin/{branch}"], cwd=repo_dir)
        else:
            _run_cmd(["git", "checkout", "-B", branch], cwd=repo_dir)


def publish_to_github_pages(
    html_path: Path,
    report: Dict[str, Any],
    pub_cfg: Dict[str, Any],
    push: bool = True,
    repo_dir_override: Optional[Path] = None,
    in_place: bool = False,
) -> Dict[str, str]:
    """Copy HTML into GitHub Pages repo, update archive.json, commit & push."""
    repo_dir = repo_dir_override or Path(pub_cfg["local_repo_dir"])
    github_repo = pub_cfg["github_repo"]
    branch = pub_cfg.get("branch", "main")
    base_url = pub_cfg["public_base_url"].rstrip("/")

    ensure_github_repo(repo_dir, github_repo, branch, in_place=in_place)

    report_date = report["meta"].get("report_date_iso") or report["meta"]["report_date"]
    if "/" in report_date:
        dt = datetime.strptime(report_date, "%d/%m/%Y")
        report_date = dt.strftime("%Y-%m-%d")
    else:
        dt = datetime.strptime(report_date, "%Y-%m-%d")
    date_vn = dt.strftime("%d/%m/%Y")
    slug = dt.strftime("%d%m")  # e.g., 1012
    label = f"{date_vn} ({report['meta'].get('weekday', '')})".strip()

    # 1. .nojekyll so GitHub Pages serves cleanly without Jekyll processing
    (repo_dir / ".nojekyll").write_text("", encoding="utf-8")

    # 2. Write <DDMM>/index.html
    day_dir = repo_dir / slug
    day_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(html_path, day_dir / "index.html")

    # 3. Update archive.json (sorted newest date first)
    archive_path = repo_dir / "archive.json"
    archive: List[Dict[str, Any]] = []
    if archive_path.exists():
        try:
            loaded = json.loads(archive_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                archive = loaded
        except Exception:
            archive = []

    kpi = report["kpi"]
    entry = {
        "date": report_date,
        "date_vn": date_vn,
        "slug": slug,
        "label": label,
        "conversations": kpi["total_conversations"],
        "sla_pct": kpi["sla_pct"],
        "avg_fmt": kpi["avg_fmt"],
        "booking_intent": kpi["booking_intent"],
        "booking_confirmed": kpi["booking_confirmed"],
        "urgent_hotspots": kpi["urgent_hotspots"],
        "updated_at": datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).isoformat(timespec="seconds"),
    }
    archive = [it for it in archive if it.get("date") != report_date]
    archive.append(entry)
    archive.sort(key=lambda x: str(x.get("date", "")), reverse=True)
    archive_path.write_text(
        json.dumps(archive, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 4. Update root index.html only if this report_date is the newest in archive
    if archive and archive[0]["date"] == report_date:
        shutil.copy2(html_path, repo_dir / "index.html")

    # 5. Update README.md with clean index of latest links
    readme_lines = [
        "# Báo Cáo CSKH Hằng Ngày — PK 4women Clinic",
        "",
        f"- **Báo cáo mới nhất (tự động cập nhật 08:00 sáng hằng ngày):** {base_url}/",
        "",
        "## Lịch sử báo cáo gần đây",
        "",
        "| Ngày | Link báo cáo | Hội thoại | SLA ≤ 5p | TB phản hồi | Đặt lịch (Chốt/Nhu cầu) | Điểm nóng Khẩn |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for it in archive[:30]:
        readme_lines.append(
            f"| {it['label']} | [{base_url}/{it['slug']}]({base_url}/{it['slug']}/) | "
            f"{it['conversations']} | {_fmt_pct(float(it['sla_pct']))} | {it['avg_fmt']} | "
            f"{it['booking_confirmed']}/{it['booking_intent']} | {it['urgent_hotspots']} |"
        )
    (repo_dir / "README.md").write_text("\n".join(readme_lines) + "\n", encoding="utf-8")

    # 6. Stage ONLY published report artifacts (never scripts/.env or raw cache)
    stage_targets = [".nojekyll", "archive.json", "README.md", f"{slug}/index.html"]
    if (repo_dir / "index.html").exists():
        stage_targets.append("index.html")
    _run_cmd(["git", "add", *stage_targets], cwd=repo_dir)
    status = _run_cmd(["git", "status", "--porcelain"], cwd=repo_dir)
    if status.stdout.strip():
        _run_cmd(
            ["git", "commit", "-m", f"Update daily report {report_date} ({slug})"],
            cwd=repo_dir,
        )
        if push:
            _run_cmd(["git", "push", "-u", "origin", branch], cwd=repo_dir)
    elif push and not in_place:
        _run_cmd(["git", "push", "-u", "origin", branch], cwd=repo_dir)

    return {
        "report_url": f"{base_url}/{slug}/",
        "latest_url": f"{base_url}/",
        "slug": slug,
    }


def send_zalo_notification(
    config: Dict[str, Any],
    message: str,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Send summary message to configured Zalo group via Pancake Public API."""
    zcfg = config.get("zalo_notification") or {}
    if not zcfg.get("enabled"):
        return {"skipped": True, "reason": "zalo_notification.enabled is false"}

    page_id = str(zcfg["page_id"])
    conversation_id = str(zcfg["conversation_id"])
    group_name = str(zcfg.get("group_name") or conversation_id)

    if dry_run:
        return {"dry_run": True, "group_name": group_name, "message": message}

    load_dotenv(BASE_DIR / ".env")
    user_token = os.environ.get("PANCAKE_ACCESS_TOKEN", "").strip()
    page_tokens: Dict[str, str] = {}
    raw_pt = os.environ.get("PANCAKE_PAGE_TOKENS_JSON", "").strip()
    if raw_pt:
        try:
            page_tokens = json.loads(raw_pt)
        except Exception:
            page_tokens = {}

    client = PancakeClient(user_access_token=user_token, page_tokens=page_tokens)
    if page_id not in client.page_tokens:
        client.list_pages()

    resp = client.send_message(
        page_id=page_id,
        conversation_id=conversation_id,
        message=message,
    )
    return {
        "sent": True,
        "page_id": page_id,
        "conversation_id": conversation_id,
        "group_name": group_name,
        "api_response": resp,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate, publish to GitHub Pages, and notify Zalo group for PK 4women Clinic."
    )
    parser.add_argument(
        "--date",
        default=None,
        help="Target report date YYYY-MM-DD (default: yesterday in Asia/Ho_Chi_Minh).",
    )
    parser.add_argument(
        "--cutoff",
        default="22:00",
        help="Cutoff time HH:MM (default: 22:00).",
    )
    parser.add_argument(
        "--from-raw",
        default=None,
        help="Optional existing raw JSON snapshot to avoid re-fetching Pancake API.",
    )
    parser.add_argument(
        "--repo-dir",
        default=None,
        help="GitHub Pages repository directory (auto-uses GITHUB_WORKSPACE in GitHub Actions).",
    )
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="Publish directly inside the checked-out repository (used by GitHub Actions).",
    )
    parser.add_argument(
        "--skip-push",
        action="store_true",
        help="Prepare GitHub Pages files locally without pushing.",
    )
    parser.add_argument(
        "--skip-zalo",
        action="store_true",
        help="Do not send Zalo group notification.",
    )
    parser.add_argument(
        "--zalo-dry-run",
        action="store_true",
        help="Print Zalo message without actually sending it.",
    )
    args = parser.parse_args()

    config_path = BASE_DIR / "config.json"
    config = json.loads(config_path.read_text(encoding="utf-8"))
    tz = ZoneInfo(config.get("timezone", "Asia/Ho_Chi_Minh"))

    if args.date:
        target_date = args.date
    else:
        yesterday = datetime.now(tz).date() - timedelta(days=1)
        target_date = yesterday.strftime("%Y-%m-%d")

    in_actions = bool(os.environ.get("GITHUB_ACTIONS")) or args.in_place
    repo_dir_override: Optional[Path] = None
    if args.repo_dir:
        repo_dir_override = Path(args.repo_dir)
    elif os.environ.get("GITHUB_WORKSPACE"):
        repo_dir_override = Path(os.environ["GITHUB_WORKSPACE"])

    if in_actions:
        build_dir = Path("/tmp/pk4women_report_build")
        output_dir = build_dir / "output"
        raw_dir = build_dir / "raw_cache"
    else:
        output_dir = BASE_DIR / "output"
        raw_dir = BASE_DIR / "raw_cache"
    output_dir.mkdir(parents=True, exist_ok=True)
    raw_dir.mkdir(parents=True, exist_ok=True)

    html_out = output_dir / f"bao_cao_that_4women_{target_date}.html"
    json_out = output_dir / f"real_summary_{target_date}.json"
    raw_out = raw_dir / f"real_{target_date}.json"

    # Step 1: Generate report via generate_report.py
    gen_cmd = [
        sys.executable,
        str(BASE_DIR / "generate_report.py"),
        "--date",
        target_date,
        "--cutoff",
        args.cutoff,
        "--output",
        str(html_out),
        "--json-out",
        str(json_out),
    ]
    if args.from_raw:
        gen_cmd.extend(["--from-raw", str(args.from_raw)])
    elif not in_actions:
        gen_cmd.extend(["--save-raw", str(raw_out)])

    print(f"[1/3] Đang tạo báo cáo ngày {target_date}...")
    proc = _run_cmd(gen_cmd, cwd=BASE_DIR)
    if proc.stdout.strip():
        print(proc.stdout.strip())

    report = json.loads(json_out.read_text(encoding="utf-8"))

    # Step 2: Publish to GitHub Pages
    print("[2/3] Đang xuất bản báo cáo lên GitHub Pages...")
    pub_info = publish_to_github_pages(
        html_path=html_out,
        report=report,
        pub_cfg=config["publishing"],
        push=not args.skip_push,
        repo_dir_override=repo_dir_override,
        in_place=in_actions,
    )
    print(f"  ✓ Link ngày {target_date}: {pub_info['report_url']}")
    print(f"  ✓ Link cố định mới nhất: {pub_info['latest_url']}")

    # Step 3: Format & send Zalo summary
    zalo_text = format_zalo_summary(
        report=report,
        report_url=pub_info["report_url"],
        latest_url=pub_info["latest_url"],
    )
    print("\n--- NỘI DUNG TIN NHẮN ZALO ---")
    print(zalo_text)
    print("------------------------------\n")

    if not args.skip_zalo:
        print("[3/3] Đang gửi tóm tắt báo cáo vào nhóm Zalo...")
        zalo_result = send_zalo_notification(
            config=config,
            message=zalo_text,
            dry_run=args.zalo_dry_run,
        )
        print("  ✓ Kết quả gửi Zalo:", json.dumps(zalo_result, ensure_ascii=False))
    else:
        print("[3/3] Đã bỏ qua gửi Zalo (--skip-zalo).")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
