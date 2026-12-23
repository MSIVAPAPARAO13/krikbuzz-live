"""Idempotent demo-match seed script.

SAFETY RULES
- Never runs automatically; must be executed explicitly by an operator.
- Requires explicit --confirm flag to perform any writes.
- Use --dry-run to inspect what would be created without writing anything.
- Displays the target database before writing.
- Never targets the development database in automated tests.

PowerShell usage (from backend/ with venv active):

Dry run (no writes, shows planned changes):
  .\.venv\Scripts\python.exe seed_demo.py --dry-run

Live write (creates/reuses demo data):
  .\.venv\Scripts\python.exe seed_demo.py --confirm

The script exits non-zero on any error, so CI/CD pipelines can detect
failures.
"""

import argparse
import sys

from app.db.session import SessionLocal
from app.services.demo_match_service import seed_demo_match


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Seed or inspect the Krikbuzz Live demo match."
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--confirm",
        action="store_true",
        help="Perform writes (requires explicit operator confirmation).",
    )
    group.add_argument(
        "--dry-run",
        action="store_true",
        dest="dry_run",
        help="Inspect without writing anything.",
    )
    args = parser.parse_args()

    session = SessionLocal()
    try:
        report = seed_demo_match(
            session,
            confirm=args.confirm,
            dry_run=args.dry_run,
        )
        print(f"[seed_demo] target database : {report.database}")
        print(f"[seed_demo] mode            : {'DRY-RUN' if report.dry_run else 'LIVE'}")
        print(f"[seed_demo] teams created   : {report.teams_created}")
        print(f"[seed_demo] players created : {report.players_created}")
        print(f"[seed_demo] match created   : {report.match_created}")
        print(f"[seed_demo] match restored  : {report.match_restored}")
        print(f"[seed_demo] squad created   : {report.squad_members_created}")
        print(f"[seed_demo] innings created : {report.innings_created}")
        if report.dry_run:
            print("[seed_demo] Dry-run complete — no writes performed.")
        elif report.writes_performed:
            print("[seed_demo] Demo data seeded successfully.")
        else:
            print("[seed_demo] All demo data already present — nothing to do.")
    except Exception as exc:
        print(f"[seed_demo] ERROR: {exc}", file=sys.stderr)
        return 1
    finally:
        session.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
