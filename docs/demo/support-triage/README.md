# Demo: support triage

Three kinds of messages, three ways: questions are answered at once, faults get a priority by fixed rules, and replies about complaints and money wait for a person.

```
Chat → What Is It? ─┬─ question → Answer Question → End
                    ├─ fault → Collect Facts → Set Priority → Write Ticket → End
                    └─ complaint, money, or not sure → Draft Reply → Support Lead Approval ─┬─ approved → Give Approved Reply → End
                                                           ↑                                └─ rejected ┐
                                                           └─── a change ─── Rewrite or Take Over? ←────┘
                                                                                 └─ anything else → Say Who Takes Over → End
```

| Step | Kind | Shows |
| --- | --- | --- |
| What Is It? | Decision, by decision model | When it is not sure, a person reads the reply |
| Answer Question | Agent with knowledge | Answers from the help pages only |
| Set Priority | Code step | The same report always gets the same priority |
| Support Lead Approval | Approval | A comment improves the reply, and no loop goes on without one |

## Set it up

1. **Settings**: choose a decision model. Without one, every message goes to Draft Reply.
2. **Workflows → Import**: `support-triage.json`.
3. Open **Set Priority**, press **Test on sample**, then **Approve**, and save. The workflow does not start before that. The test needs the `sandbox` module, see [deploy/README.md](../../../deploy/README.md).
4. **Knowledge Graphs**: make a store in vector mode, add `help-pages.md` and index it. Choose the store in the Knowledge tab of **Answer Question**.
5. Optional: choose a role in **Support Lead Approval**. Without a role, any Builder may answer.

## Show it

Start a new chat for each row, so that no earlier request is mixed in.

| Send in the chat | What happens |
| --- | --- |
| "How do I move a booking to another day?" | Answered from the help pages |
| "Since this morning the calendar is a white page. 14 of us cannot work!" | Ticket with P1, an answer within one hour |
| "The export button is a bit slow for me." | Ticket with P3 |
| "You charged me twice in November and nobody answers. I want my money back." | A reply is drafted and waits. Reject it with "Say that we refund the second payment within 5 working days", then approve the new one |

The decision model does the sorting and can be wrong. The other two ways are told to promise no money. Tidepool and its help pages are invented. The app writes the ticket and the replies, but sends them nowhere.
