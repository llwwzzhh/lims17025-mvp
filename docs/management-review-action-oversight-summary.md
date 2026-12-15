# Management review action oversight summary

## Endpoint

`GET /api/quality-management/actions/oversight-summary`

Requires `laboratory.management_review.read`. The endpoint is read-only and is intended as an input to laboratory management review and routine follow-up.

## Response

- `as_of`: UTC timestamp used for all date-window calculations.
- `total_actions`: total action count across lifecycle states.
- `status_counts`: action counts grouped by status.
- `overdue_count`: open and in-progress actions with `due_at < as_of`.
- `due_within_30_days`: open and in-progress actions due from `as_of` through 30 days after it, inclusive.
- `overdue_by_owner`: owner-level overdue count and oldest overdue due date.
- `read_only` and `management_review_input`: explicit usage indicators.

All counts are database aggregates; the endpoint does not load the action register into application memory, change action state, or infer individual performance or culpability. Owner-level figures are follow-up indicators that require context during management review.

Closed and cancelled actions are included in lifecycle totals but excluded from overdue and due-soon calculations.

## Paginated action register endpoints

- `GET /api/quality-management/actions/paged`: supports optional `review_id` and `status_filter`, plus `limit` (default 100, maximum 500) and `offset`.
- `GET /api/quality-management/actions/overdue/paged`: supports `limit` and `offset` for open or in-progress actions past due.

Both endpoints return `items`, `total`, `limit`, `offset`, and `has_more`. Results use stable ordering by `due_at` ascending and then `id` ascending. The legacy list endpoints remain available for compatibility.
