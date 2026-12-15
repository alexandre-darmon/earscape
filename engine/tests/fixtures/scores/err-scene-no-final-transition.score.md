---
id: err-scene-no-final-transition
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
  - { label: "Les saules", to: willows }
```

## scene bridge

Le pont tremble.

-> END

## scene willows

Les saules plient.
