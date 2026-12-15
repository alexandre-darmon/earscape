"""Branch diagram of a story: Mermaid flowchart (default, renders on GitHub) or Graphviz DOT.

Edges are labeled: conditions on transitions, labels on choice options, outcomes on talk nodes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import END, Choice, Scene, Story, Talk


@dataclass(frozen=True)
class Edge:
    source: str
    target: str
    kind: str  # "transition", "option" or "outcome"
    label: str | None = None
    line: int | None = None


def edges(story: Story) -> list[Edge]:
    """Every edge of the story, in file order, whatever its condition."""
    found: list[Edge] = []
    for node in story.nodes.values():
        if isinstance(node, Scene):
            for transition in node.transitions:
                label = f"if {transition.if_}" if transition.if_ else None
                found.append(Edge(node.id, transition.to, "transition", label, transition.line))
        elif isinstance(node, Choice):
            for option in node.options:
                label = option.label + (f" (if {option.if_})" if option.if_ else "")
                found.append(Edge(node.id, option.to, "option", label, option.line))
        elif isinstance(node, Talk):
            for outcome, target in node.outcomes.items():
                found.append(Edge(node.id, target, "outcome", outcome, node.field_lines.get("outcomes")))
    return found


def _mermaid_id(node_id: str) -> str:
    return "n_" + node_id.replace("-", "_")


# Characters that break a quoted Mermaid label, as Mermaid entity codes. A line break becomes a space.
_MERMAID_CODES = {
    "#": "#35;",
    "&": "#amp;",
    '"': "#quot;",
    "|": "#124;",
    "<": "#lt;",
    ">": "#gt;",
    "`": "#96;",
    "\n": " ",
    "\r": " ",
}


def _mermaid_text(text: str) -> str:
    return "".join(_MERMAID_CODES.get(char, char) for char in text)


def to_mermaid(story: Story) -> str:
    """A Mermaid flowchart, top to bottom."""
    lines = ["flowchart TD"]
    for node in story.nodes.values():
        name = _mermaid_id(node.id)
        if isinstance(node, Choice):
            lines.append(f'    {name}{{"{_mermaid_text(node.id)}"}}')
        elif isinstance(node, Talk):
            label = f"{node.id}: talk with {node.character}" if node.character else node.id
            lines.append(f'    {name}(["{_mermaid_text(label)}"])')
        else:
            lines.append(f'    {name}["{_mermaid_text(node.id)}"]')
    all_edges = edges(story)
    if any(edge.target == END for edge in all_edges):
        lines.append(f'    {_mermaid_id(END)}(("END"))')
    for edge in all_edges:
        arrow = f'-->|"{_mermaid_text(edge.label)}"|' if edge.label else "-->"
        lines.append(f"    {_mermaid_id(edge.source)} {arrow} {_mermaid_id(edge.target)}")
    if story.front.start in story.nodes:
        lines.append("    classDef start stroke-width:3px")
        lines.append(f"    class {_mermaid_id(story.front.start)} start")
    return "\n".join(lines) + "\n"


def _dot_text(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return f'"{escaped}"'


def to_dot(story: Story) -> str:
    """A Graphviz DOT digraph."""
    lines = [f"digraph {_dot_text(story.front.id or 'story')} {{", "    rankdir=TB;"]
    for node in story.nodes.values():
        if isinstance(node, Choice):
            attrs = "shape=diamond"
        elif isinstance(node, Talk):
            label = f"{node.id}\ntalk with {node.character}" if node.character else node.id
            attrs = f"shape=hexagon, label={_dot_text(label)}"
        else:
            attrs = "shape=box"
        if node.id == story.front.start:
            attrs += ", penwidth=3"
        lines.append(f"    {_dot_text(node.id)} [{attrs}];")
    all_edges = edges(story)
    if any(edge.target == END for edge in all_edges):
        lines.append(f"    {_dot_text(END)} [shape=doublecircle];")
    for edge in all_edges:
        attrs = f" [label={_dot_text(edge.label)}]" if edge.label else ""
        lines.append(f"    {_dot_text(edge.source)} -> {_dot_text(edge.target)}{attrs};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def to_markdown(story: Story, fmt: str = "mermaid") -> str:
    """A short title line and the diagram in a fenced block, for docs/graphs/."""
    body = to_mermaid(story) if fmt == "mermaid" else to_dot(story)
    title = story.front.title or story.front.id
    return f"# Branch graph: {title} ({story.front.id})\n\n```{fmt}\n{body}```\n"
