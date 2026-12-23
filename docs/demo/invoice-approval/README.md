# Demo: invoice approval

A small Finance process that shows what a workflow adds to a single agent: the sums are never guessed, the rules always hold, and a person decides the exceptions.

```
Chat → What Is It? ─┬─ policy question → Answer Policy Question → End
                    └─ invoice → Read Invoice → Check Totals → Within the Rules? ─┬─ ok ────────→ Confirm → End
                                     ↑                                            └─ otherwise → Finance Approval
                                     │                                                            ├─ approved → Confirm → End
                                     │                                                            └─ rejected ┐
                                     └── a corrected value ── Corrected or Refused? ←──────────────────────────┘
                                                                      └─ anything else → Tell It Was Refused → End
```

| Step | Kind | Shows |
| --- | --- | --- |
| What Is It? | Decision, by decision model | A small model chooses the way, with a safe route when it is unsure |
| Answer Policy Question | Agent | Answers from the knowledge set on the agent |
| Read Invoice | Agent | Reads the attached PDF and returns data |
| Check Totals | Code step | The same fixed calculation every time, approved by a person |
| Within the Rules? | Decision, by rule | `status = ok`, or else to Finance |
| Finance Approval | Approval | Approved and Rejected each have an arrow |
| Corrected or Refused? | Decision, by decision model | A correction goes back to be checked again, a refusal ends the run |
| Tell It Was Refused | Agent | Tells the sender why |

## Set it up

1. **Settings**: choose a decision model. Without one, "What Is It?" treats every message as an invoice, and every rejection counts as a refusal.
2. **Workflows → Import**: `invoice-approval.json`.
3. Open **Check Totals**, press **Test on sample**, then **Approve**, and save. The workflow does not start before somebody here approved its code. The test needs the `sandbox` module, see [deploy/README.md](../../../deploy/README.md).
4. **Knowledge Graphs**: make a store in vector mode, add `purchasing-policy.md` and index it. Choose the store in the Knowledge tab of **Answer Policy Question**.
5. Optional: choose a role in **Finance Approval**. Without a role, any Builder may answer.

## Show it

| Send in the chat | What happens |
| --- | --- |
| `1-within-limit.pdf` | 509.64 EUR, all in order: confirmed without a person |
| `2-over-limit.pdf` | 7,092.80 EUR is above the limit: waits for Finance. Approve it in Approvals |
| `3-wrong-total.pdf` | Says 650.00, but adds up to 620.00: waits for Finance. Reject it with "The supplier confirmed that the total is 620.00". It is read again, passes the check and is confirmed |
| `3-wrong-total.pdf`, once more | Reject it without a comment, or with "We did not order this". The sender is told that it was refused, and the run ends |
| "Up to what amount can an invoice be paid without approval?" | Answered from the policy, no invoice steps run |

The limit of 1,000 EUR is in the code of Check Totals. The policy names the same one, so change both. All companies are invented.
