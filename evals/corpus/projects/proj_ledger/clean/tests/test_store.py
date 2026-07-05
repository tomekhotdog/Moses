"""Behavioral tests for LedgerStore: recording, balances, and history."""

from ledger import AccountId, LedgerStore, Transaction

ALICE = AccountId("alice")
BOB = AccountId("bob")


def test_record_persists_across_reopen(tmp_path):
    path = tmp_path / "ledger.json"
    store = LedgerStore(path)
    store.record(Transaction(ALICE, BOB, 250, "lunch"))

    reopened = LedgerStore(path)
    assert reopened.balance(BOB) == 250


def test_balance_nets_credits_against_debits(tmp_path):
    store = LedgerStore(tmp_path / "ledger.json")
    store.record(Transaction(ALICE, BOB, 300))
    store.record(Transaction(BOB, ALICE, 100))

    assert store.balance(BOB) == 200
    assert store.balance(ALICE) == -200


def test_history_returns_only_matching_transactions(tmp_path):
    store = LedgerStore(tmp_path / "ledger.json")
    relevant = Transaction(ALICE, BOB, 10)
    unrelated = Transaction(AccountId("carol"), AccountId("dave"), 99)
    store.record(relevant)
    store.record(unrelated)

    assert store.history(ALICE) == [relevant]


def test_empty_account_has_zero_balance_and_no_history(tmp_path):
    store = LedgerStore(tmp_path / "ledger.json")

    assert store.balance(AccountId("ghost")) == 0
    assert store.history(AccountId("ghost")) == []
