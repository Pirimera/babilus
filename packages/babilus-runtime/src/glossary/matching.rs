//! Find glossary terms in one text field without a model. Anything that could be a quotation,
//! a name or an inflected form never receives a replacement.
use super::Entry;
use std::{collections::HashMap, ops::Range};

/// Longer texts between an apostrophe and the next boundary are not a suffix.
const MAX_SUFFIX: usize = 12;

/// One comparable letter. `at..end` is its range in the submitted text in code points.
#[derive(Clone, Copy)]
struct Letter {
    /// Lower case in the glossary language, with a combining mark already applied.
    ch: char,
    upper: bool,
    at: usize,
    end: usize,
}

impl Letter {
    fn word(&self) -> bool {
        self.ch.is_alphanumeric() || self.ch == '_' || ('\u{300}'..='\u{36f}').contains(&self.ch)
    }
}

fn lower(c: char, turkish: bool) -> char {
    match c {
        'I' if turkish => 'ı',
        'İ' => 'i',
        _ => {
            let mut letters = c.to_lowercase();
            match (letters.next(), letters.next()) {
                (Some(one), None) => one,
                _ => c,
            }
        }
    }
}

fn upper(c: char, turkish: bool) -> String {
    if turkish && c == 'i' {
        "İ".into()
    } else {
        c.to_uppercase().collect()
    }
}

/// Letters that a text may also write as a base letter with a combining mark.
fn compose(base: char, mark: char) -> Option<char> {
    Some(match (base, mark) {
        ('c', '\u{327}') => 'ç',
        ('s', '\u{327}') => 'ş',
        ('g', '\u{306}') => 'ğ',
        ('o', '\u{308}') => 'ö',
        ('u', '\u{308}') => 'ü',
        ('i' | 'ı', '\u{307}') => 'i',
        ('a', '\u{302}') => 'â',
        ('i' | 'ı', '\u{302}') => 'î',
        ('u', '\u{302}') => 'û',
        _ => return None,
    })
}

fn letters(text: &str, turkish: bool) -> Vec<Letter> {
    let mut out: Vec<Letter> = Vec::with_capacity(text.len());
    for (at, raw) in text.chars().enumerate() {
        let ch = match lower(raw, turkish) {
            '\r' | '\u{2028}' | '\u{2029}' => '\n',
            space if space.is_whitespace() && space != '\n' => ' ',
            other => other,
        };
        if let Some(last) = out.last_mut() {
            // One blank stands for a run of blanks. A line break ends every phrase.
            let blank = matches!((last.ch, ch), (' ' | '\n', ' ' | '\n'));
            let joined = if blank {
                Some(if last.ch == '\n' { '\n' } else { ch })
            } else {
                compose(last.ch, ch)
            };
            if let Some(joined) = joined {
                last.ch = joined;
                last.end = at + 1;
                continue;
            }
        }
        out.push(Letter {
            ch,
            upper: raw.is_uppercase(),
            at,
            end: at + 1,
        });
    }
    out
}

/// The comparison form of a term. Two terms with the same key match the same text.
pub(super) fn key(text: &str, language: &str) -> String {
    letters(text, language == "tr")
        .iter()
        .map(|letter| letter.ch)
        .collect()
}

/// A term must begin and end inside a word, otherwise its boundaries are undefined.
pub(super) fn searchable(text: &str) -> bool {
    let found = letters(text, false);
    found.first().is_some_and(Letter::word)
        && found.last().is_some_and(Letter::word)
        && found.iter().all(|letter| letter.ch != '\n')
}

fn apostrophe(c: char) -> bool {
    matches!(c, '\'' | '’' | 'ʼ')
}

fn vowel(c: char) -> bool {
    "aâeıiîoöuûü".contains(c)
}

/// Inflectional endings in the order Turkish adds them. `A` is a or e, `I` one of ı, i, u and
/// ü, `D` d or t and `C` c or ç.
const ENDINGS: [&[&str]; 4] = [
    &["lAr"],
    &[
        "lArI", "ImIz", "mIz", "InIz", "nIz", "Im", "m", "In", "n", "sI", "I",
    ],
    &[
        "nDAn", "DAn", "nDA", "DA", "ylA", "lA", "nIn", "In", "yI", "nI", "I", "yA", "nA", "A",
        "CA",
    ],
    &["DIr", "ki"],
];

/// True when `word[at..]` is a chain of Turkish endings that follow vowel harmony. Unknown
/// endings stay unreported, because `kira` is not a form of `kir`.
fn inflected(word: &[char], at: usize, level: usize) -> bool {
    if at == word.len() {
        return true;
    }
    let last = word[..at].iter().rev().copied().find(|c| vowel(*c));
    let after_vowel = word[at - 1..at].iter().any(|c| vowel(*c));
    ENDINGS.iter().enumerate().skip(level).any(|(rank, group)| {
        group.iter().any(|ending| {
            let first = ending.chars().next().unwrap_or_default();
            let buffered = matches!(*ending, "m" | "n" | "mIz" | "nIz" | "sI")
                || (first == 'y' || first == 'n');
            if (matches!(first, 'A' | 'I') && after_vowel)
                || (buffered && !after_vowel)
                || (*ending == "lA" && after_vowel)
            {
                return false;
            }
            let mut previous = last;
            let mut end = at;
            for symbol in ending.chars() {
                let Some(&found) = word.get(end) else {
                    return false;
                };
                let fits = match (symbol, previous) {
                    ('A', Some(v)) => found == if "eiîöü".contains(v) { 'e' } else { 'a' },
                    ('A', None) => matches!(found, 'a' | 'e'),
                    ('I', Some(v)) => {
                        found
                            == match v {
                                'e' | 'i' | 'î' => 'i',
                                'o' | 'u' | 'û' => 'u',
                                'ö' | 'ü' => 'ü',
                                _ => 'ı',
                            }
                    }
                    ('I', None) => matches!(found, 'ı' | 'i' | 'u' | 'ü'),
                    ('D', _) => matches!(found, 'd' | 't'),
                    ('C', _) => matches!(found, 'c' | 'ç'),
                    (other, _) => found == other,
                };
                if !fits {
                    return false;
                }
                if vowel(found) {
                    previous = Some(found);
                }
                end += 1;
            }
            inflected(word, end, rank + 1)
        })
    })
}

/// What follows a term that ends before `end`.
enum Tail {
    Whole,
    /// The end of the word including its suffix.
    Inflected(usize),
    Other,
}

fn tail(text: &[Letter], start: usize, end: usize, turkish: bool) -> Tail {
    let run = |from: usize| from + text[from..].iter().take_while(|l| l.word()).count();
    let Some(next) = text.get(end) else {
        return Tail::Whole;
    };
    if next.word() {
        let stop = run(end);
        let word: Vec<char> = text[start..stop].iter().map(|l| l.ch).collect();
        let suffix = if turkish {
            inflected(&word, end - start, 0)
        } else {
            matches!(word[end - start..], ['s'] | ['e', 's'])
        };
        return if suffix {
            Tail::Inflected(stop)
        } else {
            Tail::Other
        };
    }
    let joined = text.get(end + 1).is_some_and(Letter::word);
    if apostrophe(next.ch) && joined {
        let stop = run(end + 1);
        return if stop - end <= MAX_SUFFIX + 1 {
            Tail::Inflected(stop)
        } else {
            Tail::Other
        };
    }
    if next.ch == '-' && joined {
        return Tail::Other;
    }
    Tail::Whole
}

/// Common words that a softened term would spell by chance, such as `kasaba` for `kasap`. Their
/// own endings are covered too, because the text gives no way to tell the two apart.
const OTHER_WORDS: [&str; 14] = [
    "araba",
    "aracı",
    "başladı",
    "denedi",
    "denge",
    "frengi",
    "kanada",
    "kapadı",
    "kasaba",
    "kulübe",
    "okudu",
    "talebe",
    "tanıdığı",
    "taşıdı",
];

/// False inside a word, a hyphenated compound, a mention or a tag.
fn begins(text: &[Letter], at: usize) -> bool {
    let Some(before) = at.checked_sub(1).map(|i| text[i]) else {
        return true;
    };
    let joined = at >= 2 && text[at - 2].word();
    !before.word()
        && !matches!(before.ch, '@' | '#')
        && !(joined && (before.ch == '-' || apostrophe(before.ch)))
}

#[derive(Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
enum Zone {
    Open,
    /// Possibly a quotation. A match is shown for review only.
    Unclear,
    Protected,
}

fn raise(zones: &mut [Zone], range: Range<usize>, zone: Zone) {
    for item in &mut zones[range] {
        *item = zone.max(*item);
    }
}

/// Addresses, mentions, tags and file paths. `word` is one blank-separated run.
fn address(word: &[Letter]) -> bool {
    let text: String = word.iter().map(|l| l.ch).collect();
    let bare = text.trim_start_matches(|c: char| !c.is_alphanumeric() && !"@#/\\".contains(c));
    let domain = word.iter().enumerate().skip(1).any(|(i, dot)| {
        let rest = &word[i + 1..];
        let label = rest.iter().take_while(|l| l.ch.is_alphanumeric()).count();
        // "geldi.Sonra" is a missing blank. A domain or a file name continues in lower case.
        dot.ch == '.'
            && word[i - 1].word()
            && label >= 2
            && rest[..label]
                .iter()
                .all(|l| l.ch.is_ascii_alphabetic() && !l.upper)
    });
    text.contains("://")
        || text.contains('@')
        || text.contains('\\')
        || bare.starts_with("www.")
        || bare.starts_with(['#', '/'])
        || text.matches('/').count() > 1
        || domain
}

fn protect(text: &[Letter]) -> Vec<Zone> {
    let mut zones = vec![Zone::Open; text.len()];
    let word = |i: usize| text.get(i).is_some_and(Letter::word);
    let blank = |i: usize| text.get(i).is_none_or(|l| matches!(l.ch, ' ' | '\n'));

    // Directional marks. An unmatched one leaves the rest, or the start, of the text unclear.
    let mut open: Vec<(usize, &str)> = Vec::new();
    let mut line = 0;
    for (i, letter) in text.iter().enumerate() {
        if letter.ch == '\n' {
            line = i + 1;
        }
        if let Some(depth) = open
            .iter()
            .rposition(|(_, closing)| closing.contains(letter.ch))
        {
            raise(&mut zones, open[depth].0..i + 1, Zone::Protected);
            open.truncate(depth);
            continue;
        }
        match letter.ch {
            '“' => open.push((i, "”")),
            '„' => open.push((i, "“”")),
            '«' => open.push((i, "»")),
            '‹' => open.push((i, "›")),
            '”' | '»' | '›' => raise(&mut zones, line..i + 1, Zone::Unclear),
            _ => {}
        }
    }
    for (start, _) in open {
        raise(&mut zones, start..text.len(), Zone::Unclear);
    }

    // Straight marks have no direction. An odd number in a paragraph can also mean that the
    // quotation continues in the next one.
    let mut continued = false;
    let mut start = 0;
    for paragraph in text.split(|l| l.ch == '\n') {
        let range = start..start + paragraph.len();
        start = range.end + 1;
        let marks: Vec<usize> = range.clone().filter(|i| text[*i].ch == '"').collect();
        if continued || marks.len() % 2 == 1 {
            raise(&mut zones, range.clone(), Zone::Unclear);
        } else {
            for pair in marks.chunks(2) {
                raise(&mut zones, pair[0]..pair[1] + 1, Zone::Protected);
            }
        }
        continued ^= marks.len() % 2 == 1;

        // Direct speech may start with a dash instead of a quotation mark.
        if paragraph
            .iter()
            .find(|l| l.ch != ' ')
            .is_some_and(|l| matches!(l.ch, '—' | '–'))
        {
            raise(&mut zones, range.clone(), Zone::Unclear);
        }

        // Single marks are also apostrophes, so both ends must stand outside a word.
        let mut i = range.start;
        while i < range.end {
            let closing = match text[i].ch {
                '‘' | '’' => '’',
                '\'' => '\'',
                '`' => '`',
                _ => {
                    i += 1;
                    continue;
                }
            };
            if (i > 0 && word(i - 1)) || blank(i + 1) {
                i += 1;
                continue;
            }
            let end = (i + 1..range.end)
                .find(|&j| text[j].ch == closing && !blank(j - 1) && !word(j + 1));
            if let Some(end) = end {
                raise(&mut zones, i..end + 1, Zone::Protected);
                i = end;
            } else if text[i].ch == '‘' {
                raise(&mut zones, i..range.end, Zone::Unclear);
            }
            i += 1;
        }
    }

    let mut start = 0;
    for run in text.split(|l| matches!(l.ch, ' ' | '\n')) {
        if address(run) {
            raise(&mut zones, start..start + run.len(), Zone::Protected);
        }
        start += run.len() + 1;
    }
    zones
}

struct Term {
    entry: usize,
    letters: Vec<Letter>,
}

impl Term {
    fn new(entry: usize, text: &str, turkish: bool) -> Self {
        Self {
            entry,
            letters: letters(text, turkish),
        }
    }

    fn at(&self, text: &[Letter], at: usize, exact_case: bool) -> bool {
        text.get(at..at + self.letters.len()).is_some_and(|found| {
            found
                .iter()
                .zip(&self.letters)
                .all(|(a, b)| a.ch == b.ch && (!exact_case || a.upper == b.upper))
        })
    }

    /// The last consonant as it is written before a vowel. Words of one syllable mostly keep
    /// theirs (`at` and `adı` are two words), so only `nk` counts there.
    fn softened(&self) -> Option<char> {
        let size = self.letters.len();
        let last = self.letters.last()?.ch;
        let before = self.letters[size.checked_sub(2)?].ch;
        let syllables = self
            .letters
            .iter()
            .rev()
            .take_while(|l| l.word())
            .filter(|l| vowel(l.ch))
            .count();
        match (last, before) {
            ('k', 'n') if syllables > 0 => Some('g'),
            _ if syllables < 2 => None,
            ('k', v) if vowel(v) => Some('ğ'),
            ('p', _) => Some('b'),
            ('ç', _) => Some('c'),
            ('t', _) => Some('d'),
            _ => None,
        }
    }

    /// The end of the word when the text has this term with a softened consonant and a Turkish
    /// ending, as in `kitabı` for `kitap`.
    fn softened_end(&self, text: &[Letter], at: usize, exact_case: bool) -> Option<usize> {
        let end = at + self.letters.len();
        let soft = self.softened()?;
        let same = text
            .get(at..end)?
            .iter()
            .zip(&self.letters)
            .enumerate()
            .all(|(i, (found, own))| {
                let ch = if at + i + 1 == end { soft } else { own.ch };
                found.ch == ch && (!exact_case || found.upper == own.upper)
            });
        if !same || !text.get(end).is_some_and(|next| vowel(next.ch)) {
            return None;
        }
        let stop = end + text[end..].iter().take_while(|l| l.word()).count();
        // A name keeps its last consonant before an apostrophe, so this is another word.
        if text
            .get(stop)
            .is_some_and(|l| apostrophe(l.ch) || l.ch == '-')
            && text.get(stop + 1).is_some_and(Letter::word)
        {
            return None;
        }
        let phrase: Vec<char> = text[at..stop].iter().map(|l| l.ch).collect();
        let start = text[at..stop]
            .iter()
            .rposition(|l| !l.word())
            .map_or(0, |i| i + 1);
        let word: String = phrase[start..].iter().collect();
        (!OTHER_WORDS.iter().any(|other| word.starts_with(other))
            && inflected(&phrase, end - at, 0))
        .then_some(stop)
    }

    /// The matched stem and the end of the word, if the text has this term here in any form.
    fn occurs(
        &self,
        text: &[Letter],
        at: usize,
        exact_case: bool,
        turkish: bool,
    ) -> Option<(usize, usize)> {
        let stem = self.letters.len();
        if self.at(text, at, exact_case) {
            return match tail(text, at, at + stem, turkish) {
                Tail::Whole => Some((stem, at + stem)),
                Tail::Inflected(end) => Some((stem, end)),
                Tail::Other => None,
            };
        }
        if !turkish {
            return None;
        }
        // One letter differs, so a term that is written exactly like the text ranks higher.
        self.softened_end(text, at, exact_case)
            .map(|end| (stem - 1, end))
    }
}

/// Terms by first letter, so each word start looks at a few of them.
type Index = HashMap<char, Vec<Term>>;

fn index<'a>(terms: impl Iterator<Item = (usize, &'a String)>, turkish: bool) -> Index {
    let mut out = Index::new();
    for (entry, text) in terms {
        let term = Term::new(entry, text, turkish);
        if let Some(first) = term.letters.first() {
            out.entry(first.ch).or_default().push(term);
        }
    }
    out
}

/// True when the text already uses the preferred form around this match, as in
/// "internet sitesi" for the unwanted "site".
fn preferred_here(text: &[Letter], preferred: &Term, found: &Range<usize>, turkish: bool) -> bool {
    let size = preferred.letters.len();
    (found.end.saturating_sub(size + MAX_SUFFIX)..=found.start).any(|start| {
        begins(text, start)
            && preferred
                .occurs(text, start, false, turkish)
                .is_some_and(|(_, end)| found.end <= end)
    })
}

fn sentence_start(text: &[Letter], at: usize) -> bool {
    let before = text[..at]
        .iter()
        .rposition(|l| !matches!(l.ch, ' ' | '(' | '[' | '*' | '•' | '-' | '–' | '—'));
    let Some(i) = before else {
        return true;
    };
    match text[i].ch {
        '\n' | '!' | '?' | '…' | ':' => true,
        '.' => {
            // "Prof." and "12." do not end a sentence.
            let size = text[..i].iter().rev().take_while(|l| l.word()).count();
            let word = &text[i - size..i];
            !word.iter().all(|l| l.ch.is_numeric())
                && !(size <= 4 && word.first().is_some_and(|l| l.upper))
        }
        _ => false,
    }
}

pub(crate) struct Hit {
    pub entry: usize,
    pub start: usize,
    pub end: usize,
    /// The preferred form in the case of the text, or the reason why an editor must decide.
    pub action: Result<String, &'static str>,
}

struct Candidate {
    entry: usize,
    range: Range<usize>,
    stem: usize,
    listed: bool,
    clash: bool,
}

fn decide(
    text: &[Letter],
    zones: &[Zone],
    found: &Candidate,
    entry: &Entry,
    turkish: bool,
) -> Result<String, &'static str> {
    if zones[found.range.clone()].contains(&Zone::Unclear) {
        return Err("possible_quotation");
    }
    if found.clash {
        return Err("overlapping_terms");
    }
    if found.range.len() > found.stem {
        return Err("inflected_form");
    }
    let letters = &text[found.range.clone()];
    if found.listed || letters.iter().all(|l| !l.upper) {
        return Ok(entry.preferred.clone());
    }
    let next = text[found.range.end..].iter().find(|l| l.ch != ' ');
    if letters[1..].iter().any(|l| l.upper)
        || !sentence_start(text, found.range.start)
        || next.is_some_and(|l| l.upper)
    {
        return Err("possible_name");
    }
    let mut rest = entry.preferred.chars();
    let first = rest
        .next()
        .map(|c| upper(c, turkish && !c.is_uppercase()))
        .unwrap_or_default();
    Ok(first + rest.as_str())
}

/// Every occurrence in text order. The longest term wins where terms overlap.
pub(crate) fn find(source: &str, entries: &[Entry], language: &str) -> Vec<Hit> {
    let turkish = language == "tr";
    let text = letters(source, turkish);
    let mut zones = protect(&text);
    let each = |list: fn(&Entry) -> &Vec<String>| {
        entries
            .iter()
            .enumerate()
            .flat_map(move |(i, entry)| list(entry).iter().map(move |text| (i, text)))
    };
    let starts: Vec<usize> = (0..text.len())
        .filter(|&i| text[i].word() && begins(&text, i))
        .collect();

    let exceptions = index(each(|entry| &entry.exceptions), turkish);
    for &at in &starts {
        for term in exceptions.get(&text[at].ch).into_iter().flatten() {
            if let Some((_, end)) = term.occurs(&text, at, true, turkish) {
                raise(&mut zones, at..end, Zone::Protected);
            }
        }
    }

    let variants = index(each(|entry| &entry.variants), turkish);
    let preferred: Vec<Term> = entries
        .iter()
        .enumerate()
        .map(|(i, entry)| Term::new(i, &entry.preferred, turkish))
        .collect();
    let mut candidates = Vec::new();
    for &at in &starts {
        for term in variants.get(&text[at].ch).into_iter().flatten() {
            let Some((stem, end)) = term.occurs(&text, at, false, turkish) else {
                continue;
            };
            let range = at..end;
            if zones[range.clone()].contains(&Zone::Protected)
                || preferred_here(&text, &preferred[term.entry], &range, turkish)
            {
                continue;
            }
            candidates.push(Candidate {
                entry: term.entry,
                listed: term.at(&text, at, true),
                range,
                stem,
                clash: false,
            });
        }
    }

    candidates.sort_by_key(|c| {
        (
            std::cmp::Reverse((c.range.len(), c.stem)),
            c.range.start,
            c.entry,
        )
    });
    let mut owner: Vec<Option<usize>> = vec![None; text.len()];
    let mut taken: Vec<Candidate> = Vec::new();
    for mut candidate in candidates {
        let rank = (candidate.range.len(), candidate.stem);
        let mut others: Vec<usize> = owner[candidate.range.clone()]
            .iter()
            .flatten()
            .copied()
            .collect();
        others.dedup();
        if others
            .iter()
            .any(|&i| (taken[i].range.len(), taken[i].stem) != rank)
        {
            continue;
        }
        for i in others {
            // Two equally long terms share a word. Choosing one would be a guess.
            taken[i].clash = true;
            candidate.clash = true;
        }
        for slot in &mut owner[candidate.range.clone()] {
            *slot = Some(taken.len());
        }
        taken.push(candidate);
    }
    taken.sort_by_key(|c| (c.range.start, c.range.end));
    taken
        .iter()
        .map(|found| Hit {
            entry: found.entry,
            start: text[found.range.start].at,
            end: text[found.range.end - 1].end,
            action: decide(&text, &zones, found, &entries[found.entry], turkish),
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn entry(id: &str, variants: &[&str], preferred: &str, exceptions: &[&str]) -> Entry {
        let list = |items: &[&str]| items.iter().map(|s| (*s).to_owned()).collect();
        Entry {
            id: id.into(),
            variants: list(variants),
            preferred: preferred.into(),
            reason: "Örnek gerekçe.".into(),
            exceptions: list(exceptions),
        }
    }

    /// Matched text and either `=replacement` or `?reason`.
    fn run(source: &str, entries: &[Entry]) -> Vec<String> {
        let chars: Vec<char> = source.chars().collect();
        find(source, entries, "tr")
            .into_iter()
            .map(|hit| {
                let text: String = chars[hit.start..hit.end].iter().collect();
                match hit.action {
                    Ok(new) => format!("{text}={new}"),
                    Err(why) => format!("{text}?{why}"),
                }
            })
            .collect()
    }

    fn link() -> Vec<Entry> {
        vec![entry("T01", &["link"], "bağlantı", &["Link Teknoloji AŞ"])]
    }

    #[test]
    fn positions_point_at_the_submitted_text() {
        let body = "Zirve 13 Mayıs’ta başlayacak. Katılım için link paylaşıldı.";
        let hits = find(body, &link(), "tr");
        assert_eq!((hits[0].start, hits[0].end, hits.len()), (43, 47, 1));
        // An emoji sequence, a combining mark and line breaks before the term.
        let body = "👩‍🏫 Cafe\u{301} İğdır\r\n\r\nYeni link ve link.";
        assert_eq!(run(body, &link()), ["link=bağlantı", "link=bağlantı"]);
        // The text decomposes a letter that the glossary writes as one.
        let entries = [entry("T02", &["çağrı"], "davet", &[])];
        let body = "Bir c\u{327}ag\u{306}rı var.";
        assert_eq!(run(body, &entries), ["c\u{327}ag\u{306}rı=davet"]);
        assert!(run("Bir çag\u{301}rı var.", &entries).is_empty());
    }

    #[test]
    fn turkish_case_pairs_stay_apart() {
        let entries = [
            entry("T01", &["link"], "bağlantı", &[]),
            entry("T02", &["ısı"], "sıcaklık", &[]),
            entry("T03", &["mail"], "ileti", &[]),
        ];
        assert_eq!(run("LİNK", &entries), ["LİNK?possible_name"]);
        // Capital I belongs to ı, so this is the word "lınk".
        assert!(run("LINK", &entries).is_empty());
        assert_eq!(run("Isı arttı.", &entries), ["Isı=Sıcaklık"]);
        assert!(run("İsi arttı.", &entries).is_empty());
        assert_eq!(run("Mail geldi.", &entries), ["Mail=İleti"]);
        // The combined form that other software produces for a lower case İ.
        assert_eq!(run("li\u{307}nk", &entries), ["li\u{307}nk=bağlantı"]);
        let english = [entry("E1", &["click"], "select", &[])];
        assert_eq!(find("CLICK", &english, "en").len(), 1);
    }

    #[test]
    fn only_whole_words_count() {
        for text in [
            "linkage",
            "blink",
            "link2",
            "link_adı",
            "e-link",
            "link-tasarım",
            "@link",
            "#link",
            "Ali'link",
            "linkli",
        ] {
            assert!(run(text, &link()).is_empty(), "{text}");
        }
        assert_eq!(run("(link)", &link()), ["link=bağlantı"]);
        assert_eq!(run("link, link; link.", &link()).len(), 3);
        assert!(run("Katılım için bağlantı paylaşıldı.", &link()).is_empty());
    }

    #[test]
    fn inflected_forms_get_no_replacement() {
        for text in [
            "linki",
            "linkini",
            "linkler",
            "linklerden",
            "linkimizde",
            "linkteki",
            "link'i",
            "link’ler",
            "linkinin",
        ] {
            assert_eq!(
                run(text, &link()),
                [format!("{text}?inflected_form")],
                "{text}"
            );
        }
        // Vowel harmony separates another word from an ending.
        let entries = [entry("T01", &["kir"], "leke", &[])];
        assert!(run("kira kirpi kirli", &entries).is_empty());
        assert_eq!(run("kiri", &entries), ["kiri?inflected_form"]);
        // An editor can list the inflected form with its own target.
        let entries = [
            entry("T01", &["link"], "bağlantı", &[]),
            entry("T02", &["linki"], "bağlantıyı", &[]),
        ];
        assert_eq!(
            run("linki ve linke", &entries),
            ["linki=bağlantıyı", "linke?inflected_form"]
        );
    }

    #[test]
    fn softened_consonants_are_shown_for_review() {
        let one = |term: &str, text: &str| run(text, &[entry("T01", &[term], "karşılık", &[])]);
        for (term, forms) in [
            (
                "kitap",
                "kitabı kitaba kitabın kitabını kitabımızda Kitabı KİTABI",
            ),
            ("ağaç", "ağacı ağaca ağacın ağacından"),
            ("renk", "rengi renge rengin renginde"),
            ("kanat", "kanadı kanadın kanadından"),
            ("çocuk", "çocuğu çocuğa çocuğunun"),
            ("ana renk", "rengi"),
        ] {
            for form in forms.split(" ") {
                let text = if term == "ana renk" {
                    format!("ana {form}")
                } else {
                    form.into()
                };
                assert_eq!(
                    one(term, &text),
                    [format!("{text}?inflected_form")],
                    "{term}"
                );
            }
        }
        // The hard form before a vowel, as in "sepeti", is still found.
        assert_eq!(one("sepet", "sepeti"), ["sepeti?inflected_form"]);
        for (term, text) in [
            // Not before a vowel, not an ending, or against vowel harmony.
            (
                "kitap",
                "kitab kitabdan kitablar kitabe kitabi kitabevi kitabımsı",
            ),
            ("renk", "reng renga rengarenk"),
            ("çocuk", "çocuğumsu çocuğ"),
            // Inside a longer word or before an apostrophe.
            ("kitap", "elkitabı el-kitabı kitabı-link Kitabı’nın #kitabı"),
            // One syllable: ad, kad, od, ac and eğ are other words.
            ("at", "adı ada adın"),
            ("kat", "kadı kadın"),
            ("ot", "odu oda"),
            ("saç", "sacı"),
            ("ek", "eği"),
            ("link", "ling lingi’den"),
            // A k after another consonant never softens.
            ("ahenk park", "ahenk parğı"),
            // Another common word has the same letters.
            ("kanat", "Kanada kanada Kanada’nın"),
            ("arap", "araba arabada"),
            ("araç", "aracı aracının"),
            ("kasap", "kasaba kasabada"),
            ("talep", "talebe"),
            ("kulüp", "kulübe"),
            ("denk", "denge"),
            ("taşıt", "taşıdı"),
        ] {
            assert!(one(term, text).is_empty(), "{term}: {:?}", one(term, text));
        }
        // The exact spelling of another entry wins, and so does an entry for the form.
        let entries = [
            entry("T01", &["kitap"], "eser", &[]),
            entry("T02", &["kitab"], "eser", &[]),
            entry("T03", &["ağaç", "ağac"], "bitki", &[]),
            entry("T04", &["rengi"], "tonu", &[]),
            entry("T05", &["renk"], "ton", &[]),
        ];
        let hits = find("kitabı ağacı rengi", &entries, "tr");
        let found: Vec<_> = hits.iter().map(|h| (h.entry, h.action.is_ok())).collect();
        assert_eq!(found, [(1, false), (2, false), (3, true)]);
        // Exceptions, quotations and the preferred form cover the softened form as well.
        let entries = [entry("T01", &["kitap"], "başvuru kitap", &["Mavi Kitap"])];
        for text in ["Mavi Kitabı açtı", "“kitabı” dedi", "başvuru kitabı"] {
            assert!(run(text, &entries).is_empty(), "{text}");
        }
        assert_eq!(run("“kitabı aldı", &entries), ["kitabı?possible_quotation"]);
        // The rule is Turkish.
        let english = [entry("E1", &["ticket"], "pass", &[])];
        assert!(find("tickedi", &english, "en").is_empty());
    }

    #[test]
    fn quotations_and_addresses_stay_as_they_are() {
        for text in [
            "“Katılım için link gönderdik” dedi.",
            "\"link\" dedi.",
            "«link» ve „link“ ve ‘link’ ve 'link' ve `link`",
            "“Yeni “link” hazır” dedi.",
            "“Birinci link\nikinci link” dedi.",
            "https://example.test/link ve www.example.test/link'i",
            "link@example.test",
            "link.example.test",
            "/yol/link",
        ] {
            assert!(run(text, &link()).is_empty(), "{text}");
        }
        let body = "“Katılım için link’i gönderdik” diyen yetkili, kayıt için link paylaştı.";
        let hits = find(body, &link(), "tr");
        assert_eq!(hits.len(), 1);
        assert!(hits[0].start > 40 && hits[0].action.is_ok());
        // An unclear quotation is shown, but never with a replacement.
        for text in [
            "“link gönderdik dedi.",
            "link gönderdik” dedi.",
            "\"link gönderdik dedi.",
            "\"Birinci satır\nlink\nson satır\" dedi.",
            "— link gönderdik.",
            "‘link gönderdik dedi.",
        ] {
            assert_eq!(run(text, &link()), ["link?possible_quotation"], "{text}");
        }
        assert_eq!(
            run("Ali'nin link'i ve link", &link()),
            ["link'i?inflected_form", "link=bağlantı"]
        );
    }

    #[test]
    fn names_are_never_changed() {
        for text in [
            "Link Teknoloji AŞ büyüdü.",
            "Dün Link Teknoloji AŞ’nin link sayfası",
        ] {
            assert!(
                run(text, &link()).iter().all(|hit| hit == "link=bağlantı"),
                "{text}"
            );
        }
        for text in [
            "Dün Link şirketi açıldı.",
            "Link Holding büyüdü.",
            "Prof. Link konuştu.",
            "LİNK geldi.",
        ] {
            let hits = run(text, &link());
            assert_eq!(hits.len(), 1, "{text}");
            assert!(hits[0].ends_with("?possible_name"), "{hits:?}");
        }
        assert_eq!(run("Bitti. Link paylaşıldı.", &link()), ["Link=Bağlantı"]);
        // A listed capital is part of the rule.
        let entries = [entry("T01", &["Web Sitesi"], "site", &[])];
        assert_eq!(
            run("Yeni Web Sitesi açıldı.", &entries),
            ["Web Sitesi=site"]
        );
    }

    #[test]
    fn the_longest_term_wins_and_ties_need_an_editor() {
        let entries = [
            entry("T01", &["site"], "internet sitesi", &[]),
            entry("T02", &["web site"], "ağ sayfası", &[]),
            entry("T03", &["site adresi"], "sayfa adresi", &[]),
        ];
        assert_eq!(run("web  site", &entries), ["web  site=ağ sayfası"]);
        assert_eq!(
            run("web site adresi", &entries),
            ["site adresi=sayfa adresi"]
        );
        assert!(run("internet sitesi, internet sitesinde", &entries).is_empty());
        assert_eq!(run("site", &entries), ["site=internet sitesi"]);
        // A phrase does not cross a line.
        assert_eq!(run("web\nsite", &entries), ["site=internet sitesi"]);
        let entries = [
            entry("T01", &["ana alan"], "merkez", &[]),
            entry("T02", &["alan adı"], "etiket", &[]),
        ];
        assert_eq!(
            run("ana alan adı", &entries),
            ["ana alan?overlapping_terms", "alan adı?overlapping_terms"]
        );
    }

    #[test]
    fn odd_input_does_not_panic() {
        for text in [
            "",
            " ",
            "'",
            "\"",
            "’",
            "“",
            ".",
            "-",
            "link'",
            "'link",
            "\u{301}link",
            "\n\n",
            "link-",
            "-link",
            "@",
            "a.b",
            "://",
        ] {
            find(text, &link(), "tr");
        }
    }
}
