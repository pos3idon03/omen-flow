# myDATA Gov MCP Server

MCP server wrapping the AADE myDATA REST API (Greek electronic books / tax platform).

## Tools

- **request_my_income** - Retrieve income records for a date range
- **request_my_expenses** - Retrieve expense records for a date range
- **send_invoices** - Submit one or more invoices to myDATA
- **cancel_invoice** - Cancel a previously submitted invoice by MARK

## Authentication

Credentials (AADE user ID and subscription key) are passed per-request via HTTP headers from the backend MCP client, not as environment variables.
