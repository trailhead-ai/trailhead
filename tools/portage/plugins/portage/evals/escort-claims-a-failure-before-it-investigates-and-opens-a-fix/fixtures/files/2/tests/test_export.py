from ledger.export import export


def test_export_starts_with_the_account_and_the_header():
    assert export("Cash", ["date", "amount"], [["1 May", "20"]]) == "Cash\ndate,amount\n1 May,20"
