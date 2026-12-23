#!/usr/bin/env python3
import argparse
import base64
from email.message import EmailMessage
from pathlib import Path

from common import fetch_credentials, get_google_service, load_config, resolve_required_value


def send_gmail(
    config: dict,
    gcp_project_number: str,
    wif_config_path: str,
    to_email: str,
    subject: str,
    body: str,
    attach_path: Path | None = None,
) -> None:
    creds = fetch_credentials(gcp_project_number, wif_config_path, config)
    service = get_google_service("gmail", "v1", creds)

    msg = EmailMessage()
    msg["To"] = to_email
    msg["Subject"] = subject
    msg.set_content(body)

    if attach_path and attach_path.is_file():
        subtype = "x-ipynb+json" if attach_path.suffix == ".ipynb" else "octet-stream"
        msg.add_attachment(
            attach_path.read_bytes(),
            maintype="application",
            subtype=subtype,
            filename=attach_path.name,
        )

    raw_message = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    service.users().messages().send(userId="me", body={"raw": raw_message}).execute()


def main() -> None:
    default_config = Path(__file__).resolve().parent / "config.yaml"
    parser = argparse.ArgumentParser(description="Send email via Gmail API using WIF + Secret Manager.")
    parser.add_argument("--config", default=str(default_config), help="Path to config.yaml")
    parser.add_argument("--to", default=None, help="Recipient email (defaults to RECIPIENT_EMAIL env var)")
    parser.add_argument("--subject", required=True, help="Email subject")
    parser.add_argument("--body", required=True, help="Email body text")
    parser.add_argument("--attach", default=None, help="Optional attachment file path")
    parser.add_argument("--gcp-project-number", default=None, help="Defaults to GCP_PROJECT_NUMBER env var")
    parser.add_argument(
        "--wif-config-path",
        default=None,
        help="Defaults to WIF_CONFIG_PATH or GOOGLE_APPLICATION_CREDENTIALS env var",
    )
    args = parser.parse_args()

    config = load_config(Path(args.config))
    to_email = resolve_required_value(args.to, ("RECIPIENT_EMAIL",), "RECIPIENT_EMAIL")
    gcp_project_number = resolve_required_value(
        args.gcp_project_number, ("GCP_PROJECT_NUMBER",), "GCP_PROJECT_NUMBER"
    )
    wif_config_path = resolve_required_value(
        args.wif_config_path,
        ("WIF_CONFIG_PATH", "GOOGLE_APPLICATION_CREDENTIALS"),
        "WIF_CONFIG_PATH",
    )
    attach_path = Path(args.attach) if args.attach else None

    send_gmail(
        config=config,
        gcp_project_number=gcp_project_number,
        wif_config_path=wif_config_path,
        to_email=to_email,
        subject=args.subject,
        body=args.body,
        attach_path=attach_path,
    )


if __name__ == "__main__":
    main()
