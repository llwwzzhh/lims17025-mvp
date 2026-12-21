[CmdletBinding()]
param([string]$ApiBase = "http://127.0.0.1:8000")
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$admin = Read-Host "已创建的系统管理员用户名"
$secure = Read-Host "管理员密码" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try { $password = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }

$tokenResponse = Invoke-RestMethod -Method Post -Uri "$ApiBase/api/auth/token" -ContentType "application/json" -Body (@{username=$admin;password=$password} | ConvertTo-Json)
$password = $null
$headers = @{ Authorization = "Bearer $($tokenResponse.access_token)" }
$tag = (Get-Date).ToUniversalTime().ToString("yyyyMMddHHmmss") + "-" + ([guid]::NewGuid().ToString("N").Substring(0,6))
$customerCode = "DEMO-CUST-$tag"
$contractCode = "DEMO-CONTRACT-$tag"
$sampleCode = "DEMO-SAMPLE-$tag"

$customer = Invoke-RestMethod -Method Post -Uri "$ApiBase/api/customers" -Headers $headers -ContentType "application/json" -Body (@{
    customer_code=$customerCode; name="【演示非真实】半导体客户"; contact_name="演示联系人"; email="demo@example.invalid"
} | ConvertTo-Json)
$checks = @("scope_defined","method_and_version_available","personnel_authorized","equipment_and_calibration_available","sample_requirements_defined","decision_rule_agreed","subcontracting_addressed","turnaround_agreed","deviations_and_customer_requirements_recorded")
$checklist = @{}
foreach ($key in $checks) { $checklist[$key] = $true }
$contract = Invoke-RestMethod -Method Post -Uri "$ApiBase/api/contracts" -Headers $headers -ContentType "application/json" -Body (@{
    contract_code=$contractCode; customer_id=$customer.id; scope="【演示】光电耦合器电性检测流程演练"; method_requirements=@{demo_only=$true; product_family="Optocoupler"}
} | ConvertTo-Json -Depth 8)
$review = Invoke-RestMethod -Method Post -Uri "$ApiBase/api/contracts/$($contract.id)/review" -Headers $headers -ContentType "application/json" -Body (@{
    status="accepted"; notes="【演示】仅用于试用环境界面与流程演练，不代表真实合同评审。"; checklist=$checklist
} | ConvertTo-Json -Depth 8)
$sample = Invoke-RestMethod -Method Post -Uri "$ApiBase/api/samples" -Headers $headers -ContentType "application/json" -Body (@{
    sample_code=$sampleCode; customer_id=$customer.id; contract_id=$contract.id; manufacturer="【演示非真实】"; model="DEMO-OPTO-001"; lot_number="DEMO-LOT-$tag"; quantity=2; condition_on_receipt="【演示】虚构ESD包装状态；非真实样品"
} | ConvertTo-Json -Depth 8)
$receipt = Invoke-RestMethod -Method Post -Uri "$ApiBase/api/samples/$($sample.id)/receipt-inspections" -Headers $headers -ContentType "application/json" -Body (@{
    quantity_received=2; packaging_condition="intact"; seal_condition="intact"; identification_match=$true; decision="accepted"; condition_notes="【演示】合成收样记录，不是实际收样证据。"
} | ConvertTo-Json -Depth 8)

[pscustomobject]@{
    data_classification="DEMO_ONLY_NOT_REAL_LAB_RECORDS"
    customer_code=$customer.customer_code
    contract_code=$contract.contract_code
    sample_code=$sample.sample_code
    receipt_decision=$receipt.decision
    next_step="在试用环境中继续录入演示数据；严禁导出后作为真实检测/质量证据。"
} | Format-List
