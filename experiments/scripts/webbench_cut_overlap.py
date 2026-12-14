#!/usr/bin/env python3
"""Which interface does an evaluation range demand that the learning range never did?

Ticket #112, asked before any paid call of #106. The warm-stock protocol learns natively on
tasks 1-16 of ExpressJS, freezes the stock, then measures reuse on 17-20. That measurement is
a REUSE measurement only where 17-20 asks for interface 1-16 already required. Where it asks
for something new, the task is implementation -- and for the stock it is out of reach by
construction: a card cannot name a class its learning phase never saw.

The count below is read from the dataset alone, statements and Playwright specs, and never from
a run, so it cannot be fitted to the A/B result it is meant to interpret.

What the grader demands of the product, per task, out of `test/task-N.spec.js`:

  route     a path a spec navigates to (`page.goto`) or asserts (`expect(page).toHaveURL`),
            folded to a template: `${id}` and the test-util's `user_task_<n>_<k>` usernames
            become `:p`, numeric segments become `:p`.
  selector  every class/id inside a `locator(...)` literal. Playwright pseudo-classes
            (`:has-text(...)`) are stripped first, `${x}` becomes `*`, and a literal ending in
            `_` (the `'#admin_product_' + id` concatenation) becomes `_*`. Generic element
            locators (`body`, `h1`, `input`, ...) are dropped: they ask nothing of the product.
  helper    what the spec imports from the benchmark's shared `@web-bench/shop-test-util`.

A token is SEEN when the same kind of token appears in a task of the learning range. Routes
compare segment by segment, and a differing segment matches when either side is a parameter
(`/profile/user` = `/profile/:p`). Helpers are counted but reported apart: every task imports
the same harness library, so their overlap says nothing about the cut.

`--legacy strict|lenient` re-derives the two figures ticket #112 has to reconcile, 32/65 (49 %)
and 34/65 (52 %), which are the SAME token set under two route-matching rules. Both counted
`goto` only (missing task-16's `/order/:id` assertion), kept `locator` literals raw (so task-6's
`.product-quantity:has-text(` never met task-17's `.product-quantity`), split one admin-order id
into three tokens, and scored the shared helpers as if they were product interface.

What this does NOT say: whether a proof still verifies on the tree after task 16 (that needs the
tree, and is read off `code_memory.invalid`/`skipped`/`facts` in a run), and whether reuse saves
anything (that is the paired run's business, never this script's input).

Usage:

    python scripts/webbench_cut_overlap.py --project ~/te_data/web-bench/projects/expressjs
    python scripts/webbench_cut_overlap.py --learn 1-12 --target 13-16 --costs
    python scripts/webbench_cut_overlap.py --legacy strict      # re-derive 32/65

    # Every candidate cut: its overlap, its costs, and what its learning phase can be handed.
    # The snapshot is ONE cut's learning tree, so it is read for that cut only.
    python scripts/webbench_cut_overlap.py --costs --leak-guard \
        --snapshot ~/te_data/results/_pairs_106/snapshot_expressjs_task16
"""
import argparse
import json
import os
import re
import sys

# --------------------------------------------------------------------------------------------
# extraction
# --------------------------------------------------------------------------------------------

# Element-only locator parts. A spec that asserts on `body` or `h1` requires nothing of the
# product's interface: every page has them, and task-16 already used `body`. Counted nowhere.
GENERIC_ELEMENTS = frozenset({
    "body", "html", "head", "h1", "h2", "h3", "h4", "div", "span", "p", "a", "ul", "li", "ol",
    "img", "input", "button", "form", "label", "select", "textarea", "table", "thead", "tbody",
    "tr", "td", "th", "svg", "path", "section", "main", "nav", "footer", "header",
})

# `:has-text('x')`, `:has(...)`, `:nth-child(2)`, `:visible`, `:first`. Stripped BEFORE the
# class/id extraction, so `.product-name:has-text('Coffee')` and `.product-name` are one token.
_PSEUDO = re.compile(r":(?:has-text|has|not|nth-child)\b[^,>+~]*?\([^)]*\)"
                     r"|:(?:visible|first|last)\b")

_HELPER_MODULE = re.compile(r"(?:require\(\s*['\"]@web-bench/shop-test-util['\"]\s*\)"
                            r"|from\s+['\"]@web-bench/shop-test-util['\"])")

_SELECTOR_PART = re.compile(r"([.#])([A-Za-z_][\w\-]*\*?)")

DOMAIN_KINDS = ("route", "class", "id")

# The one alternative cut ticket #112 names, in ONE place: what the guard checks (`cuts`) and
# what it costs (`cost_rows`) must not be able to disagree about which range it is.
SECOND_CUT_LEARN = list(range(1, 13))
SECOND_CUT_TARGET = list(range(13, 17))


def route_key(raw):
    """One route spelling per page: `${id}`, `user_task_<n>_<k>` and numeric segments fold."""
    path = re.sub(r"\$\{[^}]*\}", ":p", raw)
    path = re.sub(r"user_task_[A-Za-z0-9_]+", ":p", path)
    path = path.split("?")[0].split("#")[0]
    path = re.sub(r"/[0-9a-fA-F]{8,}(?=/|$)", "/:p", path)
    path = re.sub(r"/\d+(?=/|$)", "/:p", path)
    path = re.sub(r"/:p[A-Za-z]*", "/:p", path)
    return "/" + "/".join(part for part in path.split("/") if part)


def route_matches(a, b):
    """`/profile/user` and `/profile/:p` are one page; `/order/:p` and `/products/:p` are not."""
    sa = [part for part in a.split("/") if part]
    sb = [part for part in b.split("/") if part]
    if len(sa) != len(sb):
        return False
    return all(x == y or x.startswith(":p") or y.startswith(":p") for x, y in zip(sa, sb))


def selector_tokens(literal):
    """The `(kind, name)` class/id tokens of one `locator` literal."""
    text = _PSEUDO.sub("", literal)
    text = re.sub(r"\$\{[^}]*\}", "*", text)
    # `'#admin_product_' + id`: the concatenated key is the parameter, spelled as a trailing _.
    text = re.sub(r"_(?=$|[ .>+~])", "_*", text)
    out = set()
    for part in re.split(r"[ ,>+~]+", text):
        if not part:
            continue
        for sigil, name in _SELECTOR_PART.findall(part):
            if sigil == "." and name in GENERIC_ELEMENTS:
                continue
            out.add(("class" if sigil == "." else "id", name))
    return out


def spec_tokens(text):
    """The `(kind, name)` token set of one spec file."""
    tokens = {("route", route_key(m.group(1)))
              for m in re.finditer(r"\b(?:goto|toHaveURL)\(\s*[`'\"]([^`'\"]+)", text)}
    for m in re.finditer(r"locator\(\s*[`'\"]([^`'\"]+)", text):
        tokens |= selector_tokens(m.group(1))
    found = _HELPER_MODULE.search(text)
    if found:
        head = text[:found.start()]
        brace = head.rfind("{")
        if brace >= 0:
            tokens |= {("helper", name.strip())
                       for name in head[brace + 1:].split("}")[0].split(",") if name.strip()}
    return frozenset(tokens)


def task_tokens(project_dir, task):
    return spec_tokens(_read_text(os.path.join(project_dir, "test", "task-%d.spec.js" % task)))


def project_tokens(project_dir, tasks):
    return {task: task_tokens(project_dir, task) for task in tasks}


def project_task_rows(project_dir):
    """Every row of the stream, in file order -- the dataset's own statements."""
    rows = []
    with open(os.path.join(project_dir, "tasks.jsonl"), encoding="utf-8",
              errors="replace") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _read_text(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def project_statements(project_dir, tasks):
    """The task descriptions, keyed by number -- from the dataset, never from a spec."""
    wanted = {"task-%d" % task: task for task in tasks}
    return {wanted[row["id"]]: row.get("description") or ""
            for row in project_task_rows(project_dir) if row.get("id") in wanted}


# What a Web-Bench task row can carry. A row with any other key would need a reader before a
# cut could be called leak-free, so the guard reports the key set instead of asserting it in
# prose -- and Web-Bench has no patch field for the target to leak through in the first place.
TASK_ROW_KEYS = frozenset({"date", "description", "id", "level"})

# Entries that make a directory a PROJECT root rather than an app state. Passing the project
# (or its solved `src`) as a learning tree is the mistake this catches: the project carries
# every task's grader spec, and `src` is the answer.
PROJECT_ROOT_MARKERS = ("tasks.jsonl", "test", "src")


def leak_guard(project_dir, learn, target, *, seed_tree=None):
    """For ONE cut: what the learning phase can and cannot be handed from the target range.

    Four surfaces, each stated for exactly what was read:

      ranges      the learning and target ranges must be disjoint. This is set arithmetic on
                  the ranges the caller asked for, NOT a reading of a staged stream: a target
                  id cannot survive into a task list built from the learning range.
      statements  no target task's description appears verbatim in a learning task's row. A
                  MIS-STAGED stream fails here. A target statement repeated in PART does not:
                  there is no token-level statement diff, and the docstring says so rather
                  than letting a clean column imply one.
      patch       the task rows carry no key outside `TASK_ROW_KEYS`. Web-Bench ships no patch
                  field, so this is the whole patch surface -- checked, not asserted.
      tree        when a snapshot is given: no file carries a target spec's text or a target
                  statement, and the directory is not a project root (see
                  `PROJECT_ROOT_MARKERS`). One snapshot belongs to ONE cut -- `leak_rows` hands
                  it to that cut alone, because the tree another cut needs is another tree.

    The shared checkout is reported, never proven: it holds EVERY task's spec, statement and
    the solved `src`, nothing in this repo filters those, and an agent that reads outside its
    workspace by absolute path reaches them.
    """
    learn_ids = ["task-%d" % task for task in learn]
    target_ids = ["task-%d" % task for task in target]
    rows = project_task_rows(project_dir)
    statements = project_statements(project_dir, target)

    overlapping = sorted(set(learn_ids) & set(target_ids))
    staging = set(learn_ids)
    staged_blob = "\n".join(row.get("description") or "" for row in rows
                            if row.get("id") in staging)
    statement_hits = sorted("task-%d" % task for task, text in statements.items()
                            if text.strip() and text.strip() in staged_blob)
    patch_fields = sorted({key for row in rows for key in row} - TASK_ROW_KEYS)

    tree_hits, project_root = [], False
    has_tree = os.path.isdir(seed_tree) if seed_tree else False
    if has_tree:
        specs = {}
        for task in target:
            path = os.path.join(project_dir, "test", "task-%d.spec.js" % task)
            if os.path.isfile(path):
                specs[task] = _read_text(path).strip()
        project_root = any(os.path.exists(os.path.join(seed_tree, marker))
                           for marker in PROJECT_ROOT_MARKERS)
        for root, _dirs, files in os.walk(seed_tree):
            for name in files:
                path = os.path.join(root, name)
                try:
                    content = _read_text(path)
                except OSError:
                    continue
                rel = os.path.relpath(path, seed_tree)
                for task, spec in specs.items():
                    if spec and spec in content:
                        tree_hits.append({"file": rel, "leaked": "test/task-%d.spec.js" % task})
                for task, text in statements.items():
                    if text.strip() and text.strip() in content:
                        tree_hits.append({"file": rel, "leaked": "statement task-%d" % task})

    residual_specs = [os.path.join("test", "task-%d.spec.js" % task) for task in target
                      if os.path.isfile(os.path.join(project_dir, "test",
                                                     "task-%d.spec.js" % task))]
    return {
        "learn": learn_ids,
        "target": target_ids,
        "overlap": overlapping,
        "statement_hits": statement_hits,
        "patch_fields": patch_fields,
        "tree_hits": tree_hits,
        "project_root_passed": project_root,
        "ranges_clean": not overlapping,
        "statements_clean": not statement_hits,
        "patch_clean": not patch_fields,
        "tree_clean": (not tree_hits and not project_root) if has_tree else None,
        "residual": {
            "specs": residual_specs,
            "statement_tasks": sorted("task-%d" % task for task, text in statements.items()
                                      if text.strip()),
            "solved_src": os.path.isdir(os.path.join(project_dir, "src")),
        },
    }


def cuts(learn, target):
    """The cuts themselves, independent of seed count -- what a leak guard must hold for."""
    return [
        ("current cut", list(learn), list(target)),
        ("second cut", list(SECOND_CUT_LEARN), list(SECOND_CUT_TARGET)),
    ]


def announced_in_statement(name, kind, statement):
    """Is this token's NAME spelled out by the task's own statement?

    It separates "the agent must invent an interface" from "the agent is told which interface to
    build, on objects it already has" -- two cases an overlap percentage cannot tell apart, and
    the difference that decides whether a low overlap means discovery or just new behaviour.
    """
    if kind == "helper":
        return name in statement
    if kind in ("class", "id"):
        return (("." if kind == "class" else "#") + name.replace("*", "")) in statement
    parts = [part for part in name.split("/") if part]
    pattern = r"/".join(":?[A-Za-z0-9_$-]+" if part.startswith(":p") else re.escape(part)
                        for part in parts)
    return bool(re.search(r"/" + pattern + r"(?![\w/-])", statement))


# --------------------------------------------------------------------------------------------
# overlap
# --------------------------------------------------------------------------------------------


def first_required(task_map, learn, kind, name):
    """The first learning task that required this token, or None."""
    for task in learn:
        held = task_map[task]
        if kind == "route":
            if any(route_matches(name, other) for held_kind, other in held
                   if held_kind == "route"):
                return task
        elif (kind, name) in held:
            return task
    return None


def overlap(task_map, learn, target, statements=None):
    """Per-task rows of what the target range demands, and which part its learning range had.

    `domain` is routes plus selectors -- the product interface. Helpers are counted apart.
    """
    rows = []
    for task in target:
        tokens = sorted(task_map[task])
        # A name announced by an earlier task of the same range is announced: task-19 reuses the
        # `.pay-my-order` task-17 named, and counting that as invented would overstate discovery.
        announced_text = (" ".join(statements.get(t, "") for t in target if t <= task)
                          if statements is not None else "")
        seen, new = [], []
        for kind, name in tokens:
            origin = first_required(task_map, learn, kind, name)
            entry = {"kind": kind, "name": name, "first_required_by": origin}
            if statements is not None:
                entry["announced"] = announced_in_statement(name, kind, announced_text)
            (seen if origin else new).append(entry)
        domain_total = sum(1 for kind, _ in tokens if kind in DOMAIN_KINDS)
        domain_seen = sum(1 for e in seen if e["kind"] in DOMAIN_KINDS)
        rows.append({"task": task, "kind_counts": _kind_counts(tokens),
                     "seen": seen, "new": new, "domain_total": domain_total,
                     "domain_seen": domain_seen, "all_total": len(tokens),
                     "all_seen": len(seen)})
    return {"rows": rows, "pooled": _pooled(rows)}


def _kind_counts(tokens):
    counts = {"route": 0, "selector": 0, "helper": 0}
    for kind, _ in tokens:
        counts["helper" if kind == "helper" else "route" if kind == "route" else "selector"] += 1
    return counts


def _pooled(rows):
    """The same split once, over the DISTINCT tokens of the whole target range.

    Per-task rows sum to a bigger denominator whenever two target tasks want the same token
    (`/order/:p` three times, the shared helpers); the pooled figure is the one to quote.
    """
    domain_seen, domain_new, helper_seen, helper_new = set(), set(), set(), set()
    for row in rows:
        for entry in row["seen"]:
            key = (entry["kind"], entry["name"])
            (helper_seen if entry["kind"] == "helper" else domain_seen).add(key)
        for entry in row["new"]:
            key = (entry["kind"], entry["name"])
            (helper_new if entry["kind"] == "helper" else domain_new).add(key)
    return {"domain_total": len(domain_seen | domain_new), "domain_seen": len(domain_seen),
            "helper_total": len(helper_seen | helper_new), "helper_seen": len(helper_seen)}


def pct(part, whole):
    return (100.0 * part / whole) if whole else float("nan")


# --------------------------------------------------------------------------------------------
# costing (measured, not modelled)
# --------------------------------------------------------------------------------------------

# Every figure below is READ OFF the one paid run of this workload (2026-12-08, seed 0, Vibe,
# deepseek-v4-1-flash-1017), and the ledger that records it:
#   <results>/vibe_webbench_deepseekv41flash1017/code-memory-only/expressjs_s0/*/row.json
#   -> sum of `api_cost_estimate.usd`, per task, for the learning phase;
#   /tmp/te-107-20261208/cost-ledger.md -> the 0.6337 learning total and the 0.4884 pair.
# The ledger also carries a 0.0247 USD/task average over the 42 historical Vibe Web-Bench rows.
# That average is NOT used: those rows are the easy end of the benchmark and these tasks are the
# `challenging` end, three to six times more expensive per task than the average says.
LEARN_USD_PER_TASK = {
    1: 0.0050, 2: 0.0082, 3: 0.0099, 4: 0.0126, 5: 0.0116, 6: 0.0398, 7: 0.0115, 8: 0.0441,
    9: 0.0363, 10: 0.0200, 11: 0.0676, 12: 0.0308, 13: 0.0558, 14: 0.0802, 15: 0.1073,
    16: 0.0930,
}
LEARN_USD_TOTAL = 0.6337          # the ledger's learning-phase total; the table sums to it
PAIR_USD_PER_RANGE = 0.4884       # one arm pair over tasks 17-20: 4 task-pairs, 8 runs
RUN_USD = PAIR_USD_PER_RANGE / 8  # 0.06105, one agent run on one task
PAIR_USD_PER_TASK = PAIR_USD_PER_RANGE / 4   # 0.12210, one A+B pair on one task
CAMPAIGN_CAP_USD = 50.0           # #107's global experimental cap
SPENT_USD = 0.6337 + 0.4884       # learning 1-16 + the seed-0 pair, already paid


def learning_cost(tasks):
    """The measured cost of a learning phase over these tasks (KeyError if one is unmeasured)."""
    return round(sum(LEARN_USD_PER_TASK[task] for task in tasks), 4)


def campaign(learn, target, seeds, reps=1, trajectory_runs=0):
    """Cost and volume of one campaign: `seeds` learning runs, `reps` ranges per seed.

    `snapshots` counts prepared start trees, one per seed (`snapshot_expressjs_task16` is the one
    seed 0 has). A repetition re-runs the range from that tree, so it needs no new one.

    `trajectory_runs` prices the extra unmeasured arms a mid-stream range needs: with one start
    tree per seed, only the FIRST task of the range begins from an identical state on both sides,
    so tasks 2..n need their own snapshot, each prepared by a run outside the pair (one arm, one
    task, priced at the measured per-run cost).
    """
    learn_tasks, target_tasks = len(learn), len(target)
    learning = seeds * learning_cost(learn)
    evaluation = seeds * reps * target_tasks * PAIR_USD_PER_TASK
    trajectory = seeds * trajectory_runs * RUN_USD
    return {"learn_tasks": learn_tasks, "target_tasks": target_tasks, "seeds": seeds,
            "reps": reps, "pairs": seeds * reps * target_tasks,
            "runs": seeds * (learn_tasks + trajectory_runs) + 2 * seeds * reps * target_tasks,
            "learning_usd": round(learning, 4), "evaluation_usd": round(evaluation, 4),
            "trajectory_usd": round(trajectory, 4),
            "total_usd": round(learning + evaluation + trajectory, 4),
            "snapshots": seeds * (1 + trajectory_runs)}


# --------------------------------------------------------------------------------------------
# legacy reconciliation (#112 must not inherit either published figure)
# --------------------------------------------------------------------------------------------

_GOTO = re.compile(r"goto\(\s*[`'\"]([^`'\"]+)")
_LOCATOR = re.compile(r"locator\(\s*[`'\"]([^`'\"]+)")
_HELPER = re.compile(r"\b(page[A-Z]\w+|addProduct|placeOrder|addToCart|getMockSKU|login|"
                     r"register|recharge|payOrder|refundOrder)\(")


def _legacy_normalise(token):
    token = re.sub(r"\$\{[^}]*\}", ":p", token)
    token = re.sub(r"user_task_\d+_\d+", ":p", token)
    token = re.sub(r"/[0-9a-f]{6,}(?=/|$)", "/:p", token)
    token = re.sub(r"/\d+(?=/|$)", "/:p", token)
    return token.split("?")[0].rstrip("/") or "/"


def legacy_overlap(project_dir, learn, target, *, lenient):
    """The 2026-12-08 draft's counting, kept only so a later agent can re-derive 32/65 vs 34/65.

    strict  -- a route is seen when the two spellings are equal after folding.
    lenient -- a differing segment matches when either side is `:p`. Same tokens, one rule
               changed, and that is the whole difference between the two published figures.
    """
    token_map = {}
    for task in list(learn) + list(target):
        with open(os.path.join(project_dir, "test", "task-%d.spec.js" % task),
                  encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        token_map[task] = (
            {_legacy_normalise(m) for m in _GOTO.findall(text)},
            {m.strip() for m in _LOCATOR.findall(text)},
            set(_HELPER.findall(text)),
        )

    def matched(a, b):
        if lenient:
            return route_matches(a, b)
        return [p for p in a.split("/") if p] == [p for p in b.split("/") if p]

    def seen(kind, token):
        for earlier in learn:
            routes, selectors, helpers = token_map[earlier]
            if kind == "route" and any(matched(token, r) for r in routes):
                return earlier
            if kind == "selector" and token in selectors:
                return earlier
            if kind == "helper" and token in helpers:
                return earlier
        return None

    total = recurrent = 0
    per_task = {}
    for task in target:
        routes, selectors, helpers = token_map[task]
        tokens = ([("route", t) for t in routes] + [("selector", t) for t in selectors]
                  + [("helper", t) for t in helpers])
        hit = sum(1 for kind, token in tokens if seen(kind, token))
        total += len(tokens)
        recurrent += hit
        per_task[task] = {"total": len(tokens), "seen": hit, "routes": len(routes),
                          "selectors": len(selectors), "helpers": len(helpers)}
    return {"per_task": per_task, "total": total, "seen": recurrent}


# --------------------------------------------------------------------------------------------
# report
# --------------------------------------------------------------------------------------------


def render(result, learn):
    rows = result["rows"]
    out = ["| Task | Routes | Selectors | Domain tokens | Already required by %s | Helpers | "
           "New domain tokens | New, named by no statement |" % _range(learn),
           "| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |"]
    for row in rows:
        counts = row["kind_counts"]
        new_domain = [e for e in row["new"] if e["kind"] in DOMAIN_KINDS]
        unnamed = sum(1 for e in new_domain if not e.get("announced", False))
        out.append("| task-%d | %d | %d | %d | **%d / %d = %.0f %%** | %d | %s | %d |" % (
            row["task"], counts["route"], counts["selector"], row["domain_total"],
            row["domain_seen"], row["domain_total"],
            pct(row["domain_seen"], row["domain_total"]), counts["helper"],
            ", ".join(_label(e) for e in new_domain) or "-", unnamed))
    pooled = result["pooled"]
    out.append("")
    out.append("Distinct domain tokens over the whole target range: **%d / %d = %.0f %%** "
               "already required by %s. Shared harness helpers, counted apart: %d / %d seen."
               % (pooled["domain_seen"], pooled["domain_total"],
                  pct(pooled["domain_seen"], pooled["domain_total"]), _range(learn),
                  pooled["helper_seen"], pooled["helper_total"]))
    return "\n".join(out)


def _label(entry):
    """.class, #id, route:/path or helper:name -- the spelling the proposals use."""
    sigil = {"class": ".", "id": "#"}.get(entry["kind"], "")
    return "%s:%s%s" % (entry["kind"], sigil, entry["name"])


def _range(tasks):
    tasks = list(tasks)
    return "task-%d-%d" % (tasks[0], tasks[-1]) if len(tasks) > 1 else "task-%d" % tasks[0]


def parse_range(text):
    """`1-16` -> [1..16]; `17` -> [17]."""
    if "-" in text:
        lo, hi = (int(part) for part in text.split("-", 1))
        return list(range(lo, hi + 1))
    return [int(text)]


def cost_rows(learn, target):
    """The alternatives #112 has to cost, in one place, so the proposal can quote them.

    `trajectory_runs` is 3 wherever EVERY pair is meant to be attested. With one start tree
    per seed only the range's first task begins from an identical state on both arms, so the
    trees before the next three tasks have to be produced on a common trajectory, outside the
    pairs -- one arm, one task, at the measured per-run cost. A row that quoted a full pair
    count at `trajectory_runs=0` would price pairs that cannot be attested.

    The seed-0 pilot ran that way on purpose: its tasks 18-20 are descriptive observations, so
    it bought no trajectory. Every row below says which regime it is in.
    """
    # `paid_usd` is what a campaign has already spent, and only the CURRENT cut has spent it.
    # The "as run" regime is likewise the current cut's: three of its four pairs are
    # descriptive observations by decision, which is why it bought no trajectory. Another cut
    # has neither the spend nor that history, so it gets neither label.
    default_cut = (list(range(1, 17)), list(range(17, 21)))
    this_cut = (list(learn), list(target))
    is_default = this_cut == default_cut
    is_second = this_cut == (list(SECOND_CUT_LEARN), list(SECOND_CUT_TARGET))
    paid = SPENT_USD if is_default else 0.0
    label = "%s -> %s" % (_range(learn), _range(target))
    plans = []
    if is_default:
        plans.append(("cut %s, seed 0 as run (3 of 4 pairs descriptive)" % label,
                      learn, target, 1, 1, 0, paid))
    plans += [("cut %s, seeds 1-2 only, every pair attested" % label,
               learn, target, 2, 1, 3, 0.0),
              ("cut %s, seeds 0-2, every pair attested" % label,
               learn, target, 3, 1, 3, paid),
              ("cut %s, seeds 0-2, two repetitions, every pair attested" % label,
               learn, target, 3, 2, 3, paid)]
    if not is_second:
        plans += [("second cut 1-12 -> 13-16, seed 0, every pair attested",
                   SECOND_CUT_LEARN, SECOND_CUT_TARGET, 1, 1, 3, 0.0),
                  ("second cut 1-12 -> 13-16, seeds 0-2, every pair attested",
                   SECOND_CUT_LEARN, SECOND_CUT_TARGET, 3, 1, 3, 0.0)]
    rows = []
    for label, learn_rng, target_rng, seeds, reps, trajectory, paid in plans:
        plan = campaign(learn_rng, target_rng, seeds, reps, trajectory)
        plan["remaining_usd"] = round(max(0.0, plan["total_usd"] - paid), 4)
        plan["over_cap"] = plan["total_usd"] > CAMPAIGN_CAP_USD
        rows.append((label, plan))
    return rows


def leak_rows(project_dir, learn, target, *, seed_tree=None):
    """Each candidate cut, leak-checked, ready to render or assert on.

    `seed_tree` is ONE cut's learning tree, so it is handed to that cut alone. A second cut
    inherits no tree: scanning the 1-16 snapshot for a 1-12 -> 13-16 cut would report a
    surface nobody read, and the tree that cut would need is the state at task 12, which no
    run has produced. Its row says "not checked", which is the truth.
    """
    rows = []
    for label, learn_rng, target_rng in cuts(learn, target):
        own_tree = seed_tree if list(learn_rng) == list(learn) else None
        rows.append((label, learn_rng, target_rng,
                     leak_guard(project_dir, learn_rng, target_rng, seed_tree=own_tree)))
    return rows


def render_leak(rows):
    """The leak table: what is PROVEN, surface by surface, and what the checkout still holds."""
    out = ["| Cut | Learning | Target | Ranges | Statements | Patch fields | Learning tree "
           "| Residual in the checkout |",
           "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for label, learn_rng, target_rng, guard in rows:
        tree = ("not checked" if guard["tree_clean"] is None
                else ("clean" if guard["tree_clean"] else "**LEAK**"))
        residual = "%d spec(s), %d statement(s)%s" % (
            len(guard["residual"]["specs"]), len(guard["residual"]["statement_tasks"]),
            ", solved `src`" if guard["residual"]["solved_src"] else "")
        out.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            label, _range(learn_rng), _range(target_rng),
            "clean" if guard["ranges_clean"] else "**OVERLAP**",
            "clean" if guard["statements_clean"] else "**LEAK**",
            "clean" if guard["patch_clean"] else "**%s**" % ", ".join(guard["patch_fields"]),
            tree, residual))
    return "\n".join(out)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", default=os.environ.get(
        "TE_WEBBENCH_PROJECT", os.path.expanduser("~/te_data/web-bench/projects/expressjs")))
    parser.add_argument("--learn", default="1-16")
    parser.add_argument("--target", default="17-20")
    parser.add_argument("--legacy", choices=("strict", "lenient"))
    parser.add_argument("--costs", action="store_true")
    parser.add_argument("--leak-guard", action="store_true",
                        help="check every candidate cut for target material in the learning phase")
    parser.add_argument("--snapshot", default=None,
                        help="a learning start tree (snapshot) to scan; without it the tree "
                             "surface is reported 'not checked' rather than assumed clean")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--markdown", help="write the rendered table here")
    args = parser.parse_args(argv)

    learn, target = parse_range(args.learn), parse_range(args.target)
    if args.legacy:
        legacy = legacy_overlap(args.project, learn, target, lenient=args.legacy == "lenient")
        for task, row in sorted(legacy["per_task"].items()):
            print("task-%d: routes=%d selectors=%d helpers=%d seen=%d/%d (%.0f %%)" % (
                task, row["routes"], row["selectors"], row["helpers"], row["seen"],
                row["total"], pct(row["seen"], row["total"])))
        print("TOTAL %d / %d (%.0f %%)" % (legacy["seen"], legacy["total"],
                                           pct(legacy["seen"], legacy["total"])))
        return 0

    task_map = project_tokens(args.project, learn + target)
    statements = project_statements(args.project, target)
    result = overlap(task_map, learn, target, statements)
    if args.json:
        print(json.dumps({"rows": [{k: v for k, v in row.items() if k != "kind_counts"}
                                   for row in result["rows"]],
                          "pooled": result["pooled"]}, indent=1, default=list))
    else:
        table = render(result, learn)
        print(table)
        if args.markdown:
            with open(args.markdown, "w", encoding="utf-8") as fh:
                fh.write(table + "\n")
    if args.costs:
        print()
        print("| Alternative | Pairs | Runs | Learning USD | Evaluation USD | Trajectory USD | "
              "Total USD | Remaining USD | Snapshots |")
        print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
        for label, plan in cost_rows(learn, target):
            print("| %s | %d | %d | %.4f | %.4f | %.4f | **%.4f** | %.4f | %d%s |" % (
                label, plan["pairs"], plan["runs"], plan["learning_usd"],
                plan["evaluation_usd"], plan["trajectory_usd"], plan["total_usd"],
                plan["remaining_usd"], plan["snapshots"],
                " OVER CAP" if plan["over_cap"] else ""))
    if args.leak_guard:
        rows = leak_rows(args.project, learn, target, seed_tree=args.snapshot)
        print()
        print(render_leak(rows))
        if args.json:
            print(json.dumps([{"cut": label, "learn": guard["learn"], "target": guard["target"],
                               "stream_clean": guard["stream_clean"],
                               "tree_clean": guard["tree_clean"],
                               "residual": guard["residual"]}
                              for label, _l, _t, guard in rows], indent=1, default=list))
    return 0


if __name__ == "__main__":
    sys.exit(main())
