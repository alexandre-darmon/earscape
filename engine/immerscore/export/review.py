"""The review page `dist/<story id>/review.html` (PRD 13.7): listen, compare takes, pick.

One static page that works when opened from disk: the data is embedded in the page (also as JSON in
a `<script type="application/json" id="review-data">` block, for tools), and the audio files are
relative paths: segments, loops and clips next to the page, takes and casting candidates under
`review/`. No external file, font or script.

Sections:

- Evals: one row per audio eval, and the flagged lines.
- Segments: for each scene and variant a player, the loop of rich scenes followed by a choice or a
  talk node, and the clips of choice and talk nodes (reprompt, replies, fillers).
- Assets: for each asset its text or prompt, every take with a player and its scores, the chosen
  take (automatic or picked by the owner), and the command
  `uv run --project engine immerscore pick <story> <key> <take>` with a copy button. Flagged assets
  (every take fails a check) are highlighted.
- Casting: the candidates written by `immerscore cast`, when there are any.

Usage: `write_review(path, review_data(...))`. The page copy is in English, like the command line.
"""

from __future__ import annotations

import html
import json
import shlex
from pathlib import Path
from typing import Any

from ..cache import write_text

REVIEW_FILE = "review.html"
REVIEW_DIR = "review"


def pick_command(story_arg: str, key: str, take: int, forced: str | None = None) -> str:
    """`uv run --project engine immerscore pick <story> <key> <take>`, with `--engine fake` when the render forced it.

    The owner pastes it in the repository root, like every immerscore command of the README: after
    `uv sync --project engine`, a bare `immerscore` is not on the PATH.
    """
    engine = f"--engine {forced} " if forced else ""
    return f"uv run --project engine immerscore {engine}pick {shlex.quote(story_arg)} {key} {take}"


def asset_entry(
    asset: Any,
    lock: Any,
    cache: Any,
    take_files: dict[tuple[str, int], str],
    story_arg: str,
    forced: str | None = None,
) -> dict[str, Any] | None:
    """What the page shows for one planned asset, or None when it has no take in the cache yet.

    With a forced engine (`--engine fake`) the pick command keeps the option, so it writes to the same
    lock as the render (in `.cache/`), never to the committed one.
    """
    from ..generate import chosen_take

    takes = cache.takes(asset.kind, asset.key)
    if not takes:
        return None
    meta = cache.read_meta(asset.kind, asset.key)
    chosen = chosen_take(asset, lock, cache)
    entry = lock.entry(asset.key) or {}
    rows = []
    for take in takes:
        info = meta.get("takes", {}).get(str(take)) or {}
        scores = info.get("scores") or {}
        rows.append(
            {
                "take": take,
                "src": take_files.get((asset.key, take)),
                "seconds": info.get("seconds"),
                "seed": info.get("seed"),
                "engine": info.get("engine"),
                "fallback_from": info.get("fallback_from"),
                "cer": scores.get("cer"),
                "duration_ratio": scores.get("duration_ratio"),
                "rejected": list(info.get("rejected") or []),
                "transcript": info.get("transcript"),
                "chosen": take == chosen,
                "command": pick_command(story_arg, asset.key, take, forced),
            }
        )
    return {
        "key": asset.key,
        "kind": asset.kind,
        "refs": asset.refs,
        "variants": asset.variants,
        "who": asset.who,
        "text": asset.request.text,
        "prompt": asset.request.prompt,
        "prompt_en": asset.request.prompt_en,
        "engine": asset.engine,
        "line": asset.line,
        "chosen_take": chosen,
        "chosen_by": "owner" if lock.is_owner(asset.key) else ("auto" if entry else None),
        "flagged": bool(meta.get("flagged")),
        "flag_reasons": list(meta.get("flag_reasons") or []),
        "takes": rows,
    }


def review_data(
    *,
    story: Any,
    plan: Any,
    lock: Any,
    cache: Any,
    story_arg: str,
    rendered_at: str,
    variants: list[str],
    media: list[dict[str, Any]],
    take_files: dict[tuple[str, int], str],
    casting: list[dict[str, Any]],
    evals: dict[str, Any],
    forced: str | None = None,
) -> dict[str, Any]:
    """Everything the page shows, as JSON-ready data.

    `media` lists the segments, loops and clips: `{kind, node, variant, ref, src, duration, text, who}`.
    `take_files` maps (asset key, take) to its file under review/. `casting` lists
    `{name, engine, text, style, candidates: [{voice, src, duration}]}`. `evals` is `EvalReport.to_dict()`.
    """
    nodes: list[dict[str, Any]] = []
    by_node: dict[str, list[dict[str, Any]]] = {}
    for asset in plan.assets.values():
        entry = asset_entry(asset, lock, cache, take_files, story_arg, forced)
        if entry is not None:
            node = asset.uses[0].node if asset.uses else "?"
            by_node.setdefault(node, []).append(entry)
    for node in story.nodes.values():
        nodes.append(
            {
                "id": node.id,
                "type": node.type,
                "media": [item for item in media if item["node"] == node.id],
                "assets": by_node.get(node.id, []),
            }
        )
    return {
        "story": {
            "id": story.front.id,
            "title": story.front.title,
            "version": story.front.version,
            "folder": story_arg,
        },
        "rendered_at": rendered_at,
        "variants": variants,
        "evals": {
            "passed": evals.get("passed"),
            "rows": [
                {key: row.get(key) for key in ("id", "name", "blocking", "threshold", "status", "summary", "notes")}
                | {"failures": [item for item in row.get("items", []) if item.get("passed") is False][:30]}
                for row in evals.get("rows", [])
            ],
        },
        "nodes": nodes,
        "casting": casting,
    }


# HTML -----------------------------------------------------------------------------------------------------------

STYLE = """
body { font: 15px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  color: #1d1d1f; background: #fafafa; margin: 0; }
main { max-width: 1100px; margin: 0 auto; padding: 24px; }
h1 { font-size: 24px; margin: 0 0 4px; }
h2 { font-size: 19px; margin: 32px 0 8px; border-bottom: 1px solid #ddd; padding-bottom: 4px; }
h3 { font-size: 16px; margin: 24px 0 8px; }
nav a { margin-right: 16px; }
.muted { color: #666; }
table { border-collapse: collapse; width: 100%; margin: 8px 0; background: #fff; }
th, td { border: 1px solid #e2e2e2; padding: 4px 8px; text-align: left; vertical-align: top; }
th { background: #f2f2f2; font-weight: 600; }
audio { height: 32px; width: 260px; vertical-align: middle; }
code { font: 13px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; background: #f2f2f2; padding: 1px 4px; }
.asset { background: #fff; border: 1px solid #e2e2e2; border-left: 4px solid #e2e2e2; padding: 8px 12px;
  margin: 8px 0; }
.asset.flagged { border-left-color: #c62828; background: #fff5f5; }
.badge { display: inline-block; font-size: 12px; padding: 0 6px; border-radius: 3px; background: #eee; }
.pass { background: #e3f4e6; color: #1b5e20; }
.fail, .error { background: #fde7e7; color: #b71c1c; }
.skipped { background: #f1f1f1; color: #555; }
.flag { background: #c62828; color: #fff; }
tr.chosen td { background: #f3f8ff; font-weight: 600; }
button { font: inherit; font-size: 12px; padding: 1px 8px; cursor: pointer; }
.text { margin: 4px 0; }
"""

SCRIPT = """
document.addEventListener("click", function (event) {
  var button = event.target.closest("button[data-copy]");
  if (!button) return;
  var text = button.getAttribute("data-copy");
  function done() { button.textContent = "Copied"; setTimeout(function () { button.textContent = "Copy"; }, 1500); }
  function fallback() {
    var area = document.createElement("textarea");
    area.value = text; document.body.appendChild(area); area.select();
    try { document.execCommand("copy"); done(); } catch (e) { window.prompt("Copy this command:", text); }
    document.body.removeChild(area);
  }
  if (navigator.clipboard && window.isSecureContext) {
    navigator.clipboard.writeText(text).then(done, fallback);
  } else {
    fallback();
  }
});
"""


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _badge(status: Any) -> str:
    return f'<span class="badge {_e(status)}">{_e(status)}</span>'


def _audio(src: str | None) -> str:
    if not src:
        return '<span class="muted">no file</span>'
    return f'<audio controls preload="none" src="{_e(src)}"></audio>'


def _number(value: Any, pattern: str) -> str:
    return pattern.format(value) if isinstance(value, int | float) else "n/a"


def _evals_html(evals: dict[str, Any]) -> list[str]:
    passed = evals.get("passed")
    verdict = "not run" if passed is None else ("pass" if passed else "fail")
    out = ['<h2 id="evals">Evals</h2>', f"<p>Blocking evals: {_badge(verdict)}</p>"]
    out.append("<table><tr><th>Eval</th><th>Blocking</th><th>Threshold</th><th>Result</th><th>Summary</th></tr>")
    for row in evals.get("rows", []):
        out.append(
            f"<tr><td>{_e(row['name'])}</td><td>{'yes' if row.get('blocking') else 'warning'}</td>"
            f"<td>{_e(row.get('threshold'))}</td><td>{_badge(row.get('status'))}</td><td>{_e(row.get('summary'))}"
        )
        failures = row.get("failures") or []
        if failures:
            out.append("<ul>")
            out += [
                f"<li><code>{_e(item['what'])}</code>: {_e(item.get('value'))} {_e(item.get('detail'))}</li>"
                for item in failures
            ]
            out.append("</ul>")
        out.append("</td></tr>")
    out.append("</table>")
    notes = [note for row in evals.get("rows", []) for note in row.get("notes") or []]
    if notes:
        out.append("<h3>Flagged lines</h3><ul>")
        out += [f"<li>{_e(note)}</li>" for note in notes]
        out.append("</ul>")
    return out


def _media_html(node: dict[str, Any]) -> list[str]:
    media = node["media"]
    if not media:
        return ['<p class="muted">No audio in this render.</p>']
    out = ["<table><tr><th>Audio</th><th>Variant</th><th>Player</th><th>Duration</th><th>Text</th></tr>"]
    for item in media:
        label = {"segment": "segment", "loop": "loop"}.get(item["kind"], item.get("ref") or item["kind"])
        who = f"{item['who']}: " if item.get("who") else ""
        out.append(
            f"<tr><td>{_e(label)}</td><td>{_e(item['variant'])}</td><td>{_audio(item['src'])}</td>"
            f"<td>{_number(item.get('duration'), '{:.1f} s')}</td><td>{_e(who)}{_e(item.get('text'))}</td></tr>"
        )
    out.append("</table>")
    return out


def _asset_html(asset: dict[str, Any]) -> list[str]:
    flagged = " flagged" if asset["flagged"] else ""
    out = [f'<div class="asset{flagged}" id="asset-{_e(asset["key"])}">']
    title = f'<strong>{_e(", ".join(asset["refs"]))}</strong> <span class="badge">{_e(asset["kind"])}</span> '
    title += f'<code>{_e(asset["key"])}</code> <span class="muted">{_e(" and ".join(asset["variants"]))}'
    title += f", engine {_e(asset['engine'])}, line {_e(asset['line'])}</span>"
    if asset["flagged"]:
        title += ' <span class="badge flag">flagged</span>'
    out.append(f"<div>{title}</div>")
    if asset.get("text"):
        who = f"{asset['who']}: " if asset.get("who") else ""
        out.append(f'<div class="text">{_e(who)}« {_e(asset["text"])} »</div>')
    if asset.get("prompt"):
        out.append(f'<div class="text">Prompt: {_e(asset["prompt"])}</div>')
    if asset.get("prompt_en"):
        out.append(f'<div class="text muted">English prompt: {_e(asset["prompt_en"])}</div>')
    if asset["flag_reasons"]:
        out.append(f'<div class="text">Every take fails: {_e("; ".join(asset["flag_reasons"]))}</div>')
    out.append(
        "<table><tr><th>Take</th><th>Player</th><th>Duration</th><th>CER</th><th>Ratio</th>"
        "<th>Checks</th><th>Pick</th></tr>"
    )
    for take in asset["takes"]:
        chosen = ' class="chosen"' if take["chosen"] else ""
        label = f"{take['take']}"
        if take["chosen"]:
            label += f" (chosen, {_e(asset['chosen_by'] or 'auto')})"
        checks = "; ".join(take["rejected"]) or ("ok" if asset["kind"] == "line" else "")
        engine = f'<br><span class="muted">{_e(take["engine"])}, seed {_e(take["seed"])}'
        if take.get("fallback_from"):
            engine += f", fallback from {_e(take['fallback_from'])}"
        engine += "</span>"
        transcript = f'<br><span class="muted">Heard: {_e(take["transcript"])}</span>' if take.get("transcript") else ""
        out.append(
            f"<tr{chosen}><td>{label}{engine}</td><td>{_audio(take['src'])}</td>"
            f"<td>{_number(take.get('seconds'), '{:.2f} s')}</td><td>{_number(take.get('cer'), '{:.1%}')}</td>"
            f"<td>{_number(take.get('duration_ratio'), '{:.2f}')}</td><td>{_e(checks)}{transcript}</td>"
            f"<td><code>{_e(take['command'])}</code> "
            f'<button type="button" data-copy="{_e(take["command"])}">Copy</button></td></tr>'
        )
    out.append("</table></div>")
    return out


def _casting_html(casting: list[dict[str, Any]]) -> list[str]:
    out = ['<h2 id="casting">Casting</h2>']
    if not casting:
        out.append(
            '<p class="muted">No casting candidates. Run <code>immerscore cast &lt;story&gt; &lt;NAME&gt;</code>.</p>'
        )
        return out
    for group in casting:
        out.append(f'<h3>{_e(group["name"])} <span class="muted">({_e(group.get("engine"))})</span></h3>')
        out.append(f'<div class="text">« {_e(group.get("text"))} »</div>')
        if group.get("style"):
            out.append(f'<div class="text muted">Style: {_e(group["style"])}</div>')
        out.append("<table><tr><th>Voice</th><th>Player</th><th>Duration</th></tr>")
        for item in group.get("candidates", []):
            out.append(
                f"<tr><td><code>{_e(item['voice'])}</code></td><td>{_audio(item.get('src'))}</td>"
                f"<td>{_number(item.get('duration'), '{:.1f} s')}</td></tr>"
            )
        out.append("</table>")
        out.append(f'<p class="muted">Set the chosen voice of {_e(group["name"])} in cast.yaml.</p>')
    return out


def render_html(data: dict[str, Any]) -> str:
    """The whole page as one string."""
    story = data["story"]
    title = f"Review: {story['title'] or story['id']} {story['version']}"
    out = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="robots" content="noindex">',
        f"<title>{_e(title)}</title><style>{STYLE}</style></head><body><main>",
        f"<h1>{_e(title)}</h1>",
        f'<p class="muted">Story folder <code>{_e(story["folder"])}</code>, '
        f"rendered {_e(data['rendered_at'] or NOT_RENDERED)}, "
        f"variants {_e(' and '.join(data['variants']) or 'none')}.</p>",
        '<nav><a href="#evals">Evals</a><a href="#segments">Segments</a><a href="#assets">Assets</a>'
        '<a href="#casting">Casting</a></nav>',
    ]
    out += _evals_html(data["evals"])
    out.append('<h2 id="segments">Segments, loops and clips</h2>')
    for node in data["nodes"]:
        out.append(f'<h3>{_e(node["id"])} <span class="muted">({_e(node["type"])})</span></h3>')
        out += _media_html(node)
    out.append('<h2 id="assets">Assets and takes</h2>')
    out.append(
        '<p class="muted">The chosen take is highlighted. To use another take, copy its command and run it, '
        "then render again.</p>"
    )
    for node in data["nodes"]:
        if not node["assets"]:
            continue
        out.append(f"<h3>{_e(node['id'])}</h3>")
        for asset in node["assets"]:
            out += _asset_html(asset)
    out += _casting_html(data.get("casting") or [])
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out.append(f"{DATA_MARKER}{payload}</script>")
    out.append(f"<script>{SCRIPT}</script>")
    out.append("</main></body></html>")
    return "\n".join(out) + "\n"


NOT_RENDERED = "not rendered yet"
DATA_MARKER = '<script type="application/json" id="review-data">'


def empty_review_data(story: Any, story_arg: str) -> dict[str, Any]:
    """A page with no render yet: only the casting section has content (`immerscore cast` before any render)."""
    return {
        "story": {
            "id": story.front.id,
            "title": story.front.title,
            "version": story.front.version,
            "folder": story_arg,
        },
        "rendered_at": None,
        "variants": [],
        "evals": {"passed": None, "rows": []},
        "nodes": [],
        "casting": [],
    }


def read_review_data(path: Path) -> dict[str, Any] | None:
    """The data embedded in an existing review page, or None when there is no readable page."""
    try:
        page = Path(path).read_text(encoding="utf-8")
        start = page.index(DATA_MARKER) + len(DATA_MARKER)
        data = json.loads(page[start : page.index("</script>", start)].replace("<\\/", "</"))
    except (OSError, ValueError):
        return None
    needed = ("story", "rendered_at", "variants", "evals", "nodes")
    return data if isinstance(data, dict) and all(key in data for key in needed) else None


def write_review(path: Path, data: dict[str, Any]) -> Path:
    write_text(Path(path), render_html(data))
    return Path(path)


def review_files(data: dict[str, Any]) -> set[str]:
    """Files under review/ the page points to (paths relative to review/)."""
    prefix = f"{REVIEW_DIR}/"
    found: set[str] = set()
    for node in data["nodes"]:
        for asset in node["assets"]:
            found |= {take["src"][len(prefix) :] for take in asset["takes"] if (take["src"] or "").startswith(prefix)}
    for group in data.get("casting") or []:
        for item in group.get("candidates", []):
            if (item.get("src") or "").startswith(prefix):
                found.add(item["src"][len(prefix) :])
    return found
