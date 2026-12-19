"""CLI entrypoints: init-db, add-user, scan, detail-scan, serve."""
from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path

from . import db, scanner


def cmd_init_db(args: argparse.Namespace) -> None:
    path = db.init_db(args.db)
    print(f"DB initialized: {path}")


def _read_password_file(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read().strip().splitlines()[0] if True else ""


def cmd_add_user(args: argparse.Namespace) -> None:
    import bcrypt

    username = args.username
    password = args.password
    pw_file = getattr(args, "password_file", None)
    if pw_file:
        try:
            password = _read_password_file(pw_file)
        except Exception as exc:
            print(f"Cannot read password file: {exc}", file=sys.stderr)
            sys.exit(1)
    elif password:
        print("Warning: --password exposes secrets in process list, use --password-file", file=sys.stderr)
    if not password:
        password = getpass.getpass("Password: ")
        if not password:
            print("Password required", file=sys.stderr)
            sys.exit(1)
        if password != getpass.getpass("repeat: "):
            print("Passwords do not match", file=sys.stderr)
            sys.exit(1)
    if len(password) < 12:
        print("Password too short (min. 12 characters)", file=sys.stderr)
        sys.exit(1)
    if db.get_user(username, args.db):
        print(f"User '{username}' already exists", file=sys.stderr)
        sys.exit(1)
    pw_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
    db.add_user(username, pw_hash, args.db)
    print(f"User '{username}' created")


def cmd_scan(args: argparse.Namespace) -> None:
    summary = scanner.run_scan(args.db)
    print(
        f"Scan ok: {summary['total']} devices total, "
        f"{summary['new']} new (Macs: {', '.join(summary['new_macs']) or 'none'})."
    )


def cmd_detail_scan(args: argparse.Namespace) -> None:
    summary = scanner.run_detail_scan_for_all(args.db)
    print(
        f"Detail scan ok: {summary['updated']} updated of "
        f"{summary['scanned']} devices."
    )


def cmd_cleanup_history(args: argparse.Namespace) -> None:
    deleted = db.cleanup_old_history(args.db)
    print(f"History cleaned: {deleted} entries deleted.")


def cmd_opnsense_sync(args: argparse.Namespace) -> None:
    force = getattr(args, "force", False)
    synced = scanner.sync_opnsense(args.db, force=force)
    print(f"OPNsense sync: {synced} devices synchronized.")


def cmd_arpwatch_sync(args: argparse.Namespace) -> None:
    count = scanner.sync_arpwatch(args.db)
    print(f"arpwatch sync: {count} devices synchronized.")


def cmd_profile_scan(args: argparse.Namespace) -> None:
    summary = scanner.run_profile_scan(args.profile, args.ip, args.db)
    print(
        f"{scanner.SCAN_PROFILES[args.profile]}: "
        f"{summary['updated']} of {summary['scanned']} devices updated."
    )


def cmd_integrations_sync(args: argparse.Namespace) -> None:
    counts = scanner.sync_external_integrations(args.db)
    print("Integrations synchronized: " + ", ".join(
        f"{key}={value}" for key, value in counts.items()
    ))


def cmd_mqtt_sync(args: argparse.Namespace) -> None:
    from . import mqtt
    if not mqtt.is_configured(args.db):
        print("MQTT not configured or disabled", file=sys.stderr)
        sys.exit(1)
    result = mqtt.publish_all(args.db)
    print(f"MQTT published: {result.get('published',0)}/{result.get('total',0)} devices")


def cmd_serve(args: argparse.Namespace) -> None:
    """Run development server (use gunicorn in production)."""
    from .web.app import create_app

    app = create_app()
    cfg = db.get_config(args.db)
    host = args.host or cfg.get("web_bind_host", "0.0.0.0")
    port = int(args.port or cfg.get("web_bind_port", "5000"))
    app.run(host=host, port=port, debug=args.debug)


def cmd_ui(args: argparse.Namespace) -> None:
    """Run the uikit front end (pilot)."""
    from .ui.app import serve

    serve(args.db, args.host, args.port)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="netwatcher")
    p.add_argument(
        "--db", default=os.environ.get("NETWATCHER_DB"),
        help="Path to SQLite DB (default: ~/.netwatcher/netwatcher.db)",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("init-db", help="Initialize database")
    sp.set_defaults(func=cmd_init_db)

    sp = sub.add_parser("add-user", help="Create web UI user")
    sp.add_argument("username")
    sp.add_argument("--password", default=None, help="INSECURE: visible in ps, use --password-file")
    sp.add_argument("--password-file", default=None, help="Read password from file (0600)")
    sp.set_defaults(func=cmd_add_user)

    sp = sub.add_parser("scan", help="Run arp-scan")
    sp.set_defaults(func=cmd_scan)

    sp = sub.add_parser("detail-scan", help="nmap detail scan for all devices")
    sp.set_defaults(func=cmd_detail_scan)

    sp = sub.add_parser("cleanup-history", help="Delete old history entries")
    sp.set_defaults(func=cmd_cleanup_history)

    sp = sub.add_parser("opnsense-sync", help="Sync OPNsense Dnsmasq hosts")
    sp.add_argument("--force", action="store_true", help="Force sync ignoring interval")
    sp.set_defaults(func=cmd_opnsense_sync)

    sp = sub.add_parser("arpwatch-sync", help="Sync arpwatch file")
    sp.set_defaults(func=cmd_arpwatch_sync)

    sp = sub.add_parser("profile-scan", help="Run nmap scan profile")
    sp.add_argument("--profile", choices=sorted(scanner.SCAN_PROFILES), default="detail")
    sp.add_argument("--ip", default=None, help="Only scan this IPv4 address")
    sp.set_defaults(func=cmd_profile_scan)

    sp = sub.add_parser("integrations-sync", help="Sync arpwatch, LibreNMS and Greenbone")
    sp.set_defaults(func=cmd_integrations_sync)

    sp = sub.add_parser("mqtt-sync", help="Publish all devices to MQTT (Home Assistant)")
    sp.set_defaults(func=cmd_mqtt_sync)

    sp = sub.add_parser("serve", help="Start Flask dev server")
    sp.add_argument("--host", default=None)
    sp.add_argument("--port", default=None)
    sp.add_argument("--debug", action="store_true")
    sp.set_defaults(func=cmd_serve)

    sp = sub.add_parser("ui", help="Start uikit front end (access via Flask /ui)")
    sp.add_argument("--host", default=None)
    sp.add_argument("--port", default=None)
    sp.set_defaults(func=cmd_ui)

    return p


def main(argv: list[str] | None = None) -> int:
    p = build_parser()
    args = p.parse_args(argv)
    args.func(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
