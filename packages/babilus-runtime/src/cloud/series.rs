//! Compare provider model names within one series, for example `gpt-5.4-mini`
//! with `gpt-5.5-mini`. A differently named product is never a newer version.

#[derive(PartialEq, Eq, Debug)]
struct Name<'a> {
    series: Vec<&'a str>,
    version: Vec<u32>,
}

fn numbers(token: &str) -> Option<Vec<u32>> {
    token.split('.').map(|part| part.parse().ok()).collect()
}

fn parse(id: &str) -> Name<'_> {
    let mut series = Vec::new();
    let mut version = Vec::new();
    let mut dated = false;
    for token in id.split('-') {
        // Letter prefixes belong to the series: v4, k2.6 and o3.
        let digits = match token.as_bytes() {
            [first, second, ..] if first.is_ascii_alphabetic() && second.is_ascii_digit() => {
                &token[1..]
            }
            _ => token,
        };
        match numbers(digits) {
            Some(parts) => {
                // Snapshot dates and revisions such as 20251001, 0613 or 001.
                dated |= parts[0] >= 1000 || (digits.len() > 1 && digits.starts_with('0'));
                if !dated {
                    version.extend(parts);
                    if digits.len() < token.len() {
                        series.push(&token[..1]);
                    }
                }
            }
            None => series.push(token),
        }
    }
    Name { series, version }
}

/// The highest version in the same series, if it is above the current one.
pub(crate) fn newer<'a>(
    current: &str,
    listed: impl IntoIterator<Item = &'a String>,
) -> Option<&'a str> {
    let current = parse(current);
    if current.version.is_empty() {
        return None;
    }
    listed
        .into_iter()
        .map(|id| (parse(id), id.as_str()))
        .filter(|(name, _)| name.series == current.series && name.version > current.version)
        // Prefer the undated name when several snapshots share a version.
        .max_by(|(a, x), (b, y)| {
            a.version
                .cmp(&b.version)
                .then(y.len().cmp(&x.len()))
                .then(x.cmp(y))
        })
        .map(|(_, id)| id)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pick(current: &str, listed: &[&str]) -> Option<String> {
        let listed: Vec<String> = listed.iter().map(|s| (*s).to_owned()).collect();
        newer(current, &listed).map(str::to_owned)
    }

    #[test]
    fn versions_are_compared_within_one_series() {
        for (current, listed, expected) in [
            (
                "gpt-5.4-mini",
                &[
                    "gpt-5.5",
                    "gpt-5.5-mini-2026-04-01",
                    "gpt-5.5-mini",
                    "gpt-4.1-mini",
                ][..],
                Some("gpt-5.5-mini"),
            ),
            (
                "claude-haiku-4-5-20251001",
                &[
                    "claude-haiku-4-5-20260101",
                    "claude-haiku-5-5",
                    "claude-opus-5-6",
                ],
                Some("claude-haiku-5-5"),
            ),
            (
                "claude-sonnet-4-6",
                &["claude-sonnet-5", "claude-3-5-sonnet-20241022"],
                Some("claude-sonnet-5"),
            ),
            (
                "gemini-3.1-flash-lite",
                &["gemini-3.5-flash", "gemini-3.5-flash-lite-preview"],
                None,
            ),
            (
                "gemini-2.0-flash-001",
                &["gemini-2.0-flash-002", "gemini-2.0-flash"],
                None,
            ),
            (
                "deepseek-v4-flash",
                &["deepseek-v5-flash", "deepseek-r9-flash"],
                Some("deepseek-v5-flash"),
            ),
            (
                "kimi-k2.6",
                &["kimi-k2.10", "kimi-k2.7"],
                Some("kimi-k2.10"),
            ),
            (
                "gpt-4.1",
                &["gpt-4.1-2025-04-14", "gpt-4o", "gpt-image-2", "gpt-6-luna"],
                None,
            ),
            ("gpt-4o", &["gpt-5o"], None),
            ("gemini-flash-latest", &["gemini-3.5-flash-latest"], None),
            ("o3", &["o4-mini", "o4", "gpt-5"], Some("o4")),
            ("", &["", "-"], None),
        ] {
            assert_eq!(pick(current, listed).as_deref(), expected, "{current}");
        }
    }
}
