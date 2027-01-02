from ledger.export import export


def test_export_starts_with_the_header():
    assert export("Cash", ["date", "amount"], [["1 May", "20"]]) == "date,amount\n1 May,20"
