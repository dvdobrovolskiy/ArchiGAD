import argparse
import json
from .connection import discover


def main():
    parser = argparse.ArgumentParser(description="ArchiGAD — AI assistant for Archicad")
    parser.add_argument("--port", type=int, help="Explicit Archicad port (19723..19743)")
    parser.add_argument("--probe", action="store_true", help="List live instances; no AI requests or model edits")
    parser.add_argument("--inspect", action="store_true", help="Read connected project context; requires --port")
    args = parser.parse_args()
    if args.probe: print(json.dumps(discover(), indent=2)); return
    if args.inspect:
        if not args.port: parser.error("--inspect requires --port")
        from .backend import Backend
        print(Backend(args.port).context_text()); return
    from .ui import main as show
    show(args.port)


if __name__ == "__main__": main()
