---
id: err-scene-cycle
title: "Fixture"
lang: fr
version: 0.1.0
status: draft
start: intro
flags: [done]
---

## scene intro

Il pleut sur Vaulx.

-> first

## scene first

Tu marches.

@set done
-> second

## scene second

Tu marches encore.

-> first if !done
-> END
