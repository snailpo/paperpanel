#!/usr/bin/env python3
import json
import sys
from pathlib import Path

DONE_JSON = Path("/home/snailpo/epaper_dashboard/done.json")

def load():
    if DONE_JSON.exists():
        return json.loads(DONE_JSON.read_text(encoding="utf-8"))
    return {"done_ids": []}

def save(obj):
    DONE_JSON.write_text(json.dumps(obj, indent=2), encoding="utf-8")

def main():
    if len(sys.argv) < 3:
        print("Usage:")
        print("  mark_done.py done <id>")
        print("  mark_done.py undo <id>")
        print("Example:")
        print("  mark_done.py done p1")
        sys.exit(1)

    cmd = sys.argv[1].lower()
    tid = sys.argv[2].strip()

    obj = load()
    s = set(obj.get("done_ids", []))

    if cmd == "done":
        s.add(tid)
    elif cmd == "undo":
        s.discard(tid)
    else:
        print("Command must be: done or undo")
        sys.exit(1)

    obj["done_ids"] = sorted(s)
    save(obj)
    print(f"{cmd.upper()}: {tid}")

if __name__ == "__main__":
    main()
