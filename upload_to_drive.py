#!/usr/bin/env python3
import argparse
from pathlib import Path

from googleapiclient.http import MediaFileUpload

from common import (
    escape_drive_query,
    fetch_credentials,
    get_google_service,
    load_config,
    parse_drive_path,
    resolve_folder_id,
    resolve_required_value,
)


def upload_or_overwrite(
    config: dict,
    gcp_project_number: str,
    wif_config_path: str,
    local_file: Path,
    output_path: str,
) -> None:
    if not local_file.is_file():
        raise FileNotFoundError(f"ローカルファイルが存在しません: {local_file}")

    folder_names, target_filename = parse_drive_path(output_path)
    creds = fetch_credentials(gcp_project_number, wif_config_path, config)
    service = get_google_service("drive", "v3", creds)
    folder_id = resolve_folder_id(service, folder_names)

    escaped_name = escape_drive_query(target_filename)
    query = (
        f"name = '{escaped_name}' and "
        f"'{folder_id}' in parents and trashed = false"
    )
    res = service.files().list(q=query, fields="files(id, name)", pageSize=10).execute()
    existing_files = res.get("files", [])

    mimetype = "application/x-ipynb+json" if local_file.suffix == ".ipynb" else "application/octet-stream"
    media = MediaFileUpload(str(local_file), mimetype=mimetype, resumable=True)

    if existing_files:
        target_id = existing_files[0]["id"]
        service.files().update(fileId=target_id, media_body=media, fields="id, name").execute()
        print(f"Updated existing file on Google Drive: {output_path} (id={target_id})")
    else:
        metadata = {"name": target_filename, "parents": [folder_id]}
        created = service.files().create(body=metadata, media_body=media, fields="id, name").execute()
        print(f"Created new file on Google Drive: {output_path} (id={created['id']})")


def main() -> None:
    default_config = Path(__file__).resolve().parent / "config.yaml"
    parser = argparse.ArgumentParser(description="Upload or overwrite a file on Google Drive.")
    parser.add_argument("--config", default=str(default_config), help="Path to config.yaml")
    parser.add_argument("--local-file", required=True, help="Local file path to upload")
    parser.add_argument("--output-path", default=None, help="Defaults to output_drive_path in config.yaml")
    parser.add_argument("--gcp-project-number", default=None, help="Defaults to GCP_PROJECT_NUMBER env var")
    parser.add_argument(
        "--wif-config-path",
        default=None,
        help="Defaults to WIF_CONFIG_PATH or GOOGLE_APPLICATION_CREDENTIALS env var",
    )
    args = parser.parse_args()

    config = load_config(Path(args.config))
    output_path = (args.output_path or str(config.get("output_drive_path", ""))).strip()
    if not output_path:
        parser.error("output_path が未指定です。--output-path または config.yaml の output_drive_path を設定してください。")

    gcp_project_number = resolve_required_value(
        args.gcp_project_number, ("GCP_PROJECT_NUMBER",), "GCP_PROJECT_NUMBER"
    )
    wif_config_path = resolve_required_value(
        args.wif_config_path,
        ("WIF_CONFIG_PATH", "GOOGLE_APPLICATION_CREDENTIALS"),
        "WIF_CONFIG_PATH",
    )

    upload_or_overwrite(
        config=config,
        gcp_project_number=gcp_project_number,
        wif_config_path=wif_config_path,
        local_file=Path(args.local_file),
        output_path=output_path,
    )


if __name__ == "__main__":
    main()
