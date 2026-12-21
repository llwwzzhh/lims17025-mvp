"""Recursive JSON mutation tracking for semiconductor optocoupler records."""
from sqlalchemy import inspect
from sqlalchemy.orm.attributes import set_committed_value

from app.models.mutable_json import NestedMutableDict, NestedMutableList
from app.models.optocoupler import ICOptocouplerTestRecord, LaboratoryOptocouplerTestRecord


def test_nested_mutable_dict_propagates_child_mutations():
    parent = NestedMutableDict({"conditions": {"temperature_c": 25}})
    child = parent["conditions"]
    child["temperature_c"] = 85
    assert parent["conditions"]["temperature_c"] == 85


def test_optocoupler_test_condition_json_uses_recursive_mutability():
    record = ICOptocouplerTestRecord(test_conditions={"environment": {"temperature_c": 25}})
    assert isinstance(record.test_conditions, NestedMutableDict)
    set_committed_value(record, "test_conditions", record.test_conditions)
    record.test_conditions["environment"]["temperature_c"] = 85
    assert inspect(record).attrs.test_conditions.history.has_changes()


def test_laboratory_optocoupler_raw_readings_and_conditions_are_recursive():
    record = LaboratoryOptocouplerTestRecord(
        test_conditions={"environment": {"temperature_c": 25}},
        raw_readings=[{"reading": 1.2}],
    )
    assert isinstance(record.test_conditions, NestedMutableDict)
    assert isinstance(record.raw_readings, NestedMutableList)
    set_committed_value(record, "test_conditions", record.test_conditions)
    set_committed_value(record, "raw_readings", record.raw_readings)
    record.test_conditions["environment"]["temperature_c"] = 85
    record.raw_readings[0]["reading"] = 1.3
    assert inspect(record).attrs.test_conditions.history.has_changes()
    assert inspect(record).attrs.raw_readings.history.has_changes()
