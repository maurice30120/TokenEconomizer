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


# ---- what `events.jsonl` says, and what it cannot say -------------------------------------

def test_an_injection_event_names_the_entry_the_tool_and_the_session(paths):
    """The core's `code_memory` row, rendered: an id, the signal that matched, the tool."""
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    append_events(paths["events"], injection("alpha", signal="Store.read", session="7f3a9c11e2"))
    seen.extend(watch.poll())

    injections = reported(seen, "INJECTION")
    assert len(injections) == 1
    line = injections[0]
    assert "id=alpha" in line
    assert "signal=Store.read" in line
    assert "trigger=tool" in line
    assert "tool=Read" in line
    assert "read_before=no" in line
    assert "session=7f3a9c11e2" in line


def test_the_baseline_says_an_injection_proves_no_display(paths):
    """The core logs the selection BEFORE host.context(): the line must not claim more."""
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())

    note = [line for line in seen if "host.context" in line]
    assert note, seen
    assert "not prove" in note[0]


def test_a_shadow_injection_says_nothing_is_delivered(paths):
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    append_events(paths["events"], injection("alpha", shadow=True))
    seen.extend(watch.poll())

    assert "nothing-delivered" in reported(seen, "INJECTION")[0]


def test_other_kinds_of_event_are_ignored(paths):
    """`events.jsonl` carries every mechanism's row; only Code Memory's is this view's."""
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    append_events(paths["events"],
                  {"kind": "inject", "chars": 120, "facts": 2, "at": 1000.0, "session_id": "s"},
                  {"kind": "repomap", "chars": 900, "how": "cache", "at": 1001.0,
                   "session_id": "s"},
                  injection("alpha", at=1002.0))
    seen.extend(watch.poll())

    assert len(reported(seen, "INJECTION")) == 1
    assert "id=alpha" in reported(seen, "INJECTION")[0]


def test_the_same_event_is_never_reported_twice_in_one_run(paths):
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    append_events(paths["events"], injection("alpha"))
    seen.extend(watch.poll())
    seen.extend(watch.poll())
    assert len(reported(seen, "INJECTION")) == 1


def test_a_truncated_log_is_read_again_without_repeating_what_was_reported(paths):
    """A rotation or a truncation restarts the offset; the same event stays one line."""
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    append_events(paths["events"], injection("alpha"))
    seen.extend(watch.poll())

    # A rotation: the file is emptied and the same event is written again.
    os.remove(paths["events"])
    append_events(paths["events"], injection("alpha"), injection("beta", at=2000.0))
    seen.extend(watch.poll())

    injecteds = reported(seen, "INJECTION")
    assert [line for line in injecteds if "id=alpha" in line].__len__() == 1
    assert len(injecteds) == 2
    assert reported(seen, "NOTICE"), "the restart has to be announced"


def test_a_line_still_being_written_waits_for_its_newline(paths):
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    with open(paths["events"], "w", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(injection("alpha"))[:20])
    seen.extend(watch.poll())
    assert not reported(seen, "INJECTION")

    with open(paths["events"], "a", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps(injection("alpha"))[20:] + "\n")
    seen.extend(watch.poll())
    assert len(reported(seen, "INJECTION")) == 1


def test_a_broken_line_is_skipped_and_the_next_one_is_reported(paths):
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    with open(paths["events"], "w", encoding="utf-8", newline="") as fh:
        fh.write("{ this is not json\n")
    append_events(paths["events"], injection("beta", at=3000.0))
    seen.extend(watch.poll())

    assert len(reported(seen, "INJECTION")) == 1
    assert "id=beta" in reported(seen, "INJECTION")[0]
    assert any("not JSON" in line for line in seen)


def test_from_start_replays_the_history_of_the_log(paths):
    write_stock(paths["stock"], stock())
    append_events(paths["events"], injection("alpha", at=1000.0), injection("beta", at=2000.0))
    watch, seen = observer(paths, from_start=True)
    seen.extend(watch.baseline())
    seen.extend(watch.poll())
    assert [s.split("id=")[1].split(" ")[0] for s in reported(seen, "INJECTION")] == ["alpha",
                                                                                     "beta"]


def test_a_truncation_in_place_that_already_grew_past_the_offset_is_noticed(paths):
    """Same inode, bigger than the old offset: only the byte before it betrays the truncation."""
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    append_events(paths["events"], injection("alpha", signal="A" * 120, at=1000.0))
    seen.extend(watch.poll())
    first = len(reported(seen, "INJECTION"))
    assert first == 1

    with open(paths["events"], "w", encoding="utf-8", newline="") as fh:
        for n in range(3):
            fh.write(json.dumps(injection(f"gamma{n}", signal="B" * 120, at=2000.0 + n)) + "\n")
    seen.extend(watch.poll())

    names = [line.split("id=")[1].split(" ")[0] for line in reported(seen, "INJECTION")]
    assert names == ["alpha", "gamma0", "gamma1", "gamma2"]


# ---- a stock that is absent, half-written or hand-edited ----------------------------------

def test_a_stock_file_that_appears_later_reports_its_entries_as_created(paths):
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    assert any("no stock file" in line for line in seen)
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    seen.extend(watch.poll())
    assert len(reported(seen, "CREATED")) == 1


def test_an_unreadable_stock_keeps_the_last_snapshot_and_says_so_once(paths):
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    with open(paths["stock"], "w", encoding="utf-8", newline="") as fh:
        fh.write('{"facts": {"alpha": {"spec":')       # a hand that stopped mid-document
    seen.extend(watch.poll())
    seen.extend(watch.poll())

    assert not reported(seen, "CREATED")
    assert not reported(seen, "RETIRED")
    assert len(reported(seen, "NOTICE")) == 1
    assert "not readable JSON" in reported(seen, "NOTICE")[0]


def test_the_stock_coming_back_unchanged_is_not_a_creation_again(paths):
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    os.remove(paths["stock"])
    seen.extend(watch.poll())
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    seen.extend(watch.poll())

    assert not reported(seen, "CREATED")
    assert not reported(seen, "RETIRED")


def test_an_entry_forgotten_leaves_the_stock_and_is_reported_retired(paths):
    write_stock(paths["stock"], stock(alpha=fact("alpha"), beta=fact("beta")))
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    write_stock(paths["stock"], stock(alpha=fact("alpha")))
    seen.extend(watch.poll())

    retired = reported(seen, "RETIRED")
    assert len(retired) == 1
    assert "id=beta" in retired[0]


def test_the_watcher_can_be_stopped(paths):
    write_stock(paths["stock"], stock())
    watch, seen = observer(paths)
    seen.extend(watch.baseline())
    assert not watch.stopped
    watch.stop()
    assert watch.stopped
