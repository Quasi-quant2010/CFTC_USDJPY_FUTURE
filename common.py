#!/usr/bin/env python3
import argparse
import gc
import json
import os
from pathlib import Path

import yaml


def load_config(config_path: Path) -> dict:
    if not config_path.is_file():
        raise FileNotFoundError(f"設定ファイルが見つかりません: {config_path}")
    with config_path.open("r", encoding="utf-8") as f:
        data = yaml.safe_load(f)
    if not isinstance(data, dict):
        raise ValueError(f"config.yaml の形式が不正です: {config_path}")
    return data


def resolve_required_value(cli_value: str | None, env_names: tuple[str, ...], label: str) -> str:
    if cli_value and cli_value.strip():
        return cli_value.strip()
    for name in env_names:
        val = os.getenv(name)
        if val and val.strip():
            return val.strip()
    env_list = " / ".join(env_names)
    raise ValueError(f"{label} が未指定です。CLI 引数または環境変数 ({env_list}) を設定してください。")


def build_secret_name(gcp_project_number: str, config: dict) -> str:
    secret_id = str(config.get("secret_id", "")).strip()
    if not secret_id:
        raise ValueError("config.yaml に secret_id が設定されていません。")
    secret_version = str(config.get("secret_version", "latest")).strip() or "latest"
    return f"projects/{gcp_project_number}/secrets/{secret_id}/versions/{secret_version}"


def resolve_wif_path(wif_config_path: str) -> Path:
    path = Path(os.path.expandvars(wif_config_path)).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"WIF 認証設定ファイルが見つかりません: {path}")
    return path


def fetch_credentials(gcp_project_number: str, wif_config_path: str, config: dict):
    import google.auth.transport.requests
    from google.cloud import secretmanager
    from google.oauth2.credentials import Credentials

    wif_path = resolve_wif_path(wif_config_path)
    os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(wif_path)
    secret_name = build_secret_name(gcp_project_number, config)

    sm_client = secretmanager.SecretManagerServiceClient()
    response = sm_client.access_secret_version(request={"name": secret_name})
    oauth_data = json.loads(response.payload.data.decode("utf-8"))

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

    return creds


def get_google_service(api_name: str, api_version: str, creds):
    from googleapiclient.discovery import build

    return build(api_name, api_version, credentials=creds, cache_discovery=False)


def parse_drive_path(output_path: str) -> tuple[list[str], str]:
    prefixes = (
        "/content/gdrive/MyDrive/",
        "/content/drive/MyDrive/",
        "/マイドライブ/",
        "/My Drive/",
    )
    rel_path = output_path
    for prefix in prefixes:
        if rel_path.startswith(prefix):
            rel_path = rel_path[len(prefix):]
            break

    parts = [p for p in rel_path.strip("/").split("/") if p]
    if not parts:
        raise ValueError(f"output_path が不正です: {output_path}")
    return parts[:-1], parts[-1]


def escape_drive_query(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def resolve_folder_id(service, folder_names: list[str]) -> str:
    parent_id = "root"
    for name in folder_names:
        escaped = escape_drive_query(name)
        query = (
            f"name = '{escaped}' and "
            f"mimeType = 'application/vnd.google-apps.folder' and "
            f"'{parent_id}' in parents and trashed = false"
        )
        res = service.files().list(q=query, fields="files(id, name)", pageSize=10).execute()
        files = res.get("files", [])
        if not files:
            raise FileNotFoundError(f"Google Drive に対象フォルダが見つかりません: {name}")
        parent_id = files[0]["id"]
    return parent_id


def main() -> None:
    parser = argparse.ArgumentParser(description="Read a parameter value from config.yaml.")
    parser.add_argument(
        "--config",
        default=str(Path(__file__).resolve().parent / "config.yaml"),
        help="Path to config.yaml",
    )
    parser.add_argument("--get", required=True, help="Top-level key name to print")
    args = parser.parse_args()

    config = load_config(Path(args.config))
    if args.get not in config or config[args.get] is None:
        raise KeyError(f"config.yaml にキーが存在しません: {args.get}")
    print(config[args.get])


if __name__ == "__main__":
    main()
