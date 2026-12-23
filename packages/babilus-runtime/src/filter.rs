//! Incremental counterpart of babilus_shared.text_sanitize. Only marker fragments,
//! a short preamble probe and up to sixteen closing markers survive between reads.

const FENCE: &str = "```";
const TAGS: [(&str, &str); 8] = [
    ("<think>", "</think>"),
    ("<thinking>", "</thinking>"),
    ("<redacted_thinking>", "</redacted_thinking>"),
    ("```think", FENCE),
    ("```reasoning", FENCE),
    ("</think>", ""),
    ("</thinking>", ""),
    ("</redacted_thinking>", ""),
];
const META: &[&str] = &[
    "okay, let's see",
    "okay, lets see",
    "okay let's see",
    "okay lets see",
    "the user is asking",
    "the user wants",
    "the user asked",
    "the user said",
    "i need to provide",
    "i need to check",
    "i need to find",
    "i need to look",
    "i need to verify",
    "i need to get",
    "i should check",
    "i should look",
    "i should find",
    "i should provide",
    "i should verify",
    "let me check",
    "let me look",
    "let me find",
    "let me think",
    "let me see",
    "let me rewrite",
];
const EXTRA: &[&str] = &[
    "okay",
    "let me",
    "i need to",
    "the user",
    "i'll",
    "i will",
    "hmm",
    "wait",
    "looking at",
];

#[derive(Default)]
pub struct Filter {
    closing: Vec<&'static str>,
    partial: String,
    probe: String,
    after: bool,
    skip_line: bool,
    started: bool,
    blocked: bool,
}

impl Filter {
    fn preambles(&self) -> impl Iterator<Item = &'static str> {
        META.iter()
            .chain(if self.after { EXTRA } else { &[] })
            .copied()
    }

    fn visible(&mut self, text: &str, out: &mut String) {
        if self.started {
            out.push_str(text);
            return;
        }
        for (i, c) in text.char_indices() {
            if self.skip_line {
                self.skip_line = c != '\n';
                continue;
            }
            if self.after && self.probe.is_empty() && matches!(c, '\n' | '\r') {
                continue;
            }
            if !(c.is_alphanumeric() || c == '_') {
                let prefix = self.probe.trim_start().to_lowercase();
                if self.preambles().any(|phrase| phrase == prefix) {
                    self.probe.clear();
                    self.after = true;
                    self.skip_line = c != '\n';
                    continue;
                }
            }
            self.probe.push(c);
            let candidate = self.probe.trim_start().to_lowercase();
            if self.probe.chars().count() < 64
                && self
                    .preambles()
                    .any(|phrase| phrase.starts_with(&candidate))
            {
                continue;
            }
            self.started = true;
            out.push_str(&self.probe);
            out.push_str(&text[i + c.len_utf8()..]);
            self.probe.clear();
            break;
        }
    }

    fn flush(&mut self, out: &mut String) {
        let prefix = self.probe.trim_start().to_lowercase();
        if !prefix.is_empty() && !self.preambles().any(|phrase| phrase == prefix) {
            out.push_str(&self.probe);
            self.started = true;
        }
        self.probe.clear();
    }

    pub fn feed(&mut self, chunk: &str) -> String {
        if self.blocked {
            return String::new();
        }
        let mut text = std::mem::take(&mut self.partial);
        text.push_str(chunk);
        let mut out = String::new();
        let mut offset = 0;
        for (i, _) in text.match_indices(['<', '`']) {
            if i < offset {
                continue;
            }
            // Marker names are ASCII, but input and chunk boundaries can be multilingual.
            let tail = &text[i..];
            let sample = tail
                .chars()
                .take(21)
                .collect::<String>()
                .to_ascii_lowercase();
            let fenced = self.closing.last() == Some(&FENCE);
            let (tag, end) = if fenced && sample.starts_with(FENCE) {
                (FENCE, "")
            } else if TAGS
                .iter()
                .any(|(tag, _)| tag.len() > sample.len() && tag.starts_with(&sample))
            {
                self.partial = tail.to_owned();
                break;
            } else if let Some(&(tag, end)) = TAGS.iter().find(|(tag, _)| sample.starts_with(tag))
                && !fenced
            {
                (tag, end)
            } else {
                continue;
            };
            if self.closing.is_empty() {
                self.visible(&text[offset..i], &mut out);
                self.flush(&mut out);
                self.after = true;
                self.skip_line = false;
            }
            if !end.is_empty() {
                if self.closing.len() >= 16 {
                    self.blocked = true;
                    return out;
                }
                self.closing.push(end);
            } else if self.closing.last() == Some(&tag) {
                self.closing.pop();
            }
            offset = i + tag.len();
        }
        if self.closing.is_empty() {
            self.visible(&text[offset..text.len() - self.partial.len()], &mut out);
        }
        out
    }

    pub fn finish(&mut self) -> String {
        if self.blocked || !self.closing.is_empty() {
            return String::new();
        }
        let rest = std::mem::take(&mut self.partial);
        let mut out = String::new();
        self.visible(&rest, &mut out);
        self.flush(&mut out);
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn arbitrary_boundaries_never_emit_hidden_text() {
        for (raw, expected) in [
            (
                "<ThInk>private<thinking>inner</thinking>private</THINK>\nTürkçe مرحبا",
                "Türkçe مرحبا",
            ),
            ("```reasoning\nprivate\n```\nvisible", "visible"),
            (
                "<redacted_thinking>private</redacted_thinking>visible",
                "visible",
            ),
            ("visible<think>private", "visible"),
            (
                "Let me check the details.\nI will investigate.\nhello",
                "hello",
            ),
            ("```rust\nok\n```", "```rust\nok\n```"),
        ] {
            for (idx, _) in raw.char_indices() {
                let mut filter = Filter::default();
                let answer =
                    filter.feed(&raw[..idx]) + &filter.feed(&raw[idx..]) + &filter.finish();
                assert_eq!(answer, expected, "split at {idx}");
            }
        }
    }

    #[test]
    fn nesting_limit_fails_closed() {
        let mut filter = Filter::default();
        assert_eq!(filter.feed(&"<think>".repeat(17)), "");
        assert_eq!(filter.feed(&("</think>".repeat(17) + "after")), "");
        assert_eq!(filter.finish(), "");
    }

    #[test]
    fn buffered_and_streamed_content_agree_at_every_unicode_boundary() {
        for (raw, expected) in [
            (
                "    if valid:\r\n        run()\r\n\r\n    finish()\r\n",
                "    if valid:\r\n        run()\r\n\r\n    finish()\r\n",
            ),
            (
                "```python\ndef f(x):\n    if x:\n        return 1\n\n    return 2\n```",
                "```python\ndef f(x):\n    if x:\n        return 1\n\n    return 2\n```",
            ),
            ("a < b <th a >>> # ``test``", "a < b <th a >>> # ``test``"),
            (
                "The user interface is ready.",
                "The user interface is ready.",
            ),
            ("I need to checklists", "I need to checklists"),
            (
                "<ThInK>secret</think>\n\n    first\n\n    last",
                "    first\n\n    last",
            ),
            ("Before <thiNK>hidden</think>after", "Before after"),
            ("Before</think> after", "Before after"),
            ("<thinking>x</thinking><think>y</think>Yanıt", "Yanıt"),
            (
                "<redacted_thinking>x</redacted_thinking>\nOkay, rewrite.\n\nAnswer",
                "Answer",
            ),
            ("<think>A<thinking>B</thinking>C</think>Answer", "Answer"),
            ("```reasoning\nhidden\n```\nDone", "Done"),
            ("```thinking\nhidden\n```\nDone", "Done"),
            ("```think\nhidden\n```\nDone", "Done"),
            (
                "Okay, let's see.\nI should check this.\n\n    Answer",
                "    Answer",
            ),
            ("Answer<think>hidden\n\nstill hidden", "Answer"),
            ("<thinking>hidden</think>still hidden", ""),
            ("```reasoning\nhidden", ""),
            ("<think>\nplan\n</think>\n\nMerhaba dünya", "Merhaba dünya"),
            (
                "<redacted_thinking>\ninternal\n</redacted_thinking>\n\nFinal answer",
                "Final answer",
            ),
            ("<redacted_thinking>\nunfinished\n\nhidden", ""),
            ("Sadece metin", "Sadece metin"),
            (
                "First, the article discusses the merger.",
                "First, the article discusses the merger.",
            ),
            (
                "Summarize the following text.",
                "Summarize the following text.",
            ),
            (
                "<redacted_thinking>internal</redacted_thinking>\nOkay, let me rewrite this.\n\nFinal answer",
                "Final answer",
            ),
            (
                "Okay, let's see. The user is asking about Super Lig.\nI should check the fixtures.\nBugün maç yok.",
                "Bugün maç yok.",
            ),
        ] {
            let mut single = Filter::default();
            let mut chars = String::new();
            for (idx, c) in raw.char_indices() {
                let mut split = Filter::default();
                let answer = split.feed(&raw[..idx]) + &split.feed(&raw[idx..]) + &split.finish();
                assert_eq!(answer, expected, "input {raw:?} at {idx}");
                chars.push_str(&single.feed(&c.to_string()));
            }
            assert_eq!(chars + &single.finish(), expected, "input {raw:?}");
        }
    }

    #[test]
    fn stream_releases_visible_content_and_discards_long_hidden_sections() {
        let mut f = Filter::default();
        assert_eq!(f.feed("Merhaba <thi"), "Merhaba ");
        assert_eq!(f.feed("nk>private</th"), "");
        assert_eq!(f.feed("ink>dünya"), "dünya");
        assert_eq!(f.feed("!\n\n    "), "!\n\n    ");
        assert_eq!(f.finish(), "");
        let mut f = Filter::default();
        assert_eq!(f.feed("<think>"), "");
        assert_eq!(f.feed(&("hidden".repeat(100_000) + "</thi")), "");
        assert_eq!(f.feed("nk>Done"), "Done");
        assert_eq!(f.finish(), "");
    }
}
