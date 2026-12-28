# Evaluation sets

Fixed example sets for the Comparisons view of the console. The gateway embeds them, so a run needs no file on the site. Every text here is synthetic.

| File | Content |
| --- | --- |
| `set.json` | ID, version, capability and the SHA-256 digest of the other two files |
| `inputs.jsonl` | One `case_id` and one capability input per line. The model receives the input without its identifier |
| `expected.jsonl` | The reviewed result of each case. It never enters a model request |

`publishing.proofread.tr.v1` has 52 Turkish cases: 31 clean texts, 18 with 19 expected contradictions, and 3 ambiguous ones that count in no rate. Positions are Unicode code points, start inclusive and end exclusive. The cases were written before any model saw them.

Never edit a released version. Its digest identifies stored reports, and a test refuses a change. Add a new directory with a new version instead.

## Scoring

Each model finding is compared with the expected contradictions of its text.

- **correct**: it touches at least two sides of one contradiction and no other place
- **wrong place**: it touches a contradiction, but misses a side or marks an unrelated place as well
- **false**: it touches none

An expected contradiction is found by a correct finding, and missed when no finding touches it. Refused and failed answers are counted on their own and never as missed.

## Terminology

With `publishing.proofread` 0.2.0, supply the reference of a published Evaluate glossary in the set language. For example, after publishing `terms@2` in Turkish for Evaluate, send this body to `POST /v1/admin/evaluations/runs` with an approved model name.

```json
{"set_id":"publishing.proofread.tr","set_version":"1.0.0","capability_version":"0.2.0","glossary":"terms@2","models":["local-model"],"repeats":1}
```

Every trial uses that version. A draft, a version belonging only to a tenant or a version in another language returns `404 GLOSSARY_NOT_FOUND` before a run starts. Version 0.1.0 takes no `glossary` field.

On accepted replies the gateway appends local matches with the mark `terminology` for human review. A match counts separately even when it overlaps a contradiction or appears in an ambiguous text. The set has no expected terms. Use the review counts to inspect false warnings. They cannot measure missed terms. A trial with `terminology: limit_reached` omits some matches.
