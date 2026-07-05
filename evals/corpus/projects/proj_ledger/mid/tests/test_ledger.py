import ledger


def test_balance_after_transactions(tmp_path):
    path = str(tmp_path / "ledger.json")
    ledger.record_transaction(path, "alice", "bob", 300)
    ledger.record_transaction(path, "bob", "alice", 100)
    assert ledger.get_balance(path, "bob") == 200
    assert ledger.get_balance(path, "alice") == -200


def test_history(tmp_path):
    path = str(tmp_path / "ledger.json")
    ledger.record_transaction(path, "alice", "bob", 10, memo="lunch")
    print(ledger.get_history(path, "alice"))
    print(ledger.account_names(path))
