---
id: err-predecessor-not-scene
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
  - { label: "Le pont", to: bridge }
  - { label: "Plus loin", to: second }
```

## choice second

```yaml
prompt: "Et maintenant ?"
options:
  - { label: "Le pont", to: bridge }
  - { label: "Encore le pont", to: bridge }
```

## scene bridge

Le pont tremble.

-> END
