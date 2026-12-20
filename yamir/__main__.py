"""Local entry point for the YAMIR distribution. Python 3.12+, standard library."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

VERSION = "0.10.0"
ROOT = Path(__file__).resolve().parents[1]
DEMO_PORT, PROFILE_PORT = 18792, 18793


def arguments():
    parser = argparse.ArgumentParser(prog="python3 -m yamir", description=__doc__, allow_abbrev=False)
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="action", required=True)
    for name, description in (
        ("serve", "Open a local Hub, optionally with a disposable demo"),
        ("import-apple-health", "Import a local Apple Health export.zip or export.xml"),
        ("import-wearable", "Import a wearable JSON or CSV export"),
        ("mcp", "Start the read-only MCP server over standard input/output"),
    ):
        cmd = commands.add_parser(name, help=description, allow_abbrev=False)
        cmd.add_argument("--data-dir", type=Path, help="Private profile directory (default ~/.yamir/hub)")
        if name == "serve":
            cmd.add_argument("--demo", action="store_true", help="Fresh synthetic data, removed on exit")
            cmd.add_argument("--lang", choices=("en", "ru"))
            cmd.add_argument("--port", type=int, help="Defaults to 18792 for demos and 18793 for profiles")
            cmd.add_argument("--neurolab", action="store_true", help="Enable the local NeuroLab session proxy (profile only)")
        if name.startswith("import-"):
            cmd.add_argument("archive", type=Path)
        if name == "import-wearable":
            cmd.add_argument("--provider", choices=("auto", "oura", "whoop", "garmin", "health_connect", "generic_csv"), default="auto")
        if name == "import-apple-health":
            cmd.add_argument("--since", metavar="YYYY-MM-DD")
        cmd.add_argument("--tz-offset-minutes", type=int, default=0, help="Fixed UTC offset, default 0")
    args = parser.parse_args()
    if not -720 <= args.tz_offset_minutes <= 840:
        parser.error("UTC offset must be between -720 and 840 minutes")
    if args.action == "serve":
        if args.demo and (args.data_dir is not None or args.neurolab):
            parser.error("--demo cannot use a persistent profile or a NeuroLab bridge")
        if args.port is None:
            args.port = DEMO_PORT if args.demo else PROFILE_PORT
        if args.port == (PROFILE_PORT if args.demo else DEMO_PORT):
            parser.error("This port is reserved for the other profile type")
        if not 0 <= args.port <= 65535:
            parser.error("invalid port")
    return args


def check_path(path):
    path = path.expanduser().absolute()
    if ".." in path.parts or any(p.is_symlink() and p not in (Path("/tmp"), Path("/var"))
                                for p in (path, *path.parents)):
        raise ValueError("Use a direct path without symlinks or parent traversal")
    return path.resolve()


def profile(args):
    from memory_plane.yamir_probe import validate_safe_health_db_path
    from scripts.yamir_hub_server import init_yamir_hub_tables

    folder = check_path(args.data_dir or Path.home() / ".yamir/hub")
    if folder.is_relative_to(ROOT):
        raise ValueError("Keep profiles outside the source tree")
    os.environ["YAMIR_DATA_ROOT"] = str(folder)
    db = folder / "yamir.db"
    validate_safe_health_db_path(db)
    if args.action != "mcp":
        folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    info = folder.stat()
    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Use a dedicated directory owned by you with permissions 0700")
    for path in (db, Path(str(db) + "-wal"), Path(str(db) + "-shm"), Path(str(db) + "-journal"),
                 folder / "state.json", folder / "notifications.json"):
        if path.is_symlink() or (path.exists() and (not path.is_file() or path.stat().st_nlink != 1)):
            raise ValueError("Unsafe profile file")
    if db.exists():
        with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True) as conn:
            if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='yamir_profile_v1'").fetchone():
                raise ValueError("Choose a new folder. Existing database is not a YAMIR CLI profile")
        conn.close()
    elif args.action != "mcp":
        db.touch(mode=0o600, exist_ok=False)
        init_yamir_hub_tables(db)
        with sqlite3.connect(db) as conn:
            conn.execute("CREATE TABLE yamir_profile_v1 (version INTEGER)")
        conn.close()
    else:
        raise ValueError("Start a local profile or import data before using MCP")
    return db


def serve(args, db, container=False):
    from memory_plane.yamir_activity import update_yamir_user_prefs
    from scripts.yamir_hub_server import create_hub_server, init_yamir_hub_tables

    lang = args.lang or "en"
    if args.demo:
        sys.path.insert(0, str(ROOT / "packages/yamir-core"))
        from yamir_core.demo_seed import seed_demo_database, seed_hub_demo_extras
        anchor = datetime.now(timezone(timedelta(minutes=args.tz_offset_minutes))).date().isoformat()
        seed_demo_database(db, anchor_date=anchor, locale=lang)
        init_yamir_hub_tables(db)
        seed_hub_demo_extras(db, anchor_date=anchor, locale=lang)
    if args.demo or args.lang:
        update_yamir_user_prefs(db, {"locale": lang})
    with create_hub_server(port=args.port, live_db_path=db, state_path=db.parent / "state.json",
                           push_ledger_path=db.parent / "notifications.json", audio_dir=db.parent / "audio",
                           tz_offset_minutes=args.tz_offset_minutes, container_demo=container,
                           enable_neurolab=args.neurolab and not args.demo) as server:
        print(f"YAMIR {'demo' if args.demo else 'local'} http://127.0.0.1:{server.server_port}/",
              file=sys.stderr, flush=True)
        server.serve_forever()
    return 0


def main():
    args = arguments()
    os.umask(0o077)
    container = os.environ.get("YAMIR_CONTAINER_DEMO") == "1"
    if container and not getattr(args, "demo", False):
        raise ValueError("The container is for disposable demos only")
    for key in list(os.environ):
        if key.startswith(("YAMIR_", "LIFE_STATE_")):
            del os.environ[key]
    os.environ.update(YAMIR_PUBLIC_PROFILE="1", YAMIR_TZ_OFFSET_MINUTES=str(args.tz_offset_minutes))
    if getattr(args, "demo", False):
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="yamir-demo-") as tmp:
            return serve(args, Path(tmp) / "demo.db", container)
    if args.action.startswith("import-"):
        archive = check_path(args.archive)
        suffixes = (".xml", ".zip") if args.action == "import-apple-health" else (".json", ".csv")
        if not archive.is_file() or archive.suffix.lower() not in suffixes:
            raise ValueError("Expected an existing " + " or ".join(suffixes) + " file")
    db = profile(args)
    if args.action == "serve":
        return serve(args, db)
    if args.action == "mcp":
        from memory_plane.yamir_mcp_standalone import main as stdio
        return stdio(["--db", str(db)])
    if args.action == "import-apple-health":
        from scripts.yamir_import_apple_export import import_apple_health_export
        result = import_apple_health_export(export_path=archive, target_db=db, since_date=args.since,
                                            tz_offset_minutes=args.tz_offset_minutes)
        result.pop("target_db", None)
    else:
        from memory_plane.yamir_importers import import_wearable_archive
        result = import_wearable_archive(db, archive, provider=args.provider)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
    except (ValueError, OSError, sqlite3.Error, BadZipFile, ParseError) as error:
        print(f"yamir: {error}", file=sys.stderr)
        raise SystemExit(2)
