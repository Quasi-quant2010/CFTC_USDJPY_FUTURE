#!/usr/bin/env python3
import argparse
import base64
import sys
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

from googleapiclient.errors import HttpError

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from common import (  # noqa: E402
    build_secret_name,
    fetch_credentials,
    get_google_service,
    load_config,
    parse_drive_path,
    resolve_folder_id,
    resolve_required_value,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Verify WIF, Secret Manager, Google Drive, and Gmail connectivity.")
    parser.add_argument("--config", default=str(ROOT_DIR / "config.yaml"), help="Path to config.yaml")
    parser.add_argument("--gcp-project-number", default=None, help="Defaults to GCP_PROJECT_NUMBER env var")
    parser.add_argument(
        "--wif-config-path",
        default=None,
        help="Defaults to WIF_CONFIG_PATH or GOOGLE_APPLICATION_CREDENTIALS env var",
    )
    parser.add_argument("--to", default=None, help="Recipient email for --send-mail (defaults to RECIPIENT_EMAIL)")
    parser.add_argument("--send-mail", action="store_true", help="Actually send a test email via Gmail API")
    args = parser.parse_args()

    failed = False

    # 1. config.yaml 読み込み確認
    config = load_config(Path(args.config))
    job_name = str(config["job_name"])
    output_drive_path = str(config["output_drive_path"])
    tz_name = str(config.get("timezone", "Asia/Tokyo"))
    print(f"[PASS] config.yaml loaded (project={config['project_name']}, job={job_name})")

    # 2. 必須ランタイム変数確認 & SECRET_NAME 動的生成
    gcp_project_number = resolve_required_value(
        args.gcp_project_number, ("GCP_PROJECT_NUMBER",), "GCP_PROJECT_NUMBER"
    )
    wif_config_path = resolve_required_value(
        args.wif_config_path,
        ("WIF_CONFIG_PATH", "GOOGLE_APPLICATION_CREDENTIALS"),
        "WIF_CONFIG_PATH",
    )
    secret_name = build_secret_name(gcp_project_number, config)
    print(f"[PASS] Secret resource resolved: {secret_name}")

    # 3. WIF 認証 + Secret Manager 取得 + OAuth リフレッシュ
    try:
        creds = fetch_credentials(gcp_project_number, wif_config_path, config)
        print("[PASS] WIF authentication, Secret Manager access, and OAuth token refresh")
    except Exception as exc:
        print(f"[FAIL] Auth / Secret Manager: {type(exc).__name__}: {exc}")
        sys.exit(1)

    # 4. Google Drive 疎通確認（保存先フォルダ階層の解決）
    try:
        drive_service = get_google_service("drive", "v3", creds)
        folder_names, _ = parse_drive_path(output_drive_path)
        folder_id = resolve_folder_id(drive_service, folder_names)
        print(f"[PASS] Google Drive folder resolved: {'/'.join(folder_names)} (id={folder_id})")
    except Exception as exc:
        print(f"[FAIL] Google Drive: {type(exc).__name__}: {exc}")
        failed = True

    # 5. Gmail 疎通確認
    try:
        gmail_service = get_google_service("gmail", "v1", creds)
        try:
            profile = gmail_service.users().getProfile(userId="me").execute()
            print(f"[PASS] Gmail API profile reachable (email={profile.get('emailAddress')})")
        except HttpError as exc:
            if exc.resp.status == 403:
                print("[INFO] Gmail getProfile returned 403 (gmail.send 単体スコープでは正常です。送信確認は --send-mail を指定してください)。")
            else:
                raise

        if args.send_mail:
            to_email = resolve_required_value(args.to, ("RECIPIENT_EMAIL",), "RECIPIENT_EMAIL")
            now_str = datetime.now(ZoneInfo(tz_name)).strftime("%Y/%m/%d %H:%M:%S %Z")
            msg = EmailMessage()
            msg["To"] = to_email
            msg["Subject"] = f"[Test] {job_name} 疎通テスト ({now_str})"
            msg.set_content(f"Raspberry Pi からの Gmail API 送信疎通テストに成功しました。\nジョブ: {job_name}\n時刻: {now_str}")
            raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
            gmail_service.users().messages().send(userId="me", body={"raw": raw_message}).execute()
            print(f"[PASS] Gmail test message sent to {to_email}")
    except Exception as exc:
        print(f"[FAIL] Gmail: {type(exc).__name__}: {exc}")
        failed = True

    if failed:
        sys.exit(1)
    print("[PASS] All connectivity checks completed.")


if __name__ == "__main__":
    main()
