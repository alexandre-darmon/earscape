"""Command line of immerscore (PRD 13.2).

Heavy modules are imported inside each command, so `immerscore check` starts fast.
Commands of later milestones are registered with their options and exit with code 2.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EXIT_OK, EXIT_ERRORS, EXIT_USAGE = 0, 1, 2

NOT_YET = {
    "cast": "M2",
    "render": "M2 for the plain variant, M3 for the rich variant",
    "pick": "M2",
    "eval": "M3 for --audio, M5 for --talk",
    "publish": "M4",
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="immerscore",
        description="Render Earscape partitions into interactive audio stories.",
        epilog="Example: immerscore check stories/ep00-la-crue",
    )
    parser.add_argument(
        "--engine",
        choices=["fake"],
        help="use this engine for every kind (also IMMERSCORE_ENGINE=fake). The lock then goes to .cache/",
    )
    commands = parser.add_subparsers(dest="command", metavar="<command>")

    doctor = commands.add_parser(
        "doctor",
        help="check Python, uv, ffmpeg, free RAM, engine extras, model files, the SOFA file and API keys",
        description="Check what is installed. A missing optional item never stops the command.",
    )
    doctor.add_argument("--fetch-assets", action="store_true", help="download the HRTF (SOFA) file into .cache/")

    check = commands.add_parser(
        "check",
        help="validate a story: errors and warnings with line numbers, then stats",
        description="Parse and validate a story (PRD 11.11). Exit code 1 on any error.",
    )
    check.add_argument("story", help="story folder, for example stories/ep00-la-crue")
    check.add_argument(
        "--json", action="store_true", help="print the findings, the stats and the parsed story graph as JSON"
    )

    graph = commands.add_parser(
        "graph", help="write the branch diagram of a story", description="Write the branch diagram."
    )
    graph.add_argument("story", help="story folder")
    graph.add_argument(
        "--format", choices=["mermaid", "dot"], default="mermaid", help="Mermaid (default) or Graphviz DOT"
    )
    graph.add_argument("--out", metavar="FILE", help="write to FILE; a .md file gets a title line and a fenced block")

    cast = commands.add_parser(
        "cast",
        help="generate the same line in N candidate voices and add them to review.html",
        description="Casting: N candidate voices of the character's engine say the same line (M2).",
    )
    cast.add_argument("story", help="story folder")
    cast.add_argument("name", metavar="NAME", help="cast name, for example BASTIEN")
    cast.add_argument("--candidates", type=int, default=4, metavar="N", help="number of candidate voices (default 4)")
    cast.add_argument("--line", metavar="TEXT", help="the line to say (default: the character's first line)")

    render = commands.add_parser(
        "render",
        help="plan, generate, mix, encode, evaluate and export a story",
        description="Render a story (PRD 13.1). Only missing assets are generated.",
    )
    render.add_argument("story", help="story folder")
    render.add_argument(
        "--variant", choices=["plain", "rich", "both"], default="both", help="variants to render (default both)"
    )
    render.add_argument("--only", metavar="NODE", help="render only this node")
    render.add_argument("--takes", type=int, default=2, metavar="N", help="takes per spoken line (default 2)")
    render.add_argument("--cue-takes", type=int, default=1, metavar="N", help="takes per sound cue (default 1)")
    render.add_argument(
        "--no-generate", action="store_true", help="fail if an asset is missing instead of generating it"
    )
    render.add_argument("--prune", action="store_true", help="remove lock entries whose key is no longer planned")
    render.add_argument("--strict", action="store_true", help="exit with code 1 when a blocking eval fails")

    pick = commands.add_parser(
        "pick", help="pin a take in the lock (chosen_by: owner)", description="Pin a take in score.lock.json."
    )
    pick.add_argument("story", help="story folder")
    pick.add_argument("asset_key", metavar="asset-key", help="16-character asset key, as shown in review.html")
    pick.add_argument("take", type=int, help="take number")

    evaluate = commands.add_parser(
        "eval",
        help="run the audio evals or the talk evals",
        description="Audio evals (PRD 16.1) and talk evals (16.2).",
    )
    evaluate.add_argument("story", help="story folder")
    evaluate.add_argument("--audio", action="store_true", help="run the audio evals on the last render")
    evaluate.add_argument("--talk", action="store_true", help="run the golden set against /api/talk")
    evaluate.add_argument("--endpoint", metavar="URL", help="base URL of the web app for --talk")
    evaluate.add_argument("--golden", metavar="FILE", help="golden set (default: stories/<id>/talk-golden.jsonl)")

    publish = commands.add_parser(
        "publish",
        help="upload dist/<story>/ to Vercel Blob and print the test links",
        description="Publish a rendered story (PRD 13.8).",
    )
    publish.add_argument("story", help="story folder")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return EXIT_USAGE
    from .engines.base import EngineError, forced_engine

    try:
        args.forced = forced_engine(args.engine)
    except EngineError as exc:
        print(f"immerscore: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if args.command in NOT_YET:
        print(f"immerscore {args.command}: not implemented yet ({NOT_YET[args.command]})", file=sys.stderr)
        return EXIT_USAGE
    handler = {"doctor": cmd_doctor, "check": cmd_check, "graph": cmd_graph}[args.command]
    return handler(args)


def _story_folder(args: argparse.Namespace) -> Path | None:
    folder = Path(args.story)
    if not folder.is_dir():
        print(f"immerscore {args.command}: story folder not found: {folder}", file=sys.stderr)
        return None
    return folder


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" + ("" if count == 1 else "s")


def cmd_doctor(args: argparse.Namespace) -> int:
    from . import doctor

    if args.fetch_assets:
        print(doctor.fetch_assets())
        return EXIT_OK
    items = doctor.run(forced=args.forced)
    for item in items:
        print(item.format())
    missing_required = [item for item in items if item.required and item.status == "MISSING"]
    missing = [item for item in items if item.status == "MISSING"]
    print(f"doctor: {_plural(len(missing), 'item')} missing, {len(missing_required)} of them required")
    return EXIT_ERRORS if missing_required else EXIT_OK


def _tts_engines(folder: Path) -> list[str]:
    from . import paths
    from .engines.base import EngineError, EngineRegistry
    from .score.validate import DEFAULT_TTS_ENGINES

    try:
        listed = EngineRegistry.from_root(paths.find_root(folder)).order("tts")
    except (EngineError, OSError, ValueError):
        listed = []
    return list(dict.fromkeys([*listed, *DEFAULT_TTS_ENGINES]))


def cmd_check(args: argparse.Namespace) -> int:
    from .score.validate import check_story

    folder = _story_folder(args)
    if folder is None:
        return EXIT_USAGE
    result = check_story(folder, _tts_engines(folder))
    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
        return EXIT_ERRORS if result.errors else EXIT_OK
    for finding in result.findings:
        print(finding.format())
    if result.stats:
        for message in result.stats.messages():
            print(f"{result.story.score_file}: info: {message}")
    print(f"check: {_plural(len(result.errors), 'error')}, {_plural(len(result.warnings), 'warning')}")
    return EXIT_ERRORS if result.errors else EXIT_OK


def cmd_graph(args: argparse.Namespace) -> int:
    from .score import graph
    from .score.parser import load_story

    folder = _story_folder(args)
    if folder is None:
        return EXIT_USAGE
    story, findings = load_story(folder)
    errors = [item for item in findings if item.level == "error"]
    if errors:
        print(f"immerscore graph: the story has {_plural(len(errors), 'error')}, run immerscore check", file=sys.stderr)
    if args.out and args.out.endswith(".md"):
        text = graph.to_markdown(story, args.format)
    else:
        text = graph.to_mermaid(story) if args.format == "mermaid" else graph.to_dot(story)
    if not args.out:
        sys.stdout.write(text)
        return EXIT_OK
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"wrote {out}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
