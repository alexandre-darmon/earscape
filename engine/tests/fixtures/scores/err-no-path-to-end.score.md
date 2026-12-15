---
id: err-no-path-to-end
title: "Fixture"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: []
---

## scene intro

Il pleut sur Vaulx.

-> path

## choice path

```yaml
prompt: "Quel chemin prends-tu ?"
options:
  - { label: "Recommencer", to: intro }
  - { label: "Recommencer encore", to: intro }
```
