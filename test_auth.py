import argparse
import base64
import datetime
import gc
import json
import os
import re
import subprocess
import urllib.request
from email.message import EmailMessage
from pathlib import Path
from zoneinfo import ZoneInfo

import google.auth.transport.requests
from google.cloud import secretmanager
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

JST = ZoneInfo("Asia/Tokyo")
WIF_DIR = Path.home() / ".config/gcp-wif"
WIF_CONFIG_PATH = WIF_DIR / "wif-cred-config.json"
CLIENT_CERT_PATH = WIF_DIR / "certs/client.crt"
SECRET_ID = "workspace-oauth-token"


def extract_project_number(wif_config_path: Path) -> str:
    data = json.loads(wif_config_path.read_text(encoding="utf-8"))
    audience = data.get("audience", "")
    match = re.search(r"/projects/(\d+)/", audience)
    if not match:
        raise ValueError(f"audience からプロジェクト番号を抽出できませんでした: {audience}")
    return match.group(1)


def check_client_cert_expiry(cert_path: Path) -> str:
    if not cert_path.exists():
        return "証明書ファイル未検出（スキップ）"
    try:
        res = subprocess.run(
            ["openssl", "x509", "-in", str(cert_path), "-noout", "-enddate"],
            capture_output=True,
            text=True,
            check=True,
        )
        return res.stdout.strip().replace("notAfter=", "有効期限: ")
    except Exception as e:
        return f"有効期限の確認をスキップ ({e})"


def verify_access_token(access_token: str) -> dict:
    url = f"https://oauth2.googleapis.com/tokeninfo?access_token={access_token}"
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main():
    parser = argparse.ArgumentParser(description="GCP WIF & Gmail API 認証疎通テスト")
    parser.add_argument("--send-test", action="store_true", help="実際にテストメールを1通送信する")
    args = parser.parse_args()

    print("=== 認証・API 疎通テスト開始 ===")

    # 1. WIF 設定と X.509 証明書の確認
    if not WIF_CONFIG_PATH.exists():
        raise FileNotFoundError(f"WIF設定ファイルが見つかりません: {WIF_CONFIG_PATH}")
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(WIF_CONFIG_PATH)
    project_number = extract_project_number(WIF_CONFIG_PATH)
    cert_status = check_client_cert_expiry(CLIENT_CERT_PATH)
    print(f"[1/4] OK: WIF設定確認完了 (Project Number: {project_number}, {cert_status})")

    # 2. Secret Manager からの OAuth トークン情報取得
    secret_name = f"projects/{project_number}/secrets/{SECRET_ID}/versions/latest"
    sm_client = secretmanager.SecretManagerServiceClient()
    response = sm_client.access_secret_version(request={"name": secret_name})
    oauth_data = json.loads(response.payload.data.decode("utf-8"))
    print(f"[2/4] OK: Secret Manager ({SECRET_ID}) 取得成功")

    # 3. OAuth2 アクセストークンのリフレッシュ & メモリ破棄
    try:
        creds = Credentials(
            token=oauth_data.get("token"),
            refresh_token=oauth_data.get("refresh_token"),
            token_uri=oauth_data.get("token_uri", "https://oauth2.googleapis.com/token"),
            client_id=oauth_data.get("client_id"),
            client_secret=oauth_data.get("client_secret"),
            scopes=oauth_data.get("scopes"),
        )
        creds.refresh(google.auth.transport.requests.Request())
    finally:
        oauth_data.clear()
        del oauth_data
        gc.collect()

    token_info = verify_access_token(creds.token)
    scopes = token_info.get("scope", "")
    expires_in = token_info.get("expires_in", "unknown")
    token_email = token_info.get("email", "unknown")
    print(f"[3/4] OK: OAuthトークン更新完了 (有効期限: 残り{expires_in}秒, アカウント: {token_email})")
    print(f"      付与スコープ: {scopes}")

    # 4. Gmail API 疎通確認
    service = build("gmail", "v1", credentials=creds, cache_discovery=False)
    try:
        profile = service.users().getProfile(userId="me").execute()
        target_email = profile.get("emailAddress", token_email)
        print(f"[4/4] OK: Gmail API 疎通確認完了 (Address: {target_email}, Messages: {profile.get('messagesTotal')})")
    except HttpError as e:
        if e.resp.status == 403 and "gmail.send" in scopes:
            target_email = token_email
            print("[4/4] OK: Gmail API クライアント初期化完了 (最小権限 gmail.send スコープのためプロファイル読取はスキップ)")
        else:
            raise

    if args.send_test:
        if not target_email or target_email == "unknown":
            raise ValueError("送信先メールアドレスを特定できませんでした。")
        now_str = datetime.datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S JST")
        msg = EmailMessage()
        msg["To"] = target_email
        msg["From"] = target_email
        msg["Subject"] = "[Test] Raspberry Pi Gmail API 認証疎通テスト"
        msg.set_content(f"WIF + Secret Manager 経由での Gmail API 送信テストに成功しました。\n確認時刻: {now_str}\n")
        raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
        service.users().messages().send(userId="me", body={"raw": raw}).execute()
        print(f"[Send] OK: テストメールを {target_email} 宛に送信しました。")

    print("=== 全テスト正常終了 ===")


if __name__ == "__main__":
    main()
