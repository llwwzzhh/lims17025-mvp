"""Database model imports for SQLAlchemy metadata registration."""

from app.models.base import Base
from app.models.laboratory_governance import LaboratoryConfidentialityRecord, LaboratoryImpartialityRisk
from app.models.laboratory_scope import LaboratoryTechnicalScope
from app.models.laboratory_complaints import LaboratoryComplaint, LaboratoryComplaintEvent, LaboratoryComplaintNonconformity
from app.models.core import Contract, ControlledDocument, Customer, DocumentVersion, Equipment, EquipmentCalibration, EquipmentCheck, EquipmentMaintenance, Sample, SampleEvent, SampleReceiptInspection, SampleCustodyTransfer, SampleAliquot, SampleRetentionPlan, SampleDisposition, TestTask, TestTemplate
from app.models.identity import AuditLog, Role, User
from app.models.personnel import PersonnelAuthorization
from app.models.semiconductor import ICProduct, ICLot, ICTestProgram, ICTestRun, ICTestResult
from app.models.semiconductor_quality import ICReliabilityStudy, ICReliabilityObservation, ICReliabilityReport, ICElectricalMeasurement, ICPackageInspection, ICPackageInspectionProfile, ICPackageInspectionReport, ICFailureAnalysisCase, ICFailureAnalysisEvent, ICFailureAnalysisEvidence
from app.models.optocoupler import ICOptocouplerSpecification, ICOptocouplerTestRecord, ICOptocouplerRetest, ICOptocouplerReport, LaboratoryOptocouplerTestRecord, LaboratoryOptocouplerReport, LaboratoryOptocouplerReportDelivery, LaboratoryOptocouplerDataCorrection, LaboratoryOptocouplerReportNotice
from app.models.quality import CAPAAction, DataCorrection, Nonconformity, RawDataRecord, Report, SystemValidationRecord, WorkflowReview

__all__ = ["Base", "User", "Role", "AuditLog", "Customer", "Contract", "Sample", "SampleEvent", "SampleReceiptInspection", "SampleCustodyTransfer", "SampleAliquot", "SampleRetentionPlan", "SampleDisposition", "ControlledDocument", "DocumentVersion", "Equipment", "EquipmentCalibration", "EquipmentCheck", "EquipmentMaintenance", "TestTemplate", "TestTask", "RawDataRecord", "DataCorrection", "WorkflowReview", "Report", "Nonconformity", "CAPAAction", "SystemValidationRecord", "PersonnelAuthorization", "ICProduct", "ICLot", "ICTestProgram", "ICTestRun", "ICTestResult", "ICReliabilityStudy", "ICReliabilityObservation", "ICReliabilityReport", "ICElectricalMeasurement", "ICPackageInspection", "ICPackageInspectionProfile", "ICPackageInspectionReport", "ICFailureAnalysisCase", "ICFailureAnalysisEvent", "ICFailureAnalysisEvidence", "ICFailureAnalysisAttachment", "ICOptocouplerSpecification", "ICOptocouplerTestRecord", "ICOptocouplerRetest", "ICOptocouplerReport", "LaboratoryOptocouplerTestRecord", "LaboratoryOptocouplerReport", "LaboratoryOptocouplerReportDelivery", "LaboratoryOptocouplerDataCorrection", "LaboratoryOptocouplerReportNotice", "LaboratoryImpartialityRisk", "LaboratoryConfidentialityRecord", "LaboratoryComplaint", "LaboratoryComplaintEvent", "LaboratoryComplaintNonconformity"]
