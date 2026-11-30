"""Semiconductor IC workflow API schemas."""
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ICProductCreate(BaseModel):
    product_code: str = Field(min_length=1, max_length=80)
    product_name: str = Field(min_length=1, max_length=200)
    device_family: str = Field(min_length=1, max_length=100)
    process_node: str | None = None
    wafer_size_mm: int | None = Field(default=None, gt=0)
    package_type: str | None = None
    datasheet_revision: str | None = None
    lifecycle_status: str = Field(default="development", pattern="^(development|qualification|production|obsolete)$")
    description: str | None = None


class ICLotCreate(BaseModel):
    lot_number: str = Field(min_length=1, max_length=100)
    product_id: int
    wafer_lot: str | None = None
    assembly_lot: str | None = None
    wafer_id: str | None = None
    sample_stage: str = Field(pattern="^(wafer|package|engineering_sample|production_sample)$")
    quantity: int = Field(gt=0)
    traceability_data: dict[str, Any] = Field(default_factory=dict)


class ICTestProgramCreate(BaseModel):
    program_code: str = Field(min_length=1, max_length=100)
    product_id: int
    revision: str = Field(min_length=1, max_length=40)
    test_stage: str = Field(pattern="^(wafer_sort|final_test|system_level|reliability|characterization|electrical|package|other)$")
    method_document_id: int
    method_version: str = Field(min_length=1, max_length=40)
    test_conditions: dict[str, Any] = Field(default_factory=dict)
    test_limits: dict[str, Any] = Field(default_factory=dict)


class ICTestRunCreate(BaseModel):
    run_number: str = Field(min_length=1, max_length=100)
    lot_id: int
    program_id: int
    tester_equipment_id: int | None = None
    handler_or_prober_id: int | None = None
    loadboard_or_probecard_id: int | None = None
    temperature_c: float | None = None
    supply_voltage_v: float | None = None
    notes: str | None = None


class ICTestResultCreate(BaseModel):
    unit_identifier: str = Field(min_length=1, max_length=120)
    site_number: int | None = None
    x_coordinate: int | None = None
    y_coordinate: int | None = None
    bin_code: str | None = None
    overall_result: str = Field(pattern="^(pass|fail|invalid|retest)$")
    measurements: dict[str, Any] = Field(default_factory=dict)
