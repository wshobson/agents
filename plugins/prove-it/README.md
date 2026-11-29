# Prove It

A markdown-only skill for verifying work before it is reported as done. Before an agent claims a change is done, fixed, working or passing, the skill makes it name the claim in one sentence, run the smallest real check that could prove the claim wrong, show the evidence, and state exactly what was checked and what was not.

## Disclosure

This plugin is submitted by the maintainer of the upstream [`DeadInternetStudios/100x-engineer-skill`](https://github.com/DeadInternetStudios/100x-engineer-skill) suite (MIT), from which this skill is vendored. Upstream it is published as a standalone single-file skill (`prove-it` v0.2.0) meant to be copied on its own.

## What it does

- Picks the smallest check that matches the claim: a test that fails without the change and passes with it, a build, running the thing itself, a screenshot for anything visual, row counts for data changes.
- Requires the check to run after the last edit, with output the reader can see.
- Requires the report to state its scope plainly, including anything left unverified and the command that would settle it.

## What it does not do

It runs no code and adds no tooling. The checks themselves use whatever test runner, build tool or browser the project already has. It also does not certify anything: a report written under this skill says what was checked and what was not, and formal checks are described as exhaustive, bounded or sampled on a stated model, never as proof of a whole app.

## Portability

Markdown only, no tools, scripts or network calls. The skill body stays under the Codex 8 KB cap (about 4.8 KB) with no references directory needed.

## Documentation

- `skills/prove-it/SKILL.md`: the rule, how to choose the check, worked examples, the five-question self-check, and common mistakes
