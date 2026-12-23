# Demo: quote builder

A customer request becomes a PDF quote within minutes. The prices are calculated by code, and a discount above the limit waits for the sales manager.

```
Chat → Read Request → Price It → Within the Limits? ─┬─ ok ───────→ Write Quote → End
            ↑                                        ├─ otherwise → Ask What Is Missing → End
            │                                        └─ too much  → Sales Manager Approval ─┬─ approved → Write Quote → End
            │                                                                               └─ rejected ┐
            └── another discount or quantity ── Other Offer or No? ←────────────────────────────────────┘
                                                      └─ anything else → Say There Is No Quote → End
```

| Step | Kind | Shows |
| --- | --- | --- |
| Read Request | Agent | Understands free text, names no price |
| Price It | Code step | Price list, discount, VAT, and the lowest margin |
| Within the Limits? | Decision, by rule | Up to 10% discount and at least 25% margin need nobody |
| Sales Manager Approval | Approval | "At most 10%" in a rejection prices the quote again |
| Write Quote | Agent with PDF | Is told to leave limits and approvals out. Read the PDF before you send it |

## Set it up

1. **Settings**: choose a decision model. Without one, every rejection ends the run.
2. **Workflows → Import**: `quote-builder.json`. The PDF and download tools come with the app.
3. Open **Price It**, press **Test on sample**, then **Approve**, and save. The workflow does not start before that. The test needs the `sandbox` module, see [deploy/README.md](../../../deploy/README.md).
4. Optional: choose a role in **Sales Manager Approval**. Without a role, any Builder may answer.

## Show it

Start a new chat for each row, so that no earlier request is mixed in.

| Send in the chat | What happens |
| --- | --- |
| "Blue Bay Hotels wants 12 sit-stand desks of 160 cm, 12 office chairs and one day of setup, with 8% discount." | 12,731.33 EUR with VAT, straight to the PDF |
| "Blue Bay Hotels wants 12 sit-stand desks of 160 cm and 12 office chairs, with 20% discount." | Above the limit: waits for the sales manager. Reject it with "At most 10%". It is priced again (11,784.96 EUR) and goes straight to the PDF. A comment with more than 10% comes back for a second look |
| The same, rejected with "No, they still owe us money" | The sender is told, and the run ends |
| "A quote for some desks and a coffee machine, please." | Asks for the customer, the quantity and what is meant |

Products, prices and limits are in the code of Price It, and the codes also in the prompt of Read Request: change both. The limits are also in the table above. All numbers and companies are invented.
