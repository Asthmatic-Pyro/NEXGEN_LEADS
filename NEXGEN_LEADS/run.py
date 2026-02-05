#!/usr/bin/env python
"""CLI entry point - run outreach without the web server."""
import sys

def main():
    from backend.config import validate_config
    missing = validate_config()
    if missing:
        print(f"Missing config: {', '.join(missing)}. Set in .env", file=sys.stderr)
        sys.exit(1)
    from backend.graph import create_outreach_graph
    result = create_outreach_graph().invoke({})
    print(f"Sent: {result.get('sent_count', 0)}")
    for e in result.get("errors", []):
        print(f"  Error: {e}", file=sys.stderr)

if __name__ == "__main__":
    main()
