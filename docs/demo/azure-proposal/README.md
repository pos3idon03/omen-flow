# Demo: Azure solution proposal

From the notes of a customer meeting to the slides. The size and the estimate are calculated, the services are looked up in Microsoft's documentation, and an architect approves the design before the slides are made.

```
Chat → Read Needs → Size and Estimate → Enough to Go On? ─┬─ ok → Design Solution → Architect Approval ─┬─ approved → Make Slides → End
                                                          │             ↑                               └─ rejected ┐
                                                          │             └─── a change ─── Change or Stop? ←─────────┘
                                                          │                                    └─ anything else → Say It Was Stopped → End
                                                          └─ otherwise → Ask for the Rest → End
```

| Step | Kind | Shows |
| --- | --- | --- |
| Size and Estimate | Code step | The same needs always give the same size and price |
| Design Solution | Agent with Microsoft Docs | Names its source for each service |
| Architect Approval | Approval | A comment changes the design |
| Make Slides | Agent with PowerPoint | A presentation with the parts as a diagram, as a download |

## Set it up

1. **Tools**: add an MCP server with the name `Microsoft Docs` and the address `https://learn.microsoft.com/api/mcp`, without a key. It is free and belongs to Microsoft. Do this before the import, which finds the tool by its name.
2. **Settings**: choose a decision model. Without one, every rejection ends the run.
3. **Workflows → Import**: `azure-proposal.json`.
4. Open **Size and Estimate**, press **Test on sample**, then **Approve**, and save. The workflow does not start before that. The test needs the `sandbox` module, see [deploy/README.md](../../../deploy/README.md).
5. Optional: choose a role in **Architect Approval**. Without a role, any Builder may answer.

## Show it

Start a new chat for each row, so that no earlier request is mixed in.

| Send in the chat | What happens |
| --- | --- |
| `meeting-notes.txt`, or its text | 1,083.80 EUR a month, within the budget. The design waits for the architect. Reject it with "Add a web application firewall", then approve the new one. The estimate does not include it, and the design must say so |
| "A web app for Meridian Clinics, please." | Asks for the users, the database and the rest |

The prices in Size and Estimate are examples and not those of Microsoft. Replace them before real use. Design Solution searches Microsoft's documentation and is told to leave the customer out of the search. The customer is invented.
