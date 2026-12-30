//! Bring a few similar passages close together without dropping any of the document.
//! Ranking is only for model attention. It cannot produce or veto a finding.
use super::Document;
use std::collections::HashSet;

const PASSAGES: usize = 180;
const PREVIEW: usize = 180;
const PAIRS: usize = 3;

#[derive(Default)]
struct Features {
    words: HashSet<String>,
    phrases: HashSet<(String, String)>,
    units: HashSet<String>,
    number: bool,
    name: bool,
}

fn stem(word: &str) -> String {
    word.chars()
        .take(4)
        .flat_map(char::to_lowercase)
        .filter(|&c| c != '\u{307}')
        .collect()
}

impl Features {
    fn of(s: &str) -> Self {
        let mut f = Self::default();
        let mut previous = String::new();
        let mut after_number = false;
        for (i, word) in s
            .split(|c: char| !c.is_alphanumeric())
            .filter(|s| !s.is_empty())
            .enumerate()
        {
            // Short prefixes catch shared roots even when the inflection changes.
            let stem = stem(word);
            let number = word.chars().all(char::is_numeric);
            if number && matches!(previous.as_str(), "saat" | "hour") {
                f.units.insert(previous.clone());
            }
            f.name |= i > 0 && word.starts_with(char::is_uppercase);
            f.number |= number;
            if stem.chars().count() >= 3 {
                if after_number {
                    f.units.insert(stem.clone());
                }
                if previous.chars().count() >= 3 {
                    f.phrases.insert((previous, stem.clone()));
                }
                if stem.chars().count() >= 4 {
                    f.words.insert(stem.clone());
                }
            }
            previous = stem;
            after_number = number;
        }
        f
    }

    fn overlap(&self, other: &Self, title: bool) -> usize {
        let words = self.words.intersection(&other.words).count();
        let units = self.units.intersection(&other.units).count();
        if words + units == 0 {
            return 0;
        }
        // A shared unit or a phrase is more selective than a single common word.
        2 * words
            + 6 * self.phrases.intersection(&other.phrases).count()
            + 10 * units
            + 2 * usize::from(title)
            + 2 * usize::from(self.number && other.number)
            + usize::from((self.number || self.name) && (other.number || other.name))
    }
}

pub(crate) fn sentences(body: &str) -> impl Iterator<Item = &str> {
    let mut start = 0;
    body.char_indices().filter_map(move |(i, c)| {
        let end = i + c.len_utf8();
        if end == body.len()
            || c == '\n'
            || (matches!(c, '.' | '?' | '!') && body[end..].starts_with(char::is_whitespace))
        {
            let sentence = body[start..end].trim();
            start = end;
            return (!sentence.is_empty()).then_some(sentence);
        }
        None
    })
}

pub(crate) fn index(document: &Document) -> Vec<[&str; 2]> {
    let passages: Vec<_> = document
        .title
        .as_deref()
        .into_iter()
        .chain(sentences(&document.body))
        .take(PASSAGES)
        .map(|s| {
            (
                &s[..s.char_indices().nth(PREVIEW).map_or(s.len(), |(i, _)| i)],
                Features::of(s),
            )
        })
        .collect();
    let mut top = Vec::with_capacity(PAIRS + 1);
    for (i, (left, a)) in passages.iter().enumerate() {
        for (right, b) in &passages[i + 1..] {
            let score = a.overlap(b, i == 0 && document.title.is_some());
            if score >= 6 {
                let pos = top.partition_point(|(v, _)| *v >= score);
                if pos < PAIRS {
                    top.insert(pos, (score, [*left, *right]));
                    top.truncate(PAIRS);
                }
            }
        }
    }
    top.into_iter().map(|(_, pair)| pair).collect()
}

// Keep only unambiguous integer/unit mentions. Skip ranges, clock times,
// grouped numbers and decimals rather than comparing fragments of values.
fn quantity(sentence: &str, single: bool) -> Option<(&str, String)> {
    let start = sentence.find(char::is_numeric)?;
    if !sentence[..start].ends_with(char::is_whitespace) && start != 0 {
        return None;
    }
    let tail = &sentence[start..];
    let end = tail.find(char::is_whitespace)?;
    let digits = &tail[..end];
    let rest = tail[end..].trim_start();
    if !digits.bytes().all(|b| b.is_ascii_digit()) || (single && rest.contains(char::is_numeric)) {
        return None;
    }
    let unit = stem(rest.split(|c: char| !c.is_alphabetic()).next()?);
    (unit.chars().count() >= 3).then_some((digits, unit))
}

/// Focus on different counts in the same units. Matching units alone do
/// not imply a conflict: the model compares groups and stages in context.
pub(super) fn count_checklist(document: &Document) -> Vec<[[&str; 2]; 2]> {
    let title = document.title.as_deref().unwrap_or_default();
    let Some((number, unit)) = quantity(title, true) else {
        return Vec::new();
    };
    sentences(&document.body)
        .filter_map(|sentence| {
            let (value, other) = quantity(sentence, true)?;
            (number != value && unit == other).then_some([[number, title], [value, sentence]])
        })
        .take(PAIRS)
        .collect()
}

/// A title can agree with the event in the body while another stage has
/// its own date or quantity. Supply the agreeing passage as context only.
pub(super) fn corroboration<'a>(
    pairs: &[[&'a str; 2]],
    title: &str,
    cited: &str,
) -> Option<&'a str> {
    let headline = quantity(title, true)?;
    let other = quantity(cited.trim(), true)?;
    if headline.1 != other.1 || headline.0 == other.0 {
        return None;
    }
    pairs.iter().find_map(|[left, right]| {
        (*left == title && quantity(right, false).as_ref() == Some(&headline)).then_some(*right)
    })
}

// A role followed by two capitalized words and a comma is a useful cue for
// comparing attributions. The model still has to decide if the role is unique.
fn attribution(sentence: &str) -> Option<(&str, &str)> {
    let (intro, _) = sentence.split_once(',')?;
    let (before, last) = intro.rsplit_once(' ')?;
    let (role, first) = before.rsplit_once(' ')?;
    (role.contains(' ')
        && [first, last]
            .iter()
            .all(|s| s.starts_with(char::is_uppercase) && s.chars().all(char::is_alphabetic)))
    .then_some((role, &intro[role.len() + 1..]))
}

pub(super) fn repeats_quantity(finding: &serde_json::Value) -> bool {
    let Some([left, right]) = finding["spans"].as_array().map(Vec::as_slice) else {
        return false;
    };
    let value = |span: &serde_json::Value| {
        span["text"]
            .as_str()
            .and_then(|s| quantity(s.trim(), true))
            .map(|(number, unit)| (number.to_owned(), unit))
    };
    matches!((value(left),value(right)), (Some(a),Some(b)) if a==b)
}

/// Each entry is two (verbatim value, source passage) pairs. Require shared
/// context beyond the unit. Two dates in the same month alone are weak evidence.
pub(super) fn checklist<'a>(pairs: &[[&'a str; 2]]) -> Vec<[[&'a str; 2]; 2]> {
    let mut seen = HashSet::new();
    pairs
        .iter()
        .copied()
        .filter_map(|[left, right]| {
            if let (Some((role, a)), Some((other, b))) = (attribution(left), attribution(right))
                && role == other
                && a != b
            {
                return seen
                    .insert((a.min(b), a.max(b), role.to_owned()))
                    .then_some([[a, left], [b, right]]);
            }
            let (a, unit) = quantity(left, true)?;
            let (b, other) = quantity(right, true)?;
            if unit != other || a == b {
                return None;
            }
            let shared = Features::of(left)
                .words
                .intersection(&Features::of(right).words)
                .any(|word| word != &unit);
            (shared && seen.insert((a.min(b), a.max(b), unit))).then_some([[a, left], [b, right]])
        })
        .collect()
}
