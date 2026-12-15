---
id: err-option-unknown-node
title: "Fixture"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: []
---

## scene intro

Quel chemin prends-tu ?

-> path

## choice path

```yaml
prompt: "Quel chemin prends-tu ?"
options:
  - { label: "Le pont", to: bridge }
  - { label: "Les saules", to: nowhere }
```

## scene bridge

Le pont tremble.

-> END

## scene willows

Les saules plient.

-> END
