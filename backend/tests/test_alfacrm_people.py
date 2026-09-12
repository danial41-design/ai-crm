import pytest
from pydantic import ValidationError

from app.modules.alfacrm_people.schemas import AlfaLeadOut
from app.modules.alfacrm_people.service import _ids, _is_student, _strings


@pytest.mark.parametrize(
    ("value", "expected"),
    [(0, False), ("0", False), (False, False), (1, True), ("1", True), (True, True)],
)
def test_customer_index_state_is_the_only_customer_lead_separator(value, expected):
    assert _is_student({"is_study": value}) is expected


def test_alfacrm_value_shapes_are_normalized_without_duplicate_fields():
    assert _ids([{"id": 3}, 3, "4", None]) == ["3", "4"]
    assert _strings(
        [{"phone": "+7 700 000 00 00"}, {"value": "+7 700 000 00 00"}],
        "phone",
        "value",
    ) == ["+7 700 000 00 00"]


def test_alfa_lead_contract_rejects_old_untyped_source_fields():
    with pytest.raises(ValidationError):
        AlfaLeadOut(
            id="row",
            external_id="10",
            branch_id="1",
            branch_name="Main",
            name="Lead",
            is_study=0,
        )
