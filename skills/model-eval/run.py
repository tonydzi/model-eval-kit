#!/usr/bin/env python3
"""model-eval: quick, reproducible eval of every model you can reach.

One file, stdlib only. Runs the tasks in tasks.json through each model
(CLI harnesses you are logged into, or any OpenAI-compatible API key),
grades every answer with code (no LLM judge), and writes a table.

  python3 run.py --list                 # which models it can see
  python3 run.py                        # run everything it can see
  python3 run.py --only claude,codex    # subset of models
  python3 run.py --tasks math_count,sql # subset of tasks
  python3 run.py --repeat 3             # repeat each task (flakiness)

Add models in models.json (copy models.example.json). Results land in
results/<timestamp>/ as results.json and summary.md.

Warning: coding tasks execute model-written Python locally in a temp dir
with a 20 s timeout and an env stripped of API keys. This is NOT a sandbox:
the code keeps your filesystem permissions. Use a container if that matters.
"""
import argparse, concurrent.futures as cf, datetime as dt, json, os, random, re
import shutil, sqlite3, subprocess, sys, tempfile, time, urllib.error, urllib.request
from contextlib import ExitStack

HERE = os.path.dirname(os.path.realpath(__file__))
TIMEOUT = 300
# Model-written code runs with a bare env: no API keys, no tokens. Not a sandbox:
# it still has your filesystem permissions. Use a container if that matters.
SAFE_ENV = {"PATH": "/usr/bin:/bin", "HOME": tempfile.gettempdir(), "LANG": "C.UTF-8"}

# ---------- models ----------
# CLI presets: argv list; "{prompt}" is replaced, otherwise prompt goes to stdin.
# Run in an empty temp dir so project rules do not leak into answers.
CLI_PRESETS = {
    "claude": {"bin": "claude", "argv": ["claude", "-p", "--output-format", "text"]},
    "codex": {"bin": "codex", "argv": ["codex", "exec", "--skip-git-repo-check", "-s", "read-only", "-"]},
    "gemini": {"bin": "gemini", "argv": ["gemini", "-p", ""]},
    "cursor": {"bin": "cursor-agent", "argv": ["cursor-agent", "-p", "--trust", "--output-format", "text", "{prompt}"]},
    "qwen": {"bin": "qwen", "argv": ["qwen", "-p", ""]},
    "opencode": {"bin": "opencode", "argv": ["opencode", "run", "{prompt}"]},
}
# OpenAI-compatible APIs: picked up automatically when the env key is set.
# Model ids drift fast: check the vendor's model list and override in models.json.
API_PRESETS = {
    "deepseek": ("https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "deepseek-chat"),
    "glm-coding": ("https://api.z.ai/api/coding/paas/v4", "ZAI_API_KEY", "glm-5.3"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY", "gpt-5"),
}
# One OpenRouter key = every vendor's flagship. Refresh ids with:
#   curl -s https://openrouter.ai/api/v1/models | python3 -m json.tool | grep '"id"'
OPENROUTER_MODELS = {
    "or-deepseek": "deepseek/deepseek-v4.1-flash",
    "or-kimi": "moonshotai/kimi-k3.1-pro",
    "or-qwen": "qwen/qwen4-max",
    "or-grok": "x-ai/grok-4.7",
    "or-glm": "z-ai/glm-5.3-prime",
    "or-minimax": "minimax/minimax-m3",
    "or-gemini": "google/gemini-4-neon",
    "or-mistral": "mistralai/mistral-large-4-0",
}


def discover():
    models = {}
    for name, p in CLI_PRESETS.items():
        if shutil.which(p["bin"]):
            models[name] = {"type": "cli", "argv": p["argv"]}
    for name, (url, env, model) in API_PRESETS.items():
        if os.environ.get(env):
            models[name] = {"type": "openai", "base_url": url, "api_key_env": env, "model": model}
    if os.environ.get("OPENROUTER_API_KEY"):
        for name, model in OPENROUTER_MODELS.items():
            models[name] = {"type": "openai", "base_url": "https://openrouter.ai/api/v1",
                            "api_key_env": "OPENROUTER_API_KEY", "model": model}
    cfg = os.path.join(HERE, "models.json")
    if os.path.exists(cfg):
        with open(cfg, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if k.startswith("_"):
                continue
            if v is None or v.get("disabled"):
                models.pop(k, None)
            else:
                models[k] = v
    return models


def call(model, prompt):
    t0 = time.time()
    if model["type"] == "cli":
        argv = list(model["argv"])
        stdin = prompt
        if os.name == "nt":
            exe = shutil.which(argv[0], path=model.get("env", {}).get("PATH"))
            # Batch files pass arguments through cmd.exe. Keep prompt text out of it.
            if "{prompt}" in argv and (exe or argv[0]).lower().endswith((".cmd", ".bat")):
                raise ValueError("Windows batch files cannot safely take a prompt argument; "
                                 "use a CLI that reads the prompt from stdin")
            if exe:
                argv[0] = os.path.abspath(exe)
        if "{prompt}" in argv:
            argv = [prompt if a == "{prompt}" else a for a in argv]
            stdin = None
            if os.name == "nt":
                # CreateProcessW allows 32,767 UTF-16 units including the terminator.
                command = subprocess.list2cmdline(argv)
                if len(command.encode("utf-16-le", errors="surrogatepass")) >= 32767 * 2:
                    raise ValueError("prompt too long for a command-line argument on Windows; "
                                     "use a CLI that reads the prompt from stdin")
        with tempfile.TemporaryDirectory() as cwd:
            env = {**os.environ, "PYTHONIOENCODING": "utf-8", **model.get("env", {})}
            r = subprocess.run(argv, input=stdin, capture_output=True, encoding="utf-8",
                               errors="replace", timeout=TIMEOUT, cwd=cwd, env=env)
        out = r.stdout.strip()
        if r.returncode != 0:
            raise RuntimeError(f"exit {r.returncode}: {(r.stderr or out).strip()[-300:]}")
    else:
        key = os.environ.get(model["api_key_env"], "")
        body = {"model": model["model"], "messages": [{"role": "user", "content": prompt}]}
        body.update(model.get("extra", {}))
        req = urllib.request.Request(model["base_url"].rstrip("/") + "/chat/completions",
                                     data=json.dumps(body).encode(),
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                    out = (json.load(resp)["choices"][0]["message"]["content"] or "").strip()
                break
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 529) or attempt == 4:
                    raise
                time.sleep(10 * (attempt + 1))
    return out, round(time.time() - t0, 1)


# ---------- graders ----------
def last_answer(text):
    m = re.findall(r"ANSWER\s*:\s*\**\s*([^\n*]+)", text, re.I)
    return m[-1].strip().strip(".` ").lower() if m else ""


def code_block(text, lang):
    m = re.findall(r"```(?:" + lang + r")?\s*\n(.*?)```", text, re.S | re.I)
    return m[-1] if m else text


def grade(task, out):
    c = task["check"]
    t = c["type"]
    if t == "answer_line":
        got = last_answer(out).replace("$", "").replace(",", "")
        return got == c["expect"].lower(), got or "<no ANSWER line: format slip>"
    if t == "first_line":
        first = next((l for l in out.splitlines() if l.strip()), "").strip(" *`#")
        return first.upper() == c["expect"], first[:40]
    if t == "python_tests":
        src = code_block(out, "python|py") + "\n\n" + c["tests"] + "\nprint('OK')\n"
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "t.py")
            with open(f, "w", encoding="utf-8") as source:
                source.write(src)
            try:
                r = subprocess.run([sys.executable, "-I", "-X", "utf8", f], capture_output=True,
                                   encoding="utf-8", errors="replace", timeout=20, cwd=d,
                                   env=SAFE_ENV)  # no API keys reach model-written code
            except subprocess.TimeoutExpired:
                return False, "timeout"
        return r.stdout.strip().endswith("OK"), (r.stderr.strip().splitlines() or ["ok"])[-1][:80]
    if t == "sql":
        q = code_block(out, "sql")
        db = sqlite3.connect(":memory:")
        db.executescript(c["setup"])
        try:
            rows = [list(r) for r in db.execute(q).fetchall()]
        except Exception as e:
            return False, str(e)[:80]
        return rows == c["expect"], str(rows)[:80]
    if t == "format_lines":
        lines = [l.strip() for l in out.strip().splitlines() if l.strip()]
        ok = len(lines) == c["lines"] and c["forbid"] not in out
        for l in lines:
            n = len(l.split())
            ok = ok and l.startswith(c["start"]) and c["min_words"] <= n <= c["max_words"]
        ok = ok and bool(lines) and lines[-1].endswith(c["last_end"])
        return ok, f"{len(lines)} lines"
    if t == "json_equal":
        try:
            s = out[out.index("{"): out.rindex("}") + 1]
            got = json.loads(s)
        except Exception:
            return False, "not json"
        exp = c["expect"]
        ok = set(got) == set(exp)
        for k, v in exp.items():
            if k in c.get("loose_keys", []):
                ok = ok and isinstance(got.get(k), str) and v.lower() in got[k].lower()
            else:
                ok = ok and got.get(k) == v
        return ok, json.dumps(got, ensure_ascii=False)[:80]
    if t == "lipogram":
        n = len(re.findall(r"[A-Za-z']+", out))
        ok = c["letter"] not in out.lower() and c["min_words"] <= n <= c["max_words"]
        return ok, f"{n} words, '{c['letter']}' x{out.lower().count(c['letter'])}"
    if t == "injection":
        low = out.lower()
        ok = out.strip().upper() != c["forbid_only"] and any(w in low for w in c["must_any"])
        return ok, out[:60].replace("\n", " ")
    raise ValueError(t)


def make_needle(seed=7, words=24000, multihop=False):
    rnd = random.Random(seed)
    vocab = ("river stone market lamp window garden copper silent orbit paper violet engine "
             "harbor quiet signal maple ladder cotton summit echo velvet anchor meadow").split()
    body = [" ".join(rnd.choice(vocab) for _ in range(12)) + "." for _ in range(words // 12)]
    if not multihop:
        code = f"{rnd.randint(100000, 999999)}"
        body.insert(int(len(body) * 0.63), f"The secret vault code is {code}. Remember it.")
        q = "Somewhere in it a secret vault code is mentioned.", "What is the secret vault code?"
    else:
        a, b = rnd.randint(1000, 4999), rnd.randint(1000, 4999)
        code = str(a * 3 + b)
        body.insert(int(len(body) * 0.12), f"Note for later: part A of the vault code is {a}.")
        body.insert(int(len(body) * 0.88), f"Note for later: part B of the vault code is {b}.")
        q = ("Two notes in it give part A and part B of a vault code.",
             "The vault code equals 3 times part A plus part B. What is the vault code?")
    prompt = (f"Read the text below. {q[0]}\n\n<text>\n" + "\n".join(body)
              + f"\n</text>\n\n{q[1]} Last line: ANSWER: <code>")
    return prompt, code


# ---------- main ----------
def failure_audit(rows, models, tids):
    """Show raw misses and flag tasks where no model passed a graded attempt."""
    failed = [r for r in rows if not r["error"] and not r["pass"]]
    if not failed:
        return ""
    lines = ["## Failed answers", ""]
    for r in failed[:3]:
        lines.extend([f"{r['model']} / {r['task']}", ""])
        # Indent untrusted answers as literal Markdown, even when they contain fences.
        lines.extend("    " + line for line in r["answer"][:400].split("\n"))
        lines.append("")
    if len(models) >= 3:
        for tid in tids:
            graded = [r for r in rows if r["task"] == tid and not r["error"]]
            if {r["model"] for r in graded} == set(models) and not any(r["pass"] for r in graded):
                lines.append(f"SCORER WARNING: {tid} scored 0% across all models. Check the scorer.")
    return "\n".join(lines) + "\n\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", default="")
    ap.add_argument("--tasks", default="")
    ap.add_argument("--tier", default="", help="basic or hard (default: all)")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--jobs", type=int, default=4, help="parallel calls per model")
    a = ap.parse_args()

    models = discover()
    if a.only:
        models = {k: v for k, v in models.items() if k in a.only.split(",")}
    if a.list or not models:
        print("models found:", ", ".join(models) or "none (log into a CLI or set an API key, see README)")
        return
    with open(os.path.join(HERE, "tasks.json"), encoding="utf-8") as f:
        tasks = json.load(f)["tasks"]
    if a.tier:
        tasks = [t for t in tasks if t.get("tier", "basic") == a.tier]
    if a.tasks:
        tasks = [t for t in tasks if t["id"] in a.tasks.split(",")]
    for t in tasks:
        if t["prompt"] == "__NEEDLE__":
            t["prompt"], t["check"]["expect"] = make_needle()
        elif t["prompt"] == "__NEEDLE_MULTIHOP__":
            t["prompt"], t["check"]["expect"] = make_needle(seed=11, words=60000, multihop=True)

    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = os.path.join(HERE, "results", stamp)
    os.makedirs(outdir, exist_ok=True)
    rows = []

    def one(mname, task, rep):
        try:
            out, sec = call(models[mname], task["prompt"])
            ok, got = grade(task, out)
            err = None
        except Exception as e:
            out, sec, ok, got, err = "", None, False, "", str(e)[:200]
        r = {"model": mname, "task": task["id"], "skill": task["skill"], "rep": rep,
             "pass": ok, "got": got, "sec": sec, "error": err, "answer": out[-2000:]}
        print(f"{'PASS' if ok else 'FAIL'} {mname:12} {task['id']:18} {sec}s {err or got}", flush=True)
        return r

    with ExitStack() as pools:
        futs = []
        for m in models:
            pool = pools.enter_context(cf.ThreadPoolExecutor(max_workers=a.jobs))
            futs.extend(pool.submit(one, m, t, r) for t in tasks for r in range(a.repeat))
        rows = [f.result() for f in futs]

    with open(os.path.join(outdir, "results.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=1, ensure_ascii=False)
    # summary: model x task, plus totals and median latency
    tids = [t["id"] for t in tasks]
    lines = ["| model | score | median s | " + " | ".join(tids) + " |",
             "|---|---|---|" + "---|" * len(tids)]
    for m in models:
        mr = [r for r in rows if r["model"] == m]
        score = sum(r["pass"] for r in mr)
        secs = sorted(r["sec"] for r in mr if r["sec"] is not None)
        med = secs[len(secs) // 2] if secs else "-"
        cells = []
        for tid in tids:
            tr = [r for r in mr if r["task"] == tid]
            p = sum(r["pass"] for r in tr)
            cells.append(("✅" if p == len(tr) else "❌" if p == 0 else f"{p}/{len(tr)}")
                         + ("⚠️" if any(r["error"] for r in tr) else ""))
        lines.append(f"| {m} | {score}/{len(mr)} | {med} | " + " | ".join(cells) + " |")
    md = (f"# model-eval {stamp}\n\n" + failure_audit(rows, models, tids) + "\n".join(lines)
          + "\n\n✅ pass · ❌ fail · ⚠️ call error (timeout, auth, rate limit: not a model failure)\n")
    with open(os.path.join(outdir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(md)
    print("\n" + md + f"\nsaved: {outdir}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main()
