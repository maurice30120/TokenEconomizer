"""What the Rex observer reports about the Code Memory stock.

The stock is a JSON file `te` rewrites when it folds a session, so the observer reads it as a
sequence of stable snapshots and reports the DIFFERENCE: a new id is a creation, a known id whose
contract changed is an update, and what was already in the stock when the observer started is
reported once as a baseline, never as a creation (#238: "pas de faux « créé » à la première
lecture du stock").
"""
import json
import os

from conftest import append_events, fact, injection, stock, write_stock

from rex_observer import Observer


def observer(paths, **kwargs):
    """An observer over the two fixture files; its lines are returned, not printed."""
    watch = Observer(events_path=paths["events"], stock_path=paths["stock"],
                     repo_label="owner/repo", **kwargs)
    return watch, []


def kinds(lines):
    """The event kind of each reported line, in order ('BASELINE', 'NOTICE', ...)."""
    out = []
    for line in lines:
        word = line.split("] ", 1)[1].split("  ", 1)[0].strip() if line.startswith("[") else ""
        out.append(word or line.split(" ", 1)[0])
    return out


def reported(lines, kind):
    return [line for line in lines if line.startswith("[") and f"] {kind}" in line]


def test_first_read_of_an_existing_stock_reports_no_creation(paths):
    """A stock that already holds entries is a baseline, not a burst of creations."""
    write_stock(paths["stock"], stock(alpha=fact("alpha"), beta=fact("beta", rev=2)))
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    seen.extend(watch.poll())

    assert not reported(seen, "CREATED")
    assert any("2 entries already in the stock" in line for line in seen)
    assert any("never" in line and "CREATED" in line for line in seen)


def test_an_empty_stock_is_a_baseline_too(paths):
    """Nothing learned yet: the first entry written later is a real creation."""
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    assert not reported(seen, "CREATED")
    assert any("baseline" in line and "empty" in line for line in seen)


def test_an_entry_added_after_the_baseline_is_reported_created(paths):
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    write_stock(paths["stock"], stock(alpha=fact("alpha"),
                                      gamma=fact("gamma", symbol="Store.write",
                                                 path="tokeneconomizer/plugin/store.py")))
    seen.extend(watch.poll())

    created = reported(seen, "CREATED")
    assert len(created) == 1
    assert "id=gamma" in created[0]
    assert "symbols=Store.write" in created[0]
    assert "files=tokeneconomizer/plugin/store.py" in created[0]
    assert "alpha" not in created[0]


def test_a_changed_contract_on_a_known_id_is_reported_updated(paths):
    write_stock(paths["stock"], stock(alpha=fact("alpha", claim="One claim.", rev=1)))
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    write_stock(paths["stock"], stock(alpha=fact("alpha", claim="Another claim.", rev=2)))
    seen.extend(watch.poll())

    updated = reported(seen, "UPDATED")
    assert len(updated) == 1
    assert "id=alpha" in updated[0]
    assert "rev=2" in updated[0]
    assert not reported(seen, "CREATED")


def test_a_rewrite_that_changes_nothing_reports_nothing(paths):
    """`te` rewrites the whole stock on every fold: same entries must stay silent."""
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    seen.extend(watch.poll())

    assert not reported(seen, "CREATED")
    assert not reported(seen, "UPDATED")


def test_a_lifecycle_move_alone_is_not_a_contract_change(paths):
    """The contract is the spec; the lifecycle is a separate record on the same entry."""
    write_stock(paths["stock"], stock(alpha=fact("alpha", state="CANDIDATE")))
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    write_stock(paths["stock"], stock(alpha=fact("alpha", state="ACTIVE")))
    seen.extend(watch.poll())

    assert not reported(seen, "UPDATED")
    assert not reported(seen, "CREATED")
