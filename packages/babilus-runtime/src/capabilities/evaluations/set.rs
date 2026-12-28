//! Example sets reviewed in this repository, and the comparison of findings with the
//! expected result. The rules are described in contracts/evaluation-sets/README.md.
use super::super::hex;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{collections::BTreeMap, sync::LazyLock};

macro_rules! embedded {
    ($name:literal) => {
        [
            include_str!(concat!(
                "../../../../../contracts/evaluation-sets/",
                $name,
                "/set.json"
            )),
            include_str!(concat!(
                "../../../../../contracts/evaluation-sets/",
                $name,
                "/inputs.jsonl"
            )),
            include_str!(concat!(
                "../../../../../contracts/evaluation-sets/",
                $name,
                "/expected.jsonl"
            )),
        ]
    };
}

pub(super) static SETS: LazyLock<Vec<Set>> = LazyLock::new(|| {
    [embedded!("publishing.proofread.tr.v1")]
        .into_iter()
        .filter_map(|files| Set::load(files.map(|text| text.replace('\r', ""))))
        .collect()
});

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Manifest {
    id: String,
    version: String,
    title: String,
    capability_id: String,
    locale: String,
    synthetic: bool,
    inputs_sha256: String,
    expected_sha256: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Input {
    case_id: String,
    input: Value,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Expected {
    case_id: String,
    group: String,
    words: u32,
    verdict: String,
    conflicts: Vec<Value>,
    #[serde(rename = "tags")]
    _tags: Vec<String>,
    note: String,
}

pub(super) struct Set {
    pub id: String,
    pub locale: String,
    pub version: String,
    pub title: String,
    pub capability_id: String,
    pub sha256: String,
    /// The stored form. Each case holds its input and the expected result side by side.
    pub cases: Vec<Value>,
}

impl Set {
    /// An altered file keeps the set out, because its version would no longer name its content.
    fn load([manifest, inputs, expected]: [String; 3]) -> Option<Self> {
        let sha256 = hex(manifest.as_bytes());
        let manifest: Manifest = serde_json::from_str(&manifest).ok()?;
        if !manifest.synthetic
            || manifest.inputs_sha256 != hex(inputs.as_bytes())
            || manifest.expected_sha256 != hex(expected.as_bytes())
        {
            return None;
        }
        let mut answers = expected
            .lines()
            .map(|line| serde_json::from_str::<Expected>(line).ok())
            .map(|row| row.map(|row| (row.case_id.clone(), row)))
            .collect::<Option<BTreeMap<_, _>>>()?;
        let cases = inputs
            .lines()
            .map(|line| {
                let Input { case_id, input } = serde_json::from_str(line).ok()?;
                if input["language"] != manifest.locale {
                    return None;
                }
                let row = answers.remove(&case_id)?;
                Some(json!({
                    "id":case_id,"group":row.group,"words":row.words,"verdict":row.verdict,
                    "note":row.note,"expected":row.conflicts,"input":input
                }))
            })
            .collect::<Option<Vec<_>>>()?;
        (answers.is_empty() && !cases.is_empty()).then_some(Self {
            id: manifest.id,
            locale: manifest.locale,
            version: manifest.version,
            title: manifest.title,
            capability_id: manifest.capability_id,
            sha256,
            cases,
        })
    }

    pub(super) fn find(id: &str, version: &str) -> Option<&'static Self> {
        SETS.iter().find(|s| s.id == id && s.version == version)
    }

    pub(super) fn summary(&self, versions: &[&str]) -> Value {
        let count = |verdict: &str| {
            self.cases
                .iter()
                .filter(|c| c["verdict"] == verdict)
                .count()
        };
        let errors: usize = self.cases.iter().map(expected_errors).sum();
        json!({
            "id":self.id,"version":self.version,"title":self.title,"sha256":self.sha256,
            "capability_id":self.capability_id,"capability_versions":versions,"synthetic":true,"locale":self.locale,
            "cases":self.cases.len(),"clean":count("clean"),"contradictory":count("contradiction"),
            "ambiguous":count("ambiguous"),"expected_errors":errors
        })
    }
}

fn scored(case: &Value) -> bool {
    case["verdict"] != "ambiguous"
}

/// Contradictions that count in the rates.
pub(super) fn expected_errors(case: &Value) -> usize {
    if scored(case) {
        case["expected"].as_array().map_or(0, Vec::len)
    } else {
        0
    }
}

#[derive(Deserialize)]
struct Place {
    field: String,
    start: usize,
    end: usize,
}

impl Place {
    fn overlaps(&self, other: &Self) -> bool {
        self.field == other.field && self.start < other.end && other.start < self.end
    }
}

type Side = Vec<Place>;

#[derive(Deserialize)]
struct Marked {
    #[serde(default)]
    kind: String,
    spans: Vec<Place>,
}

/// One mark per finding and one state per expected contradiction.
fn judge(findings: &[Marked], conflicts: &[Vec<Side>]) -> (Vec<&'static str>, Vec<&'static str>) {
    let mut states = vec!["missed"; conflicts.len()];
    let marks = findings
        .iter()
        .map(|finding| {
            // The set labels contradictions only. A term can even overlap a labelled place.
            if finding.kind == "terminology" {
                return "terminology";
            }
            let touches = |side: &Side| {
                finding
                    .spans
                    .iter()
                    .any(|span| side.iter().any(|place| span.overlaps(place)))
            };
            // The first contradiction it touches decides.
            let Some((number, sides)) = conflicts
                .iter()
                .enumerate()
                .find(|(_, sides)| sides.iter().any(touches))
            else {
                return "false";
            };
            let hits = sides.iter().filter(|side| touches(side)).count();
            let stray = finding
                .spans
                .iter()
                .any(|span| !sides.iter().flatten().any(|place| span.overlaps(place)));
            let mark = if hits >= 2 && !stray {
                "correct"
            } else {
                "wrong_place"
            };
            if states[number] != "correct" {
                states[number] = mark;
            }
            mark
        })
        .collect();
    (marks, states)
}

/// The automatic result of one accepted answer. None if the stored data has another shape.
pub(super) fn score(case: &Value, findings: &Value) -> Option<Value> {
    let findings: Vec<Marked> = serde_json::from_value(findings.clone()).ok()?;
    if !scored(case) {
        let marks: Vec<_> = findings
            .iter()
            .map(|finding| {
                if finding.kind == "terminology" {
                    "terminology"
                } else {
                    "unscored"
                }
            })
            .collect();
        return Some(json!({"marks":marks,"conflicts":[]}));
    }
    let conflicts: Vec<Vec<Side>> = serde_json::from_value(case["expected"].clone()).ok()?;
    let (marks, conflicts) = judge(&findings, &conflicts);
    Some(json!({"marks":marks,"conflicts":conflicts}))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::findings::Document;

    #[test]
    fn released_set_is_unchanged_and_its_positions_match_the_text() {
        let [set] = SETS.as_slice() else {
            panic!("the embedded set was refused")
        };
        // A new digest needs a new version, because stored reports name this one.
        assert_eq!(
            (set.id.as_str(), set.version.as_str(), set.sha256.as_str()),
            (
                "publishing.proofread.tr",
                "1.0.0",
                "a94d10efe33890f13dbb0537a2c626eee381969b3b6440de74910e297bf5f949"
            )
        );
        let summary = set.summary(&[]);
        for (key, count) in [
            ("cases", 52),
            ("clean", 31),
            ("contradictory", 18),
            ("ambiguous", 3),
            ("expected_errors", 19),
        ] {
            assert_eq!(summary[key], count, "{key}");
        }
        for case in &set.cases {
            let document: Document = serde_json::from_value(case["input"].clone()).unwrap();
            assert!(document.valid(), "{}", case["id"]);
            assert_eq!(case["input"]["document_revision"], case["id"]);
            // The identifier stays out of the text that the model receives.
            assert!(
                !json!(document)
                    .to_string()
                    .contains(case["id"].as_str().unwrap())
            );
            assert_eq!(case["verdict"] == "clean", case["expected"] == json!([]));
            for conflict in case["expected"].as_array().unwrap() {
                assert!(conflict.as_array().unwrap().len() >= 2);
                for place in conflict.as_array().unwrap().iter().flat_map(|side| {
                    let side = side.as_array().unwrap();
                    assert!(!side.is_empty());
                    side
                }) {
                    let source = case["input"][place["field"].as_str().unwrap()].as_str();
                    let at = |key: &str| place[key].as_u64().unwrap() as usize;
                    let found: String = source
                        .unwrap()
                        .chars()
                        .skip(at("start"))
                        .take(at("end") - at("start"))
                        .collect();
                    assert_eq!(place["text"], found, "{}", case["id"]);
                }
            }
        }
    }

    #[test]
    fn altered_files_are_refused() {
        let files = embedded!("publishing.proofread.tr.v1").map(|t| t.replace('\r', ""));
        assert!(Set::load(files.clone()).is_some());
        for number in 0..3 {
            let mut changed = files.clone();
            changed[number] = changed[number]
                .replacen("TR", "XX", 1)
                .replacen("true", "false", 1);
            if changed[number] != files[number] {
                assert!(Set::load(changed).is_none(), "{number}");
            }
        }
    }

    #[test]
    fn a_term_on_a_label_is_always_reviewed_separately() {
        let span = json!({"field":"body","start":0,"end":4});
        let mut case = json!({"verdict":"contradiction","expected":[
            [[span],[{"field":"body","start":8,"end":12}]]
        ]});
        let term = json!([{"kind":"terminology","spans":[span]}]);
        assert_eq!(
            score(&case, &term).unwrap(),
            json!({"marks":["terminology"],"conflicts":["missed"]})
        );
        case["verdict"] = json!("ambiguous");
        assert_eq!(
            score(&case, &term).unwrap(),
            json!({"marks":["terminology"],"conflicts":[]})
        );
    }

    #[test]
    fn findings_are_compared_with_each_side_of_a_contradiction() {
        let span = |start: usize, end: usize| json!({"field":"body","start":start,"end":end});
        // The first side has two acceptable places.
        let mut case = json!({"verdict":"contradiction","expected":[
            [[span(0, 5), span(20, 25)], [span(40, 45)]],
            [[span(60, 65)], [span(80, 85)]]
        ]});
        let run = |case: &Value, findings: &[Value]| {
            let findings: Vec<_> = findings
                .iter()
                .map(|spans| json!({ "spans": spans }))
                .collect();
            score(case, &json!(findings)).unwrap()
        };
        for (findings, marks, conflicts) in [
            (vec![], json!([]), json!(["missed", "missed"])),
            (
                vec![json!([span(4, 6), span(44, 50)])],
                json!(["correct"]),
                json!(["correct", "missed"]),
            ),
            // One side only, an unrelated extra place, and adjacent ranges that only touch.
            (
                vec![json!([span(0, 5), span(20, 25)])],
                json!(["wrong_place"]),
                json!(["wrong_place", "missed"]),
            ),
            (
                vec![json!([span(60, 65), span(80, 85), span(90, 95)])],
                json!(["wrong_place"]),
                json!(["missed", "wrong_place"]),
            ),
            (
                vec![json!([span(5, 9), span(45, 50)])],
                json!(["false"]),
                json!(["missed", "missed"]),
            ),
            // A later weaker finding does not undo a correct one, and a better one improves it.
            (
                vec![
                    json!([span(0, 5), span(40, 45)]),
                    json!([span(0, 5), span(30, 32)]),
                ],
                json!(["correct", "wrong_place"]),
                json!(["correct", "missed"]),
            ),
            (
                vec![
                    json!([span(60, 65), span(30, 32)]),
                    json!([span(60, 65), span(80, 85)]),
                ],
                json!(["wrong_place", "correct"]),
                json!(["missed", "correct"]),
            ),
        ] {
            assert_eq!(
                run(&case, &findings),
                json!({"marks":marks,"conflicts":conflicts})
            );
        }
        case["verdict"] = json!("ambiguous");
        assert_eq!(
            run(&case, &[json!([span(0, 5), span(40, 45)])]),
            json!({"marks":["unscored"],"conflicts":[]})
        );
        assert_eq!(expected_errors(&case), 0);
    }
}
