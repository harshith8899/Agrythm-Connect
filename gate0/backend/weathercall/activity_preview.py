"""Local ACK-132 rehearsal. Use synthetic data only."""
import argparse
import json
from datetime import date
from pathlib import Path

from .activity_followup import FollowUps, STATES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="ack132-preview.sqlite")
    commands = parser.add_subparsers(dest="command", required=True)
    stage = commands.add_parser("stage")
    stage.add_argument("workbook", type=Path)
    stage.add_argument("mapping", type=Path)
    plan = commands.add_parser("agenda")
    plan.add_argument("day", type=date.fromisoformat)
    answer = commands.add_parser("answer")
    answer.add_argument("day", type=date.fromisoformat)
    answer.add_argument("event")
    answer.add_argument("activity")
    answer.add_argument("status", choices=sorted(STATES))
    answer.add_argument("feedback", nargs="?", default="")
    answer.add_argument("--reason", default="")
    answer.add_argument("--actual")
    answer.add_argument("--revised")
    export = commands.add_parser("export")
    export.add_argument("output", type=Path)
    args = parser.parse_args()
    store = FollowUps(args.db)
    try:
        if args.command == "stage":
            if args.workbook.suffix.lower() != ".xlsx":
                parser.error("Use an .xlsx file")
            rows = json.loads(args.mapping.read_text(encoding="utf-8"))
            if not rows:
                parser.error("Provide verified activity mappings")
            raw = args.workbook.read_bytes()
            if store.db.execute("SELECT 1 FROM sources WHERE original<>?", (raw,)).fetchone():
                parser.error("Use a separate preview database for a different workbook")
            store.ingest(raw, rows)
            print("Staged", len(rows), "activities")
        elif args.command == "agenda":
            print(json.dumps(store.agenda(args.day), indent=2, ensure_ascii=False))
        elif args.command == "answer":
            store.record(args.event, args.activity, args.day, args.status, args.feedback,
                         args.reason, args.actual, args.revised)
            print("Recorded", args.activity, args.status)
        else:
            sources = store.db.execute("SELECT digest FROM sources").fetchall()
            if len(sources) != 1 or args.output.suffix.lower() != ".xlsx":
                parser.error("Stage one workbook and select a new .xlsx filename")
            data = store.export(sources[0][0])
            with args.output.open("xb") as output:
                output.write(data)
            print("Saved", args.output)
    finally:
        store.db.close()


if __name__ == "__main__":
    main()
