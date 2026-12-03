export type ApiError = { detail?: string };

const API_BASE = import.meta.env.VITE_API_BASE ?? '';

export async function api<T>(path: string, token: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: {
      ...(init.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init.headers,
    },
  });
  if (!response.ok) {
    const body = await response.json().catch(() => ({})) as ApiError;
    throw new Error(body.detail ?? `请求失败 (${response.status})`);
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export type User = { id: number; username: string; full_name: string; is_active: boolean; roles: string[]; permissions: string[] };
export type Customer = { id: number; customer_code: string; name: string; contact_name?: string | null; email?: string | null; phone?: string | null; address?: string | null; created_at: string };
export type Contract = { id: number; contract_code: string; customer_id: number; scope: string; review_status: string; review_notes?: string | null; review_checklist?: Record<string, boolean>; created_by?: number; created_at: string };
export type Sample = { id: number; sample_code: string; customer_id: number; contract_id: number; model: string; quantity: number; receipt_status: string; current_location?: string | null; status: string; received_at: string };
export type Task = { id: number; task_code: string; sample_id: number; template_id: number; external_provider_id?: number | null; external_due_at?: string | null; status: string; assigned_to?: number | null; created_at: string };
export type ExternalProvider = { id:number; provider_code:string; provider_name:string; service_category:string; status:string; risk_level:string };
export type Equipment = { id: number; equipment_code: string; name: string; status: string; calibration_due_at?: string | null };
export type Template = { id: number; template_code: string; name: string; test_type: string; is_active: boolean };
export type RawData = { id: number; task_id: number; record_type: string; values: Record<string, unknown>; recorded_at: string };
export type Report = { id: number; report_code: string; task_id: number; version: number; status: string; created_at: string };
export type Nonconformity = {
  id: number; nc_code: string; title: string; description?: string; source?: string;
  optocoupler_test_record_id?: number | null; laboratory_optocoupler_test_record_id?: number | null; laboratory_reliability_observation_id?: number | null; immediate_action?: string | null;
  root_cause?: string | null; corrective_action?: string | null; effectiveness_check?: string | null;
  status: string; owner_id?: number | null; created_by?: number; closed_by?: number | null;
  created_at: string; closed_at?: string | null;
};

export const statusLabel: Record<string, string> = {
  pending: '待评审', requested: '待审批', returned: '已归还客户', destroyed: '已销毁', disposed: '已处置', received: '新收到', response_review: '待回复审核', response_approved: '回复已批准', response_sent: '已回复客户', pending_extension: '扩项待确认', non_accredited: '非认可项目', accredited: '已认可项目', suspended: '暂停', rejected: '已退回', accepted: '已通过', conditional: '条件接受', quarantined: '隔离待处理', accepted_for_testing: '已接收可检测', custody_transfer_dispatched: '已发出待交接', custody_transfer_accepted: '交接已确认', custody_transfer_rejected: '交接被拒绝', needs_clarification: '需澄清',
  planned: '待执行', in_progress: '进行中', completed: '已完成', reviewed: '已审核', technical_reviewed: '技术审核通过', approved: '已批准', active: '有效', superseded: '已被新版本替代', draft: '草稿',
  open: '开放', investigating: '调查中', action_pending: '待采取措施', effectiveness_check: '效果确认', closed: '已关闭',
  available: '可用', in_use: '使用中', out_of_service: '停用', retired: '退役',
};

export function label(value: string): string { return statusLabel[value] ?? value; }

export type SampleCustodyTransfer = {
  id: number; sample_id: number; from_location: string; to_location: string;
  sender_user_id: number; recipient_user_id: number; status: string;
  dispatch_condition: string; received_condition?: string | null;
  decision_notes?: string | null; confirmed_at?: string | null; created_at: string;
};

export type SampleCustodian = { id: number; username: string; full_name: string };

export type SampleAliquot = {
  id: number; sample_id: number; aliquot_code: string; quantity: number; unit: string;
  purpose: string; preparation_method_document_id: number; preparation_method_version: string;
  preparation_condition: string; storage_location: string; status: string; prepared_by: number;
  prepared_at: string; approved_by?: number | null; approved_at?: string | null;
};



export type SamplePreparationMethod = { id: number; document_code: string; title: string; current_version: string };

export type LaboratoryTechnicalScope = {
  id:number; scope_code:string; revision:number; product_family:string; test_stage:string;
  test_item:string; parameter_code:string; method_document_id:number; method_version:string;
  range_min?:number|null; range_max?:number|null; unit:string; facility:string;
  measurement_uncertainty?:string|null; decision_rule:string; status:string; change_reason:string;
  created_by:number; approved_by?:number|null; approved_at?:string|null; created_at:string;
};

export type SampleRetentionPlan = {
  id: number; sample_id: number; aliquot_id?: number | null; revision: number;
  retention_until: string; storage_location: string; storage_conditions: string;
  responsible_user_id: number; change_reason: string; status: string;
  created_by: number; created_at: string; approved_by?: number | null; approved_at?: string | null;
  release_requested_by?: number | null; release_requested_at?: string | null;
  release_request_reason?: string | null; release_request_evidence?: string | null;
  released_by?: number | null; released_at?: string | null; release_approval_evidence?: string | null;
};

export type LaboratoryComplaint = {
  id:number; complaint_code:string; customer_id:number; sample_id?:number|null; report_id?:number|null; laboratory_report_id?:number|null;
  source:string; subject:string; description:string; received_at:string; status:string; assigned_to?:number|null;
  investigation_summary?:string|null; root_cause?:string|null; corrective_action?:string|null; proposed_response?:string|null;
  response_reviewed_by?:number|null; response_reviewed_at?:string|null; response_review_notes?:string|null;
  response_sent_by?:number|null; response_sent_at?:string|null; response_delivery_method?:string|null;
  response_evidence_reference?:string|null; closure_notes?:string|null; closed_by?:number|null; closed_at?:string|null;
  created_by:number; created_at:string;
};

export type LaboratoryOptocouplerTestRecord = {
  id:number; sample_id:number; product_id:number; unit_identifier:string; parameter_code:string;
  measured_value:number; raw_readings:number[]; import_batch_id?:number|null; source_file_row?:number|null; measurement_time_basis?:string; source_verdict?:string|null; unit:string; lower_limit:number|null; upper_limit:number|null; verdict:string;
  test_conditions:Record<string,unknown>; equipment_id:number; method_document_id:number;
  method_version:string; specification_revision:string; recorded_by:number; measured_at:string;
};

export type LaboratoryComplaintEvent = { id:number; complaint_id:number; action:string; from_status?:string|null; to_status:string; notes:string; actor_user_id:number; occurred_at:string; };

export type SampleDisposition = {
  id: number; sample_id: number; aliquot_id?: number | null; action: string;
  reason: string; customer_authorization_reference: string; disposition_method?: string | null;
  customer_recipient_name?: string | null; witness_user_id?: number | null; status: string;
  requested_by: number; requested_at: string; approved_by?: number | null; approved_at?: string | null;
  completed_by?: number | null; completed_at?: string | null; completion_evidence?: string | null;
  rejected_by?: number | null; rejected_at?: string | null; rejection_reason?: string | null;
};


export type LabOptoCorrection = {
  id:number; report_id:number; complaint_id:number; test_record_id:number;
  previous_values:Record<string,unknown>; corrected_values:Record<string,unknown>;
  reason:string; evidence_reference:string; status:string; requested_by:number; requested_at:string;
  reviewed_by?:number|null; reviewed_at?:string|null; review_notes?:string|null;
};
