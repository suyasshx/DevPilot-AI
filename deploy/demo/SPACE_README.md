---
title: DevPilot AI
emoji: 🧪
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
short_description: Autonomous API QA agent that finds bugs from an OpenAPI spec
---

# DevPilot AI: live demo

An autonomous API testing platform: it reads an OpenAPI contract, generates contract-grounded
tests (grounded with RAG over QA rules and past bug reports), runs them against a live API and
classifies every failure with a 5-way taxonomy.

Click **Try the live demo** to get a private, temporary workspace. The bundled sample
e-commerce API has **4 planted bugs**; the agent's runs show it finding all of them.

Source code: https://github.com/suyasshx/DevPilot-AI

This demo resets on restart. Workspaces are deleted after 24 hours.
