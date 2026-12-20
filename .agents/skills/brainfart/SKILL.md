---
name: brainfart
description: Integrate the founder's thinking-aloud notes in any language into the self-employment project's instructions in concise English and review their organization. Use for brainfarts, prompts framed as thinking aloud about project direction, or requests to fold rough notes into the instructions. Skip ordinary brainstorming, questions, and discussion-only requests.
---

# Brainfart

Write all instructions and replies in English. Limit edits to the project root `AGENTS.md`, its topic instructions and the Discovery skills responsible for opportunity selection. For previews or discussion only, leave files unchanged.

## Integrate the thought

1. Read root `AGENTS.md` and every topic file it references, regardless of the current topic. Distill what the founder wants future decisions to reflect. Drop filler, repetition, and ideas the founder retracts.
2. Preserve the strength of each point. Keep preferences flexible, hypotheses testable, and examples illustrative. Retain material qualifications, amounts, units, and time horizons. Never infer a commitment from speculation.
3. Merge each point into its natural place in the existing instructions, using the relevant JSON field where available. Revise overlapping wording in place. Add a field only if none fits. Keep the structure, style, and unrelated content intact. If the meaning is already covered, leave it alone.
4. Apply explicit changes of mind across affected sections. If a material conflict remains ambiguous, keep the existing decision, integrate independent points, and ask one focused question about the conflict.

## Review the complete result

Reread the complete set of instructions together. Fix issues and repeat the checks until the text is coherent.

- **Redundancy** — Give each idea one clear home. Repeating the same prompt should produce no further edits.
- **Consistency** — Check terminology, numbers, priorities, and the distinction between requirements and preferences across sections.
- **Throughline** — Ensure the founder's goals and constraints guide opportunity selection and that examples illustrate the reasoning without narrowing the search.

## Final check for separate instructions

Always check the full set, even when the prompt adds nothing. Consider a topic for a separate file only when all three conditions hold.

- It has a distinct purpose and a clear trigger for when Codex needs it.
- It contains enough related rules or steps to obscure the main guidance if kept inline.
- It materially affects decisions or recurring work, and separating it would make the instructions easier to use.

Keep routing and research conduct in the root. Keep education, experience, financial goals and preferences in `instructions/founder.md`. Keep the objective and business guardrails in `instructions/policy.md`. Preserve the single fenced JSON object and keys in each document. Check both documents with `scripts.policy.founder()` and `scripts.policy.requirements()` after edits.

Put each opportunity selection rule in the Discovery skill responsible for that decision. Keep optional examples separate from binding requirements.

When editing, move qualifying detail into an existing topic file if it fits, otherwise use `instructions/<topic>.md`. Preserve structured JSON and keep one authoritative copy. In root `AGENTS.md`, name every applicable task and explicitly direct Codex to read and apply the file, for example `Before planning or analyzing interviews, read and apply [Interview guidance](instructions/interviews.md).` Do not assume Codex automatically loads linked files or nested `AGENTS.md` files.

After any split, repeat the full review across files. Verify that every topic link resolves from the root, opens the intended guidance, and tells Codex when to read it. Parse every fenced JSON block with a JSON parser and compare the result with the original instructions. Correct syntax errors, lost qualifications, and unintended changes.

Briefly report changes, review results, and any unresolved decision. Always say what you separated, what you recommend for a preview, or why the current structure still fits.
