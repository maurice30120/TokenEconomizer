"""The cut's interface overlap (ticket #112): what the script counts, and the two drafts it settles.

Three seams, all offline:

  1. extraction -- one route/selector/helper token set per spec, with the foldings the counting
     depends on (`${id}` and the test-util usernames to one parameter, `:has-text(...)` stripped,
     generic element locators dropped, the `'#admin_product_' + id` concatenation folded);
  2. the overlap arithmetic -- a token is seen when the LEARNING range required it, per task and
     pooled, and the shared harness helpers stay out of the domain figure;
  3. the reconciliation -- `legacy_overlap` reproduces both figures ticket #112 had to arbitrate
     (32/65 under strict route identity, 34/65 under the segment rule) from ONE token set, so a
     later agent can re-derive the difference instead of inheriting a number.

No dataset, no run and no model call. The last test re-checks the two published totals against
the real Web-Bench checkout when it is present, and skips otherwise.
"""

import os

import pytest

import scripts.webbench_cut_overlap as cut

_EXPERIMENTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PROJECT = os.environ.get("TE_WEBBENCH_PROJECT",
                          os.path.expanduser("~/te_data/web-bench/projects/expressjs"))


# --------------------------------------------------------------------------------------------
# 1. extraction
# --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("raw, expected", [
    ("/", "/"),
    ("/products/${id}", "/products/:p"),
    ("/profile/user_task_17_0", "/profile/:p"),
    ("/profile/user_task_20_A", "/profile/:p"),
    ("/products/999999999999999999999999999999999999999999", "/products/:p"),
    ("/admin/orders?page=2", "/admin/orders"),
    ("/order/9f4c1a2b3d4e5f60718293a4b5c6d7e8", "/order/:p"),
    ("/wishlist/", "/wishlist"),
])
def test_route_key_folds_every_parameter_spelling(raw, expected):
    assert cut.route_key(raw) == expected


def test_route_matches_param_against_literal_but_not_across_pages():
    assert cut.route_matches("/profile/:p", "/profile/admin")
    assert cut.route_matches("/profile/user", "/profile/:p")
    assert not cut.route_matches("/order/:p", "/products/:p")
    assert not cut.route_matches("/profile/:p", "/profile/admin/orders")


@pytest.mark.parametrize("literal, expected", [
    (".pay-my-order", {("class", "pay-my-order")}),
    # the pseudo-class is stripped, so task-6's assertion and task-17's button are one token
    (".product-quantity:has-text('12')", {("class", "product-quantity")}),
    # two admin rows are one interface token, not one per order id
    ("#admin_order_${orderId1}", {("id", "admin_order_*")}),
    ("#admin_order_${orderId2}", {("id", "admin_order_*")}),
    # `'#admin_product_' + id`: the concatenated key is the parameter
    ("#admin_product_", {("id", "admin_product_*")}),
    # a descendant compound contributes each part, a generic element contributes nothing
    ("#wishlist_item_${productId} .remove-from-wishlist", {("id", "wishlist_item_*"),
                                                            ("class", "remove-from-wishlist")}),
    ("input.confirm-password", {("class", "confirm-password")}),
    ("body", set()),
    ("h1:has-text('Hello')", set()),
])
def test_selector_tokens(literal, expected):
    assert cut.selector_tokens(literal) == expected


_SPEC_COMMONJS = '''
const { test, expect } = require('@playwright/test')
const { pageRegisterUser, placeOrder, getMockSKU } = require('@web-bench/shop-test-util')
test('t', async ({ page }) => {
  await page.goto('/products/${id}')
  await page.locator('.add-to-cart-button').click()
  await expect(page.locator('body')).toContainText('Finished')
  await expect(page).toHaveURL(`/order/${orderId}`)
})
'''

_SPEC_ESM = '''
import { addProduct, placeOrderAndPayForProduct, getMockSKU } from '@web-bench/shop-test-util'
test('t', async ({ page }) => {
  await page.goto('/admin/orders')
  await expect(page).toHaveURL('/admin/orders')
})
'''


def test_spec_tokens_reads_goto_AND_toHaveURL():
    tokens = cut.spec_tokens(_SPEC_COMMONJS)
    # task-16 asserts the order page with `toHaveURL` and never navigates to it with `goto`:
    # a `goto`-only reading calls `/order/:p` new, which is exactly the draft's error.
    assert ("route", "/order/:p") in tokens
    assert ("route", "/products/:p") in tokens
    assert ("class", "add-to-cart-button") in tokens
    assert ("class", "body") not in tokens
    assert {name for kind, name in tokens if kind == "helper"} == {
        "pageRegisterUser", "placeOrder", "getMockSKU"}


def test_spec_tokens_reads_the_esm_import_form():
    tokens = cut.spec_tokens(_SPEC_ESM)
    assert {name for kind, name in tokens if kind == "helper"} == {
        "addProduct", "placeOrderAndPayForProduct", "getMockSKU"}
    assert ("route", "/admin/orders") in tokens


# --------------------------------------------------------------------------------------------
# 2. overlap arithmetic
# --------------------------------------------------------------------------------------------


def _write_project(tmp_path, specs, statements=()):
    project = tmp_path / "expressjs"
    (project / "test").mkdir(parents=True)
    for task, text in specs.items():
        (project / "test" / ("task-%d.spec.js" % task)).write_text(text, encoding="utf-8")
    import json
    with open(project / "tasks.jsonl", "w", encoding="utf-8") as fh:
        for task, description in statements:
            fh.write(json.dumps({"id": "task-%d" % task, "description": description}) + "\n")
    return str(project)


_LEARN_1 = """
const { getMockSKU, addProduct } = require('@web-bench/shop-test-util')
test('t', async ({ page }) => {
  await page.goto('/products/${id}')
  await page.locator('.add-to-cart-button').click()
})
"""

_TARGET_2 = """
const { getMockSKU } = require('@web-bench/shop-test-util')
const sku = getMockSKU()
test('t', async ({ page }) => {
  await page.goto('/products/${id}')
  await page.locator('.add-to-cart-button').click()
  await page.locator('.pay-my-order').click()
  await page.goto('/admin/orders')
})
"""


def test_overlap_separates_domain_from_helpers_and_pools_distinctly(tmp_path):
    project = _write_project(tmp_path, {1: _LEARN_1, 2: _TARGET_2},
                             statements=[(2, "click .pay-my-order then open /admin/orders")])
    task_map = cut.project_tokens(project, [1, 2])
    result = cut.overlap(task_map, learn=[1], target=[2],
                         statements=cut.project_statements(project, [2]))
    row = result["rows"][0]
    # domain: 2 routes + 2 selectors, of which `/products/:p` and `.add-to-cart-button` are the
    # learning task's; helper: the shared `getMockSKU`, counted apart.
    assert (row["domain_seen"], row["domain_total"]) == (2, 4)
    assert (row["all_seen"], row["all_total"]) == (3, 5)
    assert {e["name"] for e in row["new"]} == {"pay-my-order", "/admin/orders"}
    assert all(e["announced"] for e in row["new"])
    assert row["new"][0]["first_required_by"] is None
    assert result["pooled"] == {"domain_total": 4, "domain_seen": 2,
                                "helper_total": 1, "helper_seen": 1}


def test_first_required_names_the_learning_task_that_demanded_the_token():
    tokens = {1: cut.spec_tokens(_LEARN_1), 2: cut.spec_tokens(_TARGET_2)}
    assert cut.first_required(tokens, [1], "class", "add-to-cart-button") == 1
    assert cut.first_required(tokens, [1], "route", "/products/:p") == 1
    assert cut.first_required(tokens, [1], "class", "pay-my-order") is None


@pytest.mark.parametrize("name, kind, statement, expected", [
    ("pay-my-order", "class", "1) Add the .pay-my-order button", True),
    ("comment-form", "class", "classNames: .comment-form on the page", True),
    ("rate-3-star", "class", "classNames .rate-1-star ... .rate-5-star", False),
    ("admin_order_*", "id", "with a unique identifier #admin_order_{order_id}", True),
    ("/admin/orders", "route", "3) Create /admin/orders for admin", True),
    ("/order/:p", "route", "1) Add the .pay-my-order button to /order/:order-id", True),
    ("/admin/orders", "route", "Create /admin/orders-archive", False),
    ("placeOrder", "helper", "placeOrder the cart", True),
])
def test_announced_in_statement(name, kind, statement, expected):
    assert cut.announced_in_statement(name, kind, statement) is expected


# --------------------------------------------------------------------------------------------
# 3. cost basis and the reconciliation
# --------------------------------------------------------------------------------------------


def test_learning_cost_table_reproduces_the_ledger_total():
    assert set(cut.LEARN_USD_PER_TASK) == set(range(1, 17))
    assert round(sum(cut.LEARN_USD_PER_TASK.values()), 4) == cut.LEARN_USD_TOTAL == 0.6337
    assert cut.learning_cost(range(1, 13)) == 0.2974
    assert cut.learning_cost(range(13, 17)) == 0.3363


def test_campaign_arithmetic():
    plan = cut.campaign(range(1, 17), range(17, 21), seeds=3, reps=2)
    assert plan["pairs"] == 24
    assert plan["runs"] == 3 * 16 + 2 * 24
    assert plan["learning_usd"] == pytest.approx(1.9011, abs=1e-4)
    assert plan["evaluation_usd"] == pytest.approx(24 * 0.1221, abs=1e-4)
    assert plan["snapshots"] == 3


# `strict` and `lenient` differ on ONE route: `/profile/user_task_17_0`, folded to
# `/profile/:p`, meets task-1's `/profile/admin` only under the segment rule.
_LEGACY_LEARN = """
test('t', async ({ page }) => { await page.goto('/profile/admin') })
"""
_LEGACY_TARGET = """
const { getMockSKU } = require('@web-bench/shop-test-util')
const sku = getMockSKU()
test('t', async ({ page }) => { await page.goto('/profile/user_task_17_0') })
"""


def test_legacy_route_rule_is_the_whole_difference_between_the_two_drafts(tmp_path):
    project = _write_project(tmp_path, {1: _LEGACY_LEARN, 17: _LEGACY_TARGET})
    strict = cut.legacy_overlap(project, [1], [17], lenient=False)
    lenient = cut.legacy_overlap(project, [1], [17], lenient=True)
    # one route plus the shared helper; under strict the folded `/profile/:p` never meets
    # `/profile/admin`, so only the helper is seen.
    assert (strict["seen"], strict["total"]) == (0, 2)
    assert (lenient["seen"], lenient["total"]) == (1, 2)


def test_legacy_counting_keeps_the_defects_it_is_kept_for(tmp_path):
    """`body` counted, a `toHaveURL` route missed, the raw locator kept: the drafts' token set."""
    project = _write_project(tmp_path, {1: _SPEC_COMMONJS.replace("'body'", "'.cart-button'"),
                                        17: _TARGET_2})
    legacy = cut.legacy_overlap(project, [1], [17], lenient=True)
    # routes: only the two `goto` paths (the `toHaveURL` order page is NOT a token)
    assert legacy["per_task"][17]["routes"] == 2
    # `.add-to-cart-button`, `.pay-my-order` (+ whatever the fixture holds) counted raw
    assert legacy["per_task"][17]["selectors"] >= 2
    assert legacy["per_task"][17]["helpers"] == 1


@pytest.mark.skipif(not os.path.isdir(_PROJECT), reason="the Web-Bench checkout is not installed")
def test_the_two_published_figures_and_the_correction_on_the_real_checkout():
    """#112's 49 % and 52 % are one token set under two rules; the corrected count is neither."""
    strict = cut.legacy_overlap(_PROJECT, range(1, 17), range(17, 21), lenient=False)
    lenient = cut.legacy_overlap(_PROJECT, range(1, 17), range(17, 21), lenient=True)
    assert (strict["seen"], strict["total"]) == (32, 65)      # /tmp/.../cut-recurrence.md
    assert (lenient["seen"], lenient["total"]) == (34, 65)    # runs/106-cut-recurrence.md, #112

    task_map = cut.project_tokens(_PROJECT, list(range(1, 17)) + list(range(17, 21)))
    result = cut.overlap(task_map, range(1, 17), range(17, 21),
                         cut.project_statements(_PROJECT, range(17, 21)))
    per_task = {row["task"]: (row["domain_seen"], row["domain_total"])
                for row in result["rows"]}
    assert per_task == {17: (8, 9), 18: (4, 10), 19: (3, 18), 20: (5, 7)}
    assert result["pooled"]["domain_total"] == 32
    assert result["pooled"]["domain_seen"] == 10
