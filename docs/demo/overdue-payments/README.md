# Demo: overdue payment reminders

Attach the list of open invoices, get the letters. The days and sums are calculated, and Finance is asked before final notices are written.

```
Chat → Read List → Sort by Age → What Is Due? ─┬─ only reminders → Write Reminders → End
                                               ├─ final notices → Finance Approval ─┬─ approved → Write All Letters → End
                                               │                                    └─ rejected → Write Reminders → End
                                               ├─ nothing → Say Nothing Is Due → End
                                               └─ the list has a mistake → Say What Is Wrong → End
```

| Step | Kind | Shows |
| --- | --- | --- |
| Read List | Agent | Turns an Excel file into data |
| Sort by Age | Code step | A final notice only after more than 30 days and two reminders. A disputed invoice gets no letter |
| What Is Due? | Decision, by rule | Four ways, without a model |
| Finance Approval | Approval | A rejection still sends the friendly reminders out for writing |
| Write Reminders, Write All Letters | Agent with Word | One document with all letters, as a download |

## Set it up

1. **Workflows → Import**: `overdue-payments.json`. The Word and download tools come with the app.
2. Open **Sort by Age**, press **Test on sample**, then **Approve**, and save. The workflow does not start before that. The test needs the `sandbox` module, see [deploy/README.md](../../../deploy/README.md).
3. Optional: choose a role in **Finance Approval**. Without a role, any Builder may answer.

## Show it

Start a new chat for each row, so that no earlier request is mixed in.

| Send in the chat | What happens |
| --- | --- |
| `1-only-reminders.xlsx` | Two letters: Harbour Cafe (605.50 EUR, two invoices) and Lumen Studio (1,240.00 EUR). Nobody is asked |
| `2-final-notices.xlsx` | Olive Press owes 3,910.50 EUR: waits for Finance. Kite & Co is left out, as its invoice is disputed |
| The same, but reject it | Only the two reminders are written, and the answer says why |
| `3-nothing-due.xlsx` | No letter is needed |

The letters are drafts with places to fill in: the app sends none. The limits are in the code of Sort by Age. All companies are invented.
