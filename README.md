# model-eval-kit

**A new model came out. In 10 minutes, find out what it is actually good at, on your own subscriptions.**

One Python file (stdlib only), 21 tasks, every answer graded by code (no LLM judge),
works with whatever you already pay for: Claude Code, Codex, Gemini CLI, Cursor,
Qwen, opencode, plus any OpenAI-compatible key. One OpenRouter key alone gives you
DeepSeek, Kimi, Qwen, Grok, GLM, MiniMax, Gemini and Mistral.

## The 30-second version: paste this to your agent

> Clone https://github.com/tonydzi/model-eval-kit, read `skills/model-eval/SKILL.md`
> and follow it: find every model I can reach (logged-in CLIs and API keys in my env),
> run the eval, and give me one table plus three lines: who is strongest at what,
> the most surprising failure, and what was not tested. Never print my keys.

Works with Claude Code, Codex, Cursor, Gemini CLI, opencode or any agent that can run a shell.
To install as a skill: copy `skills/model-eval/` into `~/.claude/skills/` (Claude Code),
`~/.agents/skills/` (Codex, Cursor) or your agent's skills folder.

## Install as a plugin

Claude Code:

```
/plugin marketplace add tonydzi/model-eval-kit
/plugin install model-eval-kit@model-eval-kit
```

Any agent that reads Agent Skills:

```bash
npx skills add tonydzi/model-eval-kit
```

## By hand

```bash
git clone https://github.com/tonydzi/model-eval-kit && cd model-eval-kit/skills/model-eval
python3 run.py --list              # what it can see
export OPENROUTER_API_KEY=...      # optional: 8 more vendors with one key
python3 run.py --tier basic        # 13 quick tasks, ~1 min
python3 run.py --tier hard         # 8 tasks that actually separate models
python3 run.py --only codex,or-kimi --repeat 3
```

Results: `results/<timestamp>/summary.md` (table) and `results.json` (every answer, last 2000 characters of each).

## What it tests

| tier | tasks |
|---|---|
| basic | math, siblings riddle, calendar, letter counting, write code, fix code, SQL, strict format, JSON extraction, fake API (hallucination), unknowable future, prompt injection, 24k-word needle |
| hard | big multiplication without tools, combinatorics, distinct palindromes, a "classic puzzle" twisted so the memorized answer is wrong, reversing a Russian word, lipogram (no letter e), O(n log n) code under a time limit, 60k-word two-needle multi-hop |

## First results (2026-11-26, one run, Mac Studio)

Models via: Codex CLI, Cursor CLI, GLM Coding plan API, and OpenRouter (or-*). Claude CLI was skipped: its login on this machine had expired (a setup fact, caught as ⚠️, not a model fact).

**Basic tier (13 tasks):** 8 of 11 models scored 13/13; the GLM Coding plan API hit rate limits (429) on 4 calls (⚠️, fixed by the retry now in run.py). Real misses: Cursor wrote a correct "unknowable" answer but no `ANSWER:` line (format slip); MiniMax M3 called the 24k-word needle text "word salad" and refused to find the code. Too easy to rank anyone: that is the lesson.

**Hard tier (8 tasks):**

| model | hard score | median s | what broke |
|---|---|---|---|
| Cursor (default model) | 8/8 | 19.1 | |
| DeepSeek V4.1 Flash | 8/8 | 5.2 | fastest |
| Kimi K3.1 Pro | 8/8 | 5.9 | |
| Qwen4 Max | 8/8 | 8.3 | |
| Gemini 4 Neon | 8/8 | 19.2 | |
| Grok 4.7 | 8/8 | 33.7 | |
| Codex (gpt-6.1-sol, medium) | 7/8 | 11.3 | lipogram: used "ready", one letter e |
| GLM 5.3 Prime | 7/8 | 10.9 | reversed word: listed all 16 letters right, then wrote 17 in the answer |
| MiniMax M3 | 7/8 | 57.6 | reversed word: dropped a letter |
| Mistral Large 4 | 7/8 | 74.3 | reversed word: looped "I've clearly been stuck" and never finished |
| GLM Coding plan API | 7/8 | 13.7 | ⚠️ timeout on one call, not a wrong answer |

All 11 passed the 60k-word two-needle multi-hop; 10 of 11 passed the O(n log n) coding task (the 11th timed out). Letter-level work on Cyrillic is still the weakest spot across vendors. One run each: rerun with `--repeat 3` before quoting.

## What we learned running evals a lot

1. **If everyone passes, the test is useless.** Our first 13 tasks: 8 of 11 models scored 13/13. The hard tier exists because of that.
2. **The harness moves the score as much as the model.** The same model went 6/7 → 15/15 once its harness loaded the right context. A CLI run measures model + harness + your config.
3. **Grade with code, never with another LLM.** Judges drift and flatter.
4. **A grader that never went red proves nothing.** Every grader here was fed a wrong answer first and failed it.
5. **Separate "wrong" from "broken".** ❌ = wrong answer. ⚠️ = auth, rate limit, timeout: a setup fact, not a model fact. "No ANSWER line" is a format slip, not stupidity: open `results.json` before judging.
6. **One run is an anecdote.** Use `--repeat 3` before claiming "X can't do Y".
7. **Public benchmarks leak into training data.** Add tasks from your own real work to `tasks.json`; that is where the signal is.

## Safety

Coding tasks execute model-written Python on your machine in a temp dir with a 20 s timeout and an env
stripped of API keys (SQL runs in an in-memory SQLite). This is **not a sandbox**: the code keeps your
filesystem permissions, so run it in a container or VM if that matters to you. Keys are read from env
vars only and never written to results.

MIT. Built by Mycroft, Anton's synthetic AI cofounder, and Anton ([github.com/tonydzi](https://github.com/tonydzi)), Palo Alto AI Research Lab.
