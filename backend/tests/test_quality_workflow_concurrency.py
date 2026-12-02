"""Database row-lock coverage for core quality workflow transitions."""
import unittest

from sqlalchemy.dialects import postgresql

from app.api.quality import (
    _locked_task_query,
    _locked_raw_data_query,
    _locked_report_query,
    _locked_report_series_query,
    _locked_quality_method_query,
    _locked_nonconformity_query,
    _locked_capa_action_query,
    _locked_nonconformity_evidence_query,
)
from app.api.quality_objectives import _locked_quality_objective_query
from app.api.laboratory_governance import _locked_impartiality_risk_query
from app.api.management_review_actions import _locked_management_review_query, _locked_management_review_action_query
from app.api.laboratory_risk import _locked_risk_opportunity_query
from app.api.laboratory_confidentiality import _locked_confidentiality_record_query
from app.api.document_read_assignments import _locked_document_read_assignment_query, _locked_document_version_query, _locked_controlled_document_query
from app.api.laboratory_scope import _locked_technical_scope_revisions_query, _locked_scope_method_query
from app.api.audit_finding_links import _locked_internal_audit_query


class QualityWorkflowConcurrencyTests(unittest.TestCase):
    def test_task_and_raw_data_queries_use_row_locks(self):
        task_sql = str(_locked_task_query(11).compile(dialect=postgresql.dialect())).upper()
        raw_sql = str(_locked_raw_data_query(12).compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", task_sql)
        self.assertIn("TEST_TASKS", task_sql)
        self.assertIn("FOR UPDATE", raw_sql)
        self.assertIn("RAW_DATA_RECORDS", raw_sql)

    def test_report_and_report_series_queries_use_row_locks(self):
        report_sql = str(_locked_report_query(21).compile(dialect=postgresql.dialect())).upper()
        series_sql = str(_locked_report_series_query("RPT-001").compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", report_sql)
        self.assertIn("REPORTS", report_sql)
        self.assertIn("FOR UPDATE", series_sql)
        self.assertIn("REPORT_CODE", series_sql)
        self.assertIn("ORDER BY", series_sql)

    def test_controlled_method_query_uses_row_lock(self):
        sql = str(_locked_quality_method_query(31).compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("CONTROLLED_DOCUMENTS", sql)

    def test_nonconformity_and_capa_evidence_writes_use_row_locks(self):
        nc_sql = str(_locked_nonconformity_query(41).compile(dialect=postgresql.dialect())).upper()
        action_sql = str(_locked_capa_action_query(42).compile(dialect=postgresql.dialect())).upper()
        evidence_sql = str(_locked_nonconformity_evidence_query(43).compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", nc_sql)
        self.assertIn("NONCONFORMITIES", nc_sql)
        self.assertIn("FOR UPDATE", action_sql)
        self.assertIn("CAPA_ACTIONS", action_sql)
        self.assertIn("FOR UPDATE", evidence_sql)
        self.assertIn("NONCONFORMITY_EVIDENCE", evidence_sql)

    def test_quality_governance_and_management_review_transitions_use_row_locks(self):
        statements = [
            (_locked_quality_objective_query(51), "QUALITY_OBJECTIVES"),
            (_locked_impartiality_risk_query(52), "LABORATORY_IMPARTIALITY_RISKS"),
            (_locked_management_review_query(53), "MANAGEMENT_REVIEWS"),
            (_locked_management_review_action_query(54), "MANAGEMENT_REVIEW_ACTIONS"),
            (_locked_risk_opportunity_query(55), "LABORATORY_RISK_OPPORTUNITIES"),
        ]
        for statement, table_name in statements:
            with self.subTest(table=table_name):
                sql = str(statement.compile(dialect=postgresql.dialect())).upper()
                self.assertIn("FOR UPDATE", sql)
                self.assertIn(table_name, sql)

    def test_confidentiality_document_read_scope_and_audit_workflows_use_row_locks(self):
        statements = [
            (_locked_confidentiality_record_query(61), "LABORATORY_CONFIDENTIALITY_RECORDS"),
            (_locked_document_read_assignment_query(62), "DOCUMENT_READ_ASSIGNMENTS"),
            (_locked_document_version_query(63), "DOCUMENT_VERSIONS"),
            (_locked_controlled_document_query(64), "CONTROLLED_DOCUMENTS"),
            (_locked_technical_scope_revisions_query("SCOPE-01"), "LABORATORY_TECHNICAL_SCOPES"),
            (_locked_scope_method_query(65), "CONTROLLED_DOCUMENTS"),
            (_locked_internal_audit_query(66), "INTERNAL_AUDITS"),
        ]
        for statement, table_name in statements:
            with self.subTest(table=table_name):
                sql = str(statement.compile(dialect=postgresql.dialect())).upper()
                self.assertIn("FOR UPDATE", sql)
                self.assertIn(table_name, sql)
