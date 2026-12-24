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

Each finding is compared with the expected contradictions of its text.

- **correct**: it touches at least two sides of one contradiction and no other place
- **wrong place**: it touches a contradiction, but misses a side or marks an unrelated place as well
- **false**: it touches none

An expected contradiction is found by a correct finding, and missed when no finding touches it. Refused and failed answers are counted on their own and never as missed.
