---
id: err-predecessors-two-scenes
title: "Fixture"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: [clue]
---

## scene intro

Il pleut sur Vaulx.

-> path if clue
-> detour

## scene detour

Tu fais un détour.

-> path

## choice path

```yaml
prompt: "Quel chemin prends-tu ?"
options:
  - { label: "Le pont", to: bridge }
  - { label: "Les saules", to: bridge }
```

## scene bridge

Le pont tremble.

-> END
