# Workflows (n8n)

n8n is optional in the brief and **no n8n workflow is included**: none was built and validated, so none is shipped.

Integration point if you add one: an n8n *Webhook → HTTP Request* flow can call
`POST /api/events/inbound` with `{"source": "n8n", "event_id": "<unique id>", "request": "..."}`.
Duplicate `event_id`s are ignored, and every write the resulting task proposes still waits for human approval in this
app. In production mode the request needs an operator `X-API-Key`.
