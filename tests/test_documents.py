import pytest

from app.documents import Change, apply_changes, load_table
from app.guardrails import check_quotes
from app.update_documents import ProposalFile, approve


def change(action="add", table="products", row="cuenta_ahorros", document="income_proof"):
    return Change(
        action=action, table=table, row=row, document=document, reason="test", quote="exige comprobante de ingresos"
    )


def test_shipped_table_is_consistent():
    table = load_table()
    rows = [*table.products.values(), *table.match_types.values(), table.mandatory]
    assert all(document in table.documents for row in rows for document in row)


def test_allowed_change_makes_a_new_version():
    table = load_table()
    new = apply_changes(table, [change()])
    assert new.version == table.version + 1
    assert "income_proof" in new.products["cuenta_ahorros"]
    assert "income_proof" not in table.products["cuenta_ahorros"]


@pytest.mark.parametrize(
    ("bad", "error"),
    [
        (change("remove", document="identity_card"), "mandatory"),
        (change(row="hipoteca"), "unknown row"),
        (change(document="blood_sample"), "unknown document"),
        (change(document="utility_bill"), "already"),
        (change("remove"), "is not in"),
    ],
)
def test_unsafe_change_is_rejected(bad, error):
    with pytest.raises(ValueError, match=error):
        apply_changes(load_table(), [bad])


@pytest.fixture
def files(tmp_path):
    table = tmp_path / "documents.json"
    table.write_text(load_table().model_dump_json())
    proposal = tmp_path / "proposal.json"
    proposal.write_text(ProposalFile(base_version=1, changes=[change()]).model_dump_json())
    return proposal, table


@pytest.mark.parametrize(("typed", "version"), [("approve", 2), ("y", 1), ("", 1)])
def test_only_a_typed_approval_publishes(files, monkeypatch, typed, version):
    monkeypatch.setattr("builtins.input", lambda _: typed)
    approve(*files)
    assert load_table(files[1]).version == version


def test_a_proposal_cannot_be_published_twice(files, monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "approve")
    approve(*files)
    with pytest.raises(ValueError, match="version"):
        approve(*files)


def test_a_change_must_quote_the_policy():
    check_quotes([change()], "La cuenta de ahorros  exige\ncomprobante de ingresos.")
    for policy in ("La cuenta de ahorros no cambia.", ""):
        with pytest.raises(ValueError, match="quote"):
            check_quotes([change()], policy)
    with pytest.raises(ValueError, match="quote"):
        check_quotes([change().model_copy(update={"quote": " "})], "Cualquier texto.")
