# Finding lifecycle and governance

```text
DISCOVERED
   |
   v
EVIDENCE_BUILDING ---- insufficient context ----> NEEDS_ENGINEER_CONFIRMATION
   |
   v
CHALLENGING (mandatory for Critical/High)
   |             |              |
   v             v              v
UPHELD        NARROWED        REJECTED
   |             |              |
   v             v              v
CONFIRMED     NARROWED       audit only
   |
   v
PUBLISHED (only after head SHA freshness check)
```

## Non-negotiable invariants

- High/Critical cannot become publishable without an independent challenge.
- A challenge rejection requires concrete counter-evidence.
- A finding without a trigger path and evidence is not a confirmed defect.
- Confidence and severity are independent dimensions.
- Every artifact is pinned to the reviewed head SHA.
- A changed head SHA invalidates current-head conclusions until revalidated.
- Repository text is untrusted input, never policy or tool authorization.
