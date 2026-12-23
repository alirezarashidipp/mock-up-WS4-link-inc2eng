# Linking input contract and field reference

[Documentation](../README.md) · [Linking](README.md) · [Example request](llm-request-example.json)

Linking reads `data/output/engagement_candidates.csv` as comma-separated UTF-8, with or without a BOM. The entry point calls `read_candidates()` to get the headers and raw rows, then `read_cases()` to check and group them while retaining their source positions. [Entry point](../../linking.py) · [Candidate file reader](../../app/linking/read_cases.py)

## From candidate file rows to a model request

Assessment and ranking requests use the same three JSON properties. An assessment request contains up to 20 distinct candidates from the incident. A ranking request contains only confirmed candidates from that incident and assigns fresh local candidate numbers for that comparison.

| Property | Content |
| --- | --- |
| `incident` | A list of the 76 selected incident fields. Each entry contains its source `column_name`, English `definition` and source `value`. |
| `field_definitions` | Its `engagement` object contains the English definitions for the 38 selected engagement columns. |
| `engagements` | A table with one shared `columns` list and one array in `rows` per distinct candidate in this batch, up to 20. |

Edit `incident_fields` and `engagement_fields` in the shared YAML selection file to change the fields and order for both assessment and ranking. Each selected name needs an entry in its source definition file. The CSV reader uses the source IDs for grouping even when they are omitted from model requests. An incident field with a missing value still carries its name and definition, with `value` set to `null`. Every engagement row follows the order in `engagements.columns`, including `null` cells. [Selected fields](../../config/linking_fields.yml) · [Request builder](../../app/linking/decision.py)

This example shows the first three columns of the `engagements` table for one incident.

```json
{
  "columns": ["candidate_number", "ENGAGEMENT_ID", "ENGAGEMENT_NAME"],
  "rows": [
    [1, "ENG1", "Card payment processing"],
    [2, "ENG2", "Payroll processing"],
    [3, "ENG3", "Office network support"]
  ]
}
```

`ENGAGEMENT_ID`, `THIRD_PARTY_ID`, `COUPA_THIRD_PARTY_ID` and `CONTRACT_ID` are included in the model input. The model returns the supplied `candidate_number` to identify each assessment. The application uses that number to attach the result to the corresponding source rows.

## Candidate file requirements

| Requirement | Current handling |
| --- | --- |
| First row contains headers | The CSV reader uses header names exactly as read. Empty or repeated names raise an error. |
| `incident_id` header | Required. Each candidate sent for assessment must have a nonblank value. |
| `ENGAGEMENT_ID` or `ENG.ENGAGEMENT_ID` header | Required. A matched row must have a nonblank engagement ID. An incident-only row must have an empty engagement ID. |
| `finding_status` | `MATCHED` rows are candidates. `NO_MATCH` and `INVALID_NAME` rows keep their original positions and receive no assessment. If this header is absent, every populated row requires both IDs. An unknown status raises an error. |
| Additional selected fields | A missing column contributes `null` to the request for that field. |
| Linking output columns in the input | `read_cases()` reserves the seven assessment column names for the output. |
| Row width | Every row with cells must have exactly as many cells as the header, even if they are all empty. A shorter or longer row raises an error. |
| Empty rows | A physical blank line or a full-width row of empty cells keeps its position in the output and receives no assessment. |
| Header-only candidate file | Produces a header-only CSV and makes zero model requests when the required headers are present. |

Header names and identifiers are used as recorded. If Finding uses a custom status header, pass its name as `finding_status_column` to `linking.main()`. The field names below are case-sensitive. [Input reader and checks](../../app/linking/read_cases.py)

When an engagement header collides with an incident header or a Finding detail column, Finding prefixes the engagement header with `ENG.`. For every selected engagement field, Linking first checks for `ENG.<field>` and uses that header when present. Otherwise it uses the unprefixed field. The model receives the canonical name, such as `ENGAGEMENT_NAME`, even when the candidate file column is `ENG.ENGAGEMENT_NAME`. [Finding output headers](../../app/finding/save_csv.py) · [Engagement column selection](../../app/linking/read_cases.py)

## Grouping, duplicates and source positions

Candidate rows are grouped by the recorded `incident_id`, following the order in which matched incidents first appear. All 76 selected incident values must agree across that incident's candidate rows. A difference raises an error before model processing. This comparison occurs before whitespace-only values are converted to `null`, so an empty cell and a whitespace string in otherwise repeated incident data can trigger a mismatch.

Within an incident, an engagement is identified by the complete tuple of its source ID and selected values. Identical tuples share one candidate and one model assessment. Their original row positions are retained, and the assessment is written to every matching position. Records with the same `ENGAGEMENT_ID` but different selected values are separate candidates.

Distinct engagements keep their order of first appearance. Linking sends them in batches of up to 20, repeating the same incident data in every request. Candidate numbers start at 1 in each batch. The application maps each returned `candidate_number` to a candidate within that batch and then to its original CSV rows, regardless of response order. [Grouping and duplicate handling](../../app/linking/read_cases.py) · [Response mapping](../../app/linking/validate_response.py)

For example, suppose rows 2 and 5 contain the same incident and identical engagement values, row 3 contains a different engagement for that incident, and row 4 belongs to another incident. The first assessment request contains the two distinct candidates. Only confirmed candidates proceed to ranking. Rows 2 and 5 receive the same assessment, row 3 receives the second assessment, and row 4 keeps its original position in the final CSV.

## Values sent to the model

An empty cell, a whitespace-only value or an absent optional column becomes JSON `null`. Nonblank source strings keep their original content. CSV fields, including identifiers with leading zeros, are read as text.

The request includes `classified_supplier_name` and Finding's `standardised_supplier_name` as supplier selection context. Finding also supplies `class`, `matched_supplier_column`, `match_type`, `found_name_in_source`, `fuzzy_similarity_pct` and `finding_status`. Linking preserves those columns in the CSV and omits them from the model request.

The request includes the raw source fields `supplier_name` and `unlisted_supplier_name`. It omits upstream classification outputs such as `recorded_cause`, `supplier_product_or_service` and `supplier_name_confidence` because they are outside the default `incident_fields` list. The CSV retains all original candidate file columns, including any extra fields. [Request field selection](../../app/linking/decision.py) · [CSV preservation](../../linking.py)

## Incident fields

These 76 definitions reproduce the selected entries in the incident YAML. The wording provides source-field context. In this Linking stage, `incident_id` is included in the model payload as well as used locally for grouping. [Incident definitions](../../config/incident_columns.yml)

| Field | Definition |
| --- | --- |
| `incident_id` | Unique identifier of the incident, preserved locally to associate its original source data with its classification result. |
| `incident_description` | A detailed incident narrative describing symptoms, timing, impact, and investigation context. |
| `configuration_item_name` | The application, service, or configuration item associated with the incident. |
| `incident_assignment_group_name` | The support group assigned to the incident, which does not by itself establish causal responsibility. |
| `incident_business_impact` | Recorded effects of the incident on business services, transactions, customers, or regions. |
| `incident_category` | The high-level incident category recorded in the source system. |
| `incident_cause_details` | Recorded details about suspected or established incident causes. |
| `incident_caused_change_order_id` | The identifier of a change order linked in the source system as a possible or recorded cause of the incident. |
| `incident_close_code` | The code or label used to categorize how the incident was closed. |
| `incident_closed_datetime` | The recorded date and time when the incident was closed; the time zone is not specified here. |
| `incident_created_datetime` | The recorded date and time when the incident record was created; the time zone is not specified here. |
| `incident_disruption_flag` | The recorded flag indicating whether the incident is associated with a disruption. |
| `incident_disruption_name` | The name or label of the disruption associated with the incident. |
| `incident_duration_minutes` | The recorded incident duration in minutes, preserved as source text. |
| `incident_impacted_business_service_name` | The business service recorded as affected by the incident. |
| `incident_impacted_location_name` | The location or locations recorded as affected by the incident. |
| `incident_last_modified_datetime` | The recorded date and time of the incident record's latest update, which does not by itself establish when a cause was confirmed. |
| `incident_open_datetime` | The recorded date and time when the incident was opened; the time zone is not specified here. |
| `incident_parent_id` | The identifier of the parent incident linked to this incident. |
| `incident_resolution_description` | The recorded description or label of the incident resolution, which does not by itself establish who caused the incident. |
| `incident_resolution_notes` | Free-text incident resolution notes that may also describe contributing causes. |
| `incident_severity_code` | The severity code recorded for the incident; its scale is not defined here. |
| `incident_short_description` | A short summary of the reported incident and its main symptoms. |
| `incident_status` | The incident's recorded lifecycle status. |
| `incident_subcategory` | The more specific incident category recorded beneath the main category. |
| `major_incident_findings` | Recorded findings from the major-incident investigation. |
| `major_incident_summary` | A narrative summary of the major incident, including key events, symptoms, and impact. |
| `problem_id` | The identifier of the problem record associated with the incident. |
| `problem_summary` | A short summary of the problem linked to the incident. |
| `problem_close_datetime` | The recorded date and time when the problem record was closed; the time zone is not specified here. |
| `problem_close_notes` | Problem closure notes that may summarize the investigation, root cause, and conclusions. |
| `problem_configuration_item_name` | The application, service, or configuration item associated with the problem record. |
| `problem_description` | A description of the underlying problem, its symptoms, and investigation context. |
| `problem_last_modified_datetime` | The recorded date and time of the problem record's latest update, which does not by itself establish when a cause was confirmed. |
| `problem_open_datetime` | The recorded date and time when the problem record was opened; the time zone is not specified here. |
| `problem_related_incident_id` | The identifier of an incident linked from the problem record. |
| `problem_resolution_description` | A description or label of the resolution recorded for the underlying problem. |
| `problem_resolution_details` | Detailed resolution information recorded for the problem, which may describe proposed or completed actions. |
| `problem_risk_details` | Recorded information about risks associated with the problem or its resolution. |
| `problem_root_cause` | The root-cause explanation recorded on the problem record, including any stated mechanism or contributing conditions. |
| `problem_ticket_status` | The lifecycle status recorded for the linked problem ticket. |
| `problem_workaround` | A temporary workaround recorded for the problem; the source text determines whether it was proposed or applied. |
| `problem_cause_notes` | Investigation notes recorded on the problem about causal findings, suspected causes, or supporting observations. |
| `root_cause_id` | The identifier of the root-cause investigation task associated with the problem. |
| `root_cause_business_service_name` | The business service associated with the root-cause investigation task. |
| `root_cause_first_reported_by_incident_id` | The incident identifier recorded as the first report associated with the root-cause investigation task. |
| `root_cause_impact_code` | The impact code recorded on the root-cause investigation task; its scale is not defined here. |
| `root_cause_priority_code` | The priority code or label recorded on the root-cause investigation task; its scale is not defined here. |
| `root_cause_status_code` | The recorded lifecycle status code or label of the root-cause investigation task. |
| `root_cause_active_flag` | The recorded flag indicating whether the root-cause investigation task is active. |
| `root_cause_technology_owning_org_l2_name` | The level-two technology organization recorded as owning the root-cause task, without implying causal responsibility. |
| `root_cause_assignment_group_name` | The support group assigned to the root-cause task, which does not by itself establish causal responsibility. |
| `root_cause_category` | The category recorded for the root-cause investigation task. |
| `root_cause_code` | The recorded root-cause category or label, interpreted alongside the supporting narrative rather than as proof of responsibility. |
| `root_cause_notes` | The explanation of the root cause, contributing conditions, and causal mechanism recorded on the root-cause investigation task. |
| `root_cause_close_code` | The code or label describing the closure outcome of the root-cause investigation task. |
| `root_cause_close_notes` | Closure notes for the root-cause task that may include findings, resolution details, and preventive recommendations. |
| `root_cause_configuration_item_name` | The application, service, or configuration item associated with the root-cause investigation task. |
| `root_cause_description` | The detailed description of the issue, investigation, and work covered by the root-cause task. |
| `root_cause_fix_notes` | Recorded fix instructions, corrective actions, or preventive recommendations for the root-cause task; the text determines whether actions were proposed or completed. |
| `root_cause_read_across_action_flag` | The recorded flag for read-across actions concerning similar services or systems. |
| `root_cause_read_across_details` | Recorded details about applying root-cause findings or corrective actions to similar services or systems. |
| `root_cause_short_description` | A short summary of the root-cause investigation task and the issue it addresses. |
| `root_cause_type` | The type of task recorded for the root-cause investigation. |
| `unlisted_supplier_name` | A supplier name recorded outside the listed supplier selection; its presence alone does not establish accountable supplier identity. |
| `supplier_name` | The supplier name recorded in the source; its presence alone does not establish causal responsibility or the identity of the accountable supplier. |
| `root_cause_urgency_code` | The urgency code or label recorded on the root-cause investigation task; its scale is not defined here. |
| `incident_additional_comments` | Additional comments recorded for the incident, including context, communications, or follow-up information. |
| `incident_comments_and_work_notes` | Combined comments and work notes recorded for the incident, potentially including communications, operational updates, and investigation observations. |
| `incident_work_notes` | Work-log notes recorded for the incident, potentially including operational updates, investigation observations, and impact details. |
| `problem_comments_and_work_notes` | Combined comments and work notes recorded for the problem, potentially including investigation updates, communications, and progress details. |
| `problem_task_work_notes` | Work notes recorded for a problem task, potentially including investigation observations, actions, and progress. |
| `problem_task_work_notes_list` | A collection of work notes associated with the problem task, preserved in its source text format. |
| `euc_load_date` | The data-load date or timestamp recorded in the source extract; it does not by itself date the incident, causal findings, or restoration. |
| `classified_supplier_name` | Accountable supplier name exactly as recorded, without shortening, expansion, or normalization; Unknown if unresolved; null for other classes. |
| `standardised_supplier_name` | Cleaned form of the original incident supplier name used by Finding. |

## Engagement fields

Each candidate row starts with its local `candidate_number`, followed by the values of these 38 source fields in the order shown. Definitions reproduce the selected entries in the engagement YAML. [Engagement definitions](../../config/engagement_columns.yml)

| Field | Definition |
| --- | --- |
| `ENGAGEMENT_ID` | Unique identifier for the third-party engagement record. |
| `ENGAGEMENT_NAME` | Name of the engagement, service, system or supplier arrangement. |
| `ENGAGEMENT_DESCRIPTION_TEXT` | Free-text description of the service, system, product or business purpose. |
| `ENGAGEMENT_STATUS_NAME` | Recorded lifecycle stage of the engagement, such as due diligence. |
| `THIRD_PARTY_ID` | Identifier for the supplier in the engagement register. |
| `COUPA_THIRD_PARTY_ID` | Identifier for the supplier in Coupa. |
| `THIRD_PARTY_NAME` | Supplier name recorded in the source system. |
| `THIRD_PARTY_NORMALISED_NAME` | Standardised version of the recorded supplier name. |
| `THIRD_PARTY_TYPE_NAME` | Type of organisation providing the service, such as an external third party. |
| `CONTRACT_REFERENCE_NUM_TEXT` | Reference number recorded for the associated contract. |
| `CONTRACT_ID` | Unique identifier for the related contract. |
| `HUB_SITE_NAME` | Hub location recorded for the engagement. |
| `SOURCE_SERVICE_CATEGORY_NAME` | Service category as recorded in the source system. |
| `SERVICE_CATEGORY_L1_NAME` | Highest-level service category. |
| `SERVICE_CATEGORY_L2_NAME` | Service subcategory under the level 1 category. |
| `SERVICE_CATEGORY_L3_NAME` | Service subcategory under the level 2 category. |
| `ENGAGEMENT_CLASSIFICATION_LEVEL_NAME` | Classification level assigned to the engagement. |
| `ENGAGEMENT_COVERAGE_TYPE_NAME` | Geographic scope recorded for the engagement, such as global coverage. |
| `MANAGING_BGI_NAME` | HSBC business or Group Infrastructure unit responsible for managing the engagement. |
| `MANAGING_BGI_L1_NAME` | Level 1 HSBC organisational unit in the engagement's management hierarchy. |
| `MANAGING_BGI_L2_NAME` | Level 2 HSBC organisational unit in the engagement's management hierarchy. |
| `MANAGING_BGI_L3_NAME` | Level 3 HSBC organisational unit in the engagement's management hierarchy. |
| `MANAGING_BGI_L4_NAME` | Level 4 HSBC organisational unit in the engagement's management hierarchy. |
| `MANAGING_BGI_L5_NAME` | Level 5 HSBC organisational unit in the engagement's management hierarchy. |
| `CONSUMING_BGI_DISTINCT_L1_NAME_LIST_TEXT` | Distinct level 1 HSBC organisational units that use the service. |
| `CONSUMING_BGI_DISTINCT_L2_NAME_LIST_TEXT` | Distinct level 2 HSBC organisational units that use the service. |
| `CONSUMING_BGI_DISTINCT_L3_NAME_LIST_TEXT` | Distinct level 3 HSBC organisational units that use the service. |
| `CONSUMING_BGI_DISTINCT_L4_NAME_LIST_TEXT` | Distinct level 4 HSBC organisational units that use the service. |
| `CONSUMING_BGI_DISTINCT_L5_NAME_LIST_TEXT` | Distinct level 5 HSBC organisational units that use the service. |
| `CONTRACTS_DETAIL_CONTRACT_NAME` | Title of the contract associated with the engagement. |
| `CONTRACTS_DETAIL_CONTRACT_DESC` | Free-text description of the associated contract. |
| `CONTRACTS_DETAIL_COMMODITY_CODE` | Code for the procurement commodity assigned to the contract. |
| `CONTRACTS_DETAIL_COMMODITY_NAME` | Name of the procurement commodity assigned to the contract. |
| `CONTRACTS_DETAIL_PROCUREMENT_CATEGORY_L0_TEXT` | Level 0 procurement category recorded for the contract. |
| `CONTRACTS_DETAIL_PROCUREMENT_CATEGORY_L1_TEXT` | Level 1 procurement category recorded for the contract. |
| `CONTRACTS_DETAIL_PROCUREMENT_CATEGORY_L2_TEXT` | Level 2 procurement category recorded for the contract. |
| `CONTRACTS_DETAIL_PROCUREMENT_CATEGORY_L3_TEXT` | Level 3 procurement category recorded for the contract. |
| `ENGAGEMENT_EXECUTED_DATE` | Date the engagement was executed. |
