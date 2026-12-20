"""CLI entry point for JobSearchAI.

Usage:
  python run.py serve          # Start the local web dashboard on http://127.0.0.1:8000
  python run.py scan           # Scan ATS boards + funding RSS feeds into SQLite
  python run.py digest         # Send daily JD digest email (+ optional Telegram)
  python run.py check-replies  # Poll email inbox for `#JOB_ID feedback` replies
"""

from __future__ import annotations

import json
import sys

from app import db, pipeline, server


def main() -> None:
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "serve").lower()
    db.init_db()

    if cmd == "serve":
        port = int(sys.argv[2]) if len(sys.argv) > 2 else 8000
        server.start_server(port=port)
    elif cmd == "scan":
        max_co = int(sys.argv[2]) if len(sys.argv) > 2 else None
        res = pipeline.run_scan(max_companies=max_co)
        print(json.dumps(res, indent=2))
    elif cmd == "digest":
        res = pipeline.send_daily_digest()
        print(json.dumps(res, indent=2))
    elif cmd == "check-replies":
        res = pipeline.process_email_feedback_replies()
        print(json.dumps(res, indent=2))
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
