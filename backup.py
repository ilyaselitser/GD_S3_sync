#!/usr/bin/env python3
"""
Automated Google Drive to Amazon S3 Backup & Reporting Tool.

Features:
- Reads folder pairs from config.json
- Queries pre- and post-backup file counts and sizes for each Drive & S3 folder
- Executes rclone sync (or copy) with comprehensive logging
- Analyzes sync results, errors, and warnings
- Generates a styled HTML and plain-text summary report
- Sends report to specified email addresses via SMTP
"""

import argparse
import datetime
import html
import json
import os
import re
import smtplib
import subprocess
import sys
import time
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def format_bytes(num_bytes: int) -> str:
    """Format bytes into human-readable units."""
    if num_bytes is None:
        return "N/A"
    for unit in ["B", "KB", "MB", "GB", "TB", "PB"]:
        if abs(num_bytes) < 1024.0:
            return f"{num_bytes:3.2f} {unit}"
        num_bytes /= 1024.0
    return f"{num_bytes:.2f} EB"


def run_command(cmd: List[str], timeout: Optional[int] = None) -> Tuple[int, str, str]:
    """Run a shell command and return exit code, stdout, and stderr."""
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout,
            check=False,
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", f"Command timed out after {timeout} seconds: {' '.join(cmd)}"
    except Exception as exc:
        return -1, "", f"Exception running {' '.join(cmd)}: {str(exc)}"


def get_remote_folder_size(rclone_bin: str, remote_path: str) -> Dict[str, Any]:
    """
    Get file count and size in bytes using 'rclone size --json'.
    Returns dict: {'count': int, 'bytes': int, 'error': Optional[str]}
    """
    cmd = [rclone_bin, "size", remote_path, "--json"]
    code, stdout, stderr = run_command(cmd, timeout=300)

    if code == 0 and stdout:
        try:
            data = json.loads(stdout)
            return {
                "count": data.get("count", 0),
                "bytes": data.get("bytes", 0),
                "error": None,
            }
        except json.JSONDecodeError as err:
            return {
                "count": 0,
                "bytes": 0,
                "error": f"Failed to parse rclone output: {str(err)}",
            }
    else:
        # If directory does not exist yet (common on fresh S3 destination), treat as empty
        if "directory not found" in stderr.lower() or "not found" in stderr.lower():
            return {"count": 0, "bytes": 0, "error": None}
        return {
            "count": 0,
            "bytes": 0,
            "error": stderr or f"rclone size failed with code {code}",
        }


def parse_rclone_log(log_path: Path) -> Dict[str, Any]:
    """Extract errors, warnings, and transfer stats from rclone log file."""
    errors = []
    warnings = []
    transferred_lines = []

    if not log_path.exists():
        return {
            "errors": [],
            "warnings": [],
            "transferred": [],
            "error_count": 0,
            "warning_count": 0,
        }

    with open(log_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            clean_line = line.strip()
            if not clean_line:
                continue
            if " ERROR :" in clean_line:
                errors.append(clean_line)
            elif " WARNING :" in clean_line:
                warnings.append(clean_line)
            elif " Copied (" in clean_line or " Deleted" in clean_line or " Moved" in clean_line:
                transferred_lines.append(clean_line)

    return {
        "errors": errors,
        "warnings": warnings,
        "transferred": transferred_lines,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }


def send_email_report(
    subject: str,
    text_content: str,
    html_content: str,
    recipients: List[str],
) -> Tuple[bool, str]:
    """Send an email report using SMTP credentials configured in environment variables."""
    smtp_server = os.environ.get("SMTP_SERVER")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USERNAME")
    smtp_pass = os.environ.get("SMTP_PASSWORD")
    email_from = os.environ.get("REPORT_EMAIL_FROM") or smtp_user
    use_ssl = os.environ.get("SMTP_USE_SSL", "false").lower() in ("true", "1", "yes")

    if not smtp_server or not smtp_user or not smtp_pass or not recipients:
        return False, "SMTP configuration incomplete (missing SMTP_SERVER, SMTP_USERNAME, SMTP_PASSWORD, or recipients)."

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = email_from
    msg["To"] = ", ".join(recipients)

    part1 = MIMEText(text_content, "plain", "utf-8")
    part2 = MIMEText(html_content, "html", "utf-8")
    msg.attach(part1)
    msg.attach(part2)

    try:
        if use_ssl or smtp_port == 465:
            server = smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=30)
        else:
            server = smtplib.SMTP(smtp_server, smtp_port, timeout=30)
            server.starttls()

        server.login(smtp_user, smtp_pass)
        server.sendmail(email_from, recipients, msg.as_string())
        server.quit()
        return True, "Email sent successfully."
    except Exception as exc:
        return False, f"Failed to send email: {str(exc)}"


def generate_reports(
    folder_results: List[Dict[str, Any]],
    overall_status: str,
    total_duration_secs: float,
    mode: str,
    is_dry_run: bool,
) -> Tuple[str, str]:
    """Build text and HTML versions of the backup report."""
    now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    # Plain text version
    lines = [
        "=" * 60,
        f"Google Drive to S3 Backup Report - {overall_status.upper()}",
        "=" * 60,
        f"Execution Time: {now_str}",
        f"Operation Mode: {mode.upper()} {'(DRY RUN)' if is_dry_run else ''}",
        f"Duration:       {total_duration_secs:.1f} seconds",
        "-" * 60,
        "FOLDER STATISTICS SUMMARY:",
        "-" * 60,
    ]

    for item in folder_results:
        lines.append(f"Folder: {item['name']}")
        lines.append(f"  Drive Path : {item['drive_path']}")
        lines.append(f"  S3 Path    : {item['s3_path']}")
        lines.append(f"  Status     : {item['status']}")
        lines.append(
            f"  Drive Files: {item['drive_before']['count']} -> {item['drive_after']['count']} "
            f"({format_bytes(item['drive_after']['bytes'])})"
        )
        s3_diff = item['s3_after']['count'] - item['s3_before']['count']
        diff_str = f"+{s3_diff}" if s3_diff >= 0 else f"{s3_diff}"
        lines.append(
            f"  S3 Files   : {item['s3_before']['count']} -> {item['s3_after']['count']} ({diff_str}) "
            f"({format_bytes(item['s3_after']['bytes'])})"
        )
        lines.append(f"  Errors: {item['error_count']}, Warnings: {item['warning_count']}")
        lines.append("")

    # Add error/warning snippets to plain text
    all_errors = []
    all_warnings = []
    for item in folder_results:
        for err in item.get("errors", []):
            all_errors.append(f"[{item['name']}] {err}")
        for warn in item.get("warnings", []):
            all_warnings.append(f"[{item['name']}] {warn}")

    if all_errors:
        lines.append("-" * 60)
        lines.append(f"ERRORS DETECTED ({len(all_errors)}):")
        lines.append("-" * 60)
        lines.extend(all_errors[:50])
        if len(all_errors) > 50:
            lines.append(f"... and {len(all_errors) - 50} more errors.")
        lines.append("")

    if all_warnings:
        lines.append("-" * 60)
        lines.append(f"WARNINGS ({len(all_warnings)}):")
        lines.append("-" * 60)
        lines.extend(all_warnings[:30])
        if len(all_warnings) > 30:
            lines.append(f"... and {len(all_warnings) - 30} more warnings.")
        lines.append("")

    text_report = "\n".join(lines)

    # HTML Version
    status_color = "#28a745" if overall_status == "SUCCESS" else ("#ffc107" if overall_status == "WARNING" else "#dc3545")

    rows_html = []
    for item in folder_results:
        item_status_badge = (
            '<span style="background-color: #28a745; color: white; padding: 3px 8px; border-radius: 4px; font-weight: bold;">OK</span>'
            if item["status"] == "SUCCESS"
            else (
                '<span style="background-color: #ffc107; color: black; padding: 3px 8px; border-radius: 4px; font-weight: bold;">WARN</span>'
                if item["status"] == "WARNING"
                else '<span style="background-color: #dc3545; color: white; padding: 3px 8px; border-radius: 4px; font-weight: bold;">FAIL</span>'
            )
        )

        s3_diff = item["s3_after"]["count"] - item["s3_before"]["count"]
        diff_badge = f"+{s3_diff}" if s3_diff > 0 else (f"{s3_diff}" if s3_diff < 0 else "0")
        diff_color = "#155724" if s3_diff > 0 else ("#721c24" if s3_diff < 0 else "#666")

        rows_html.append(f"""
        <tr>
            <td style="padding: 10px; border-bottom: 1px solid #ddd;">
                <strong>{html.escape(item['name'])}</strong><br>
                <small style="color: #666;">Drive: {html.escape(item['drive_path'])}</small><br>
                <small style="color: #666;">S3: {html.escape(item['s3_path'])}</small>
            </td>
            <td style="padding: 10px; border-bottom: 1px solid #ddd; text-align: center;">{item_status_badge}</td>
            <td style="padding: 10px; border-bottom: 1px solid #ddd; text-align: center;">
                <strong>{item['drive_before']['count']}</strong> &rarr; <strong>{item['drive_after']['count']}</strong><br>
                <small style="color: #666;">{format_bytes(item['drive_after']['bytes'])}</small>
            </td>
            <td style="padding: 10px; border-bottom: 1px solid #ddd; text-align: center;">
                <strong>{item['s3_before']['count']}</strong> &rarr; <strong>{item['s3_after']['count']}</strong>
                <span style="color: {diff_color}; font-weight: bold; margin-left: 4px;">({diff_badge})</span><br>
                <small style="color: #666;">{format_bytes(item['s3_after']['bytes'])}</small>
            </td>
            <td style="padding: 10px; border-bottom: 1px solid #ddd; text-align: center;">
                <span style="color: {'#dc3545' if item['error_count'] > 0 else '#28a745'};">Errors: {item['error_count']}</span><br>
                <span style="color: {'#ffc107' if item['warning_count'] > 0 else '#6c757d'};">Warnings: {item['warning_count']}</span>
            </td>
        </tr>
        """)

    error_section_html = ""
    if all_errors:
        err_list = "".join(f"<li><code>{html.escape(e)}</code></li>" for e in all_errors[:50])
        error_section_html = f"""
        <div style="margin-top: 25px; padding: 15px; background-color: #f8d7da; border-left: 5px solid #dc3545; border-radius: 4px;">
            <h3 style="margin-top: 0; color: #721c24;">Errors Encountered ({len(all_errors)})</h3>
            <ul style="font-size: 13px; color: #721c24; margin-bottom: 0; padding-left: 20px;">
                {err_list}
            </ul>
        </div>
        """

    warning_section_html = ""
    if all_warnings:
        warn_list = "".join(f"<li><code>{html.escape(w)}</code></li>" for w in all_warnings[:30])
        warning_section_html = f"""
        <div style="margin-top: 25px; padding: 15px; background-color: #fff3cd; border-left: 5px solid #ffc107; border-radius: 4px;">
            <h3 style="margin-top: 0; color: #856404;">Warnings ({len(all_warnings)})</h3>
            <ul style="font-size: 13px; color: #856404; margin-bottom: 0; padding-left: 20px;">
                {warn_list}
            </ul>
        </div>
        """

    html_report = f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="utf-8">
        <title>Backup Report</title>
    </head>
    <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f4f6f9; margin: 0; padding: 20px;">
        <div style="max-width: 850px; margin: 0 auto; background: #ffffff; border-radius: 8px; box-shadow: 0 2px 4px rgba(0,0,0,0.1); overflow: hidden;">
            <div style="background-color: {status_color}; color: white; padding: 20px; text-align: left;">
                <h1 style="margin: 0; font-size: 22px;">Google Drive &rarr; S3 Backup Report</h1>
                <p style="margin: 5px 0 0 0; opacity: 0.9; font-size: 14px;">Status: <strong>{overall_status}</strong> {'[DRY RUN]' if is_dry_run else ''}</p>
            </div>
            
            <div style="padding: 20px;">
                <table style="width: 100%; border-collapse: collapse; margin-bottom: 20px; font-size: 14px;">
                    <tr>
                        <td style="padding: 6px 0; color: #666;">Execution Time:</td>
                        <td style="padding: 6px 0; font-weight: bold;">{now_str}</td>
                        <td style="padding: 6px 0; color: #666;">Mode:</td>
                        <td style="padding: 6px 0; font-weight: bold;">rclone {mode}</td>
                    </tr>
                    <tr>
                        <td style="padding: 6px 0; color: #666;">Duration:</td>
                        <td style="padding: 6px 0; font-weight: bold;">{total_duration_secs:.1f} seconds</td>
                        <td style="padding: 6px 0; color: #666;">Total Folders:</td>
                        <td style="padding: 6px 0; font-weight: bold;">{len(folder_results)}</td>
                    </tr>
                </table>

                <h2 style="font-size: 17px; border-bottom: 2px solid #eee; padding-bottom: 8px; margin-top: 10px; color: #333;">Folder Statistics</h2>
                <table style="width: 100%; border-collapse: collapse; font-size: 13px;">
                    <thead>
                        <tr style="background-color: #f8f9fa;">
                            <th style="padding: 10px; text-align: left; border-bottom: 2px solid #ddd;">Folder Mapping</th>
                            <th style="padding: 10px; text-align: center; border-bottom: 2px solid #ddd;">Result</th>
                            <th style="padding: 10px; text-align: center; border-bottom: 2px solid #ddd;">Drive (Before &rarr; After)</th>
                            <th style="padding: 10px; text-align: center; border-bottom: 2px solid #ddd;">S3 (Before &rarr; After)</th>
                            <th style="padding: 10px; text-align: center; border-bottom: 2px solid #ddd;">Issues</th>
                        </tr>
                    </thead>
                    <tbody>
                        {"".join(rows_html)}
                    </tbody>
                </table>

                {error_section_html}
                {warning_section_html}

                <div style="margin-top: 30px; padding-top: 15px; border-top: 1px solid #eee; text-align: center; color: #999; font-size: 12px;">
                    Automated report generated by GD_S3_sync
                </div>
            </div>
        </div>
    </body>
    </html>
    """
    return text_report, html_report


def load_dotenv(env_path: Optional[Path] = None) -> None:
    """Load key-value environment variables from a .env file if it exists."""
    if env_path is None:
        env_path = Path(__file__).resolve().parent / ".env"
    if env_path.exists():
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                v = v.strip().strip("'\"")
                if k and k not in os.environ:
                    os.environ[k] = v


def main() -> int:
    parser = argparse.ArgumentParser(description="Backup Google Drive folders to Amazon S3 via rclone.")
    parser.add_argument("--config", default="config.json", help="Path to config.json file.")
    parser.add_argument("--dry-run", action="store_true", help="Perform a trial run with no changes made.")
    parser.add_argument("--rclone-bin", default="rclone", help="Path to rclone executable.")
    parser.add_argument("--env-file", default=None, help="Path to .env file for SMTP credentials.")
    args = parser.parse_args()

    # Load .env file if provided or if present in script folder
    env_file_path = Path(args.env_file) if args.env_file else None
    load_dotenv(env_file_path)

    config_path = Path(args.config)
    if not config_path.exists():
        print(f"Error: Config file not found at {config_path}", file=sys.stderr)
        return 1

    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    mode = config.get("mode", "sync").lower()
    default_flags = config.get("default_rclone_flags", ["--fast-list", "--stats-one-line"])
    folders = [f for f in config.get("folders", []) if f.get("enabled", True)]

    if not folders:
        print("Warning: No active folders defined in config.json.", file=sys.stderr)
        return 0

    logs_dir = Path("logs")
    logs_dir.mkdir(exist_ok=True)

    folder_results = []
    has_fatal_errors = False
    has_warnings = False
    start_time = time.time()

    print(f"Starting backup in '{mode}' mode. Total folders: {len(folders)}")

    for idx, folder in enumerate(folders, start=1):
        name = folder.get("name", f"folder_{idx}")
        drive_path = folder.get("drive_path")
        s3_path = folder.get("s3_path")

        if not drive_path or not s3_path:
            print(f"Skipping folder '{name}': drive_path or s3_path missing.", file=sys.stderr)
            continue

        print(f"\n[{idx}/{len(folders)}] Processing folder: {name}")
        print(f"  Drive: {drive_path}")
        print(f"  S3   : {s3_path}")

        # 1. Pre-backup count
        print("  Querying pre-backup stats on Google Drive...")
        drive_before = get_remote_folder_size(args.rclone_bin, drive_path)
        print(f"    Drive before: {drive_before['count']} files, {format_bytes(drive_before['bytes'])}")

        print("  Querying pre-backup stats on S3...")
        s3_before = get_remote_folder_size(args.rclone_bin, s3_path)
        print(f"    S3 before: {s3_before['count']} files, {format_bytes(s3_before['bytes'])}")

        # 2. Execute backup
        safe_name = re.sub(r"[^\w\-]", "_", name, flags=re.UNICODE)
        log_file = logs_dir / f"sync_{idx}_{safe_name}.log"
        rclone_cmd = [
            args.rclone_bin,
            mode,
            drive_path,
            s3_path,
            f"--log-file={str(log_file)}",
            "--log-level=INFO",
        ] + default_flags

        if args.dry_run:
            rclone_cmd.append("--dry-run")

        print(f"  Running: {' '.join(rclone_cmd)}")
        exit_code, stdout, stderr = run_command(rclone_cmd)

        # 3. Post-backup count
        print("  Querying post-backup stats on Google Drive...")
        drive_after = get_remote_folder_size(args.rclone_bin, drive_path)
        print(f"    Drive after: {drive_after['count']} files, {format_bytes(drive_after['bytes'])}")

        print("  Querying post-backup stats on S3...")
        s3_after = get_remote_folder_size(args.rclone_bin, s3_path)
        print(f"    S3 after: {s3_after['count']} files, {format_bytes(s3_after['bytes'])}")

        # 4. Parse logs
        log_summary = parse_rclone_log(log_file)
        if exit_code != 0:
            status = "FAILED"
            has_fatal_errors = True
            log_summary["errors"].insert(0, f"rclone exited with code {exit_code}: {stderr}")
            log_summary["error_count"] += 1
        elif log_summary["error_count"] > 0:
            status = "FAILED"
            has_fatal_errors = True
        elif log_summary["warning_count"] > 0:
            status = "WARNING"
            has_warnings = True
        else:
            status = "SUCCESS"

        folder_results.append({
            "name": name,
            "drive_path": drive_path,
            "s3_path": s3_path,
            "status": status,
            "drive_before": drive_before,
            "drive_after": drive_after,
            "s3_before": s3_before,
            "s3_after": s3_after,
            "errors": log_summary["errors"],
            "warnings": log_summary["warnings"],
            "error_count": log_summary["error_count"],
            "warning_count": log_summary["warning_count"],
        })

    total_duration = time.time() - start_time

    if has_fatal_errors:
        overall_status = "FAILED"
    elif has_warnings:
        overall_status = "WARNING"
    else:
        overall_status = "SUCCESS"

    print(f"\n==========================================")
    print(f"Backup finished with overall status: {overall_status}")
    print(f"Total time elapsed: {total_duration:.1f}s")
    print(f"==========================================")

    # Generate Reports
    text_report, html_report = generate_reports(
        folder_results=folder_results,
        overall_status=overall_status,
        total_duration_secs=total_duration,
        mode=mode,
        is_dry_run=args.dry_run,
    )

    # Save local summary
    with open(logs_dir / "latest_summary.txt", "w", encoding="utf-8") as f:
        f.write(text_report)
    with open(logs_dir / "latest_summary.html", "w", encoding="utf-8") as f:
        f.write(html_report)

    # Send Email
    recipients_env = os.environ.get("REPORT_EMAIL_TO", "")
    recipients = [r.strip() for r in recipients_env.split(",") if r.strip()]

    subject_prefix = "[DRY-RUN] " if args.dry_run else ""
    status_emoji = "✅" if overall_status == "SUCCESS" else ("⚠️" if overall_status == "WARNING" else "❌")
    subject = f"{subject_prefix}{status_emoji} Google Drive to S3 Backup Report - {overall_status}"

    if recipients:
        print(f"\nSending email report to: {', '.join(recipients)}")
        sent, msg = send_email_report(
            subject=subject,
            text_content=text_report,
            html_content=html_report,
            recipients=recipients,
        )
        print(f"Email delivery: {msg}")
    else:
        print("\nREPORT_EMAIL_TO environment variable is not set. Skipping email delivery.")

    return 1 if has_fatal_errors else 0


if __name__ == "__main__":
    sys.exit(main())
