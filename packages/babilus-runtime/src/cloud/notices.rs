//! Read retirement dates from a provider's public deprecation page. The request
//! carries no credential. The page is untrusted text: only model IDs and dates are
//! taken from it, and a page without a recognizable table changes nothing.
use crate::{Gateway, worker};
use std::{collections::BTreeMap, time::Duration};
use time::{Date, Month};

/// Fixed pages of the vendors that publish dates in tables.
pub(super) const PAGES: [(&str, &str); 3] = [
    (
        "openai",
        "https://developers.openai.com/api/docs/deprecations.md",
    ),
    (
        "anthropic",
        "https://platform.claude.com/docs/en/about-claude/model-deprecations.md",
    ),
    ("google", "https://aistudio.google.com/docs/deprecations.md"),
];
const PAGE_BYTES: usize = 4 * 1024 * 1024;
const BUDGET: Duration = Duration::from_secs(20);
const MODELS: usize = 5000;

#[derive(Debug, Default, PartialEq)]
pub(crate) struct Notice {
    pub retires_on: Option<Date>,
    /// False when the page only names the earliest possible date.
    pub confirmed: bool,
    pub replacement: Option<String>,
}

pub(crate) type Notices = BTreeMap<String, Notice>;

#[derive(Default)]
struct Table {
    heading: String,
    rows: Vec<Vec<String>>,
}

/// Collect pipe tables and simple HTML tables with the heading above them.
fn tables(text: &str) -> Vec<Table> {
    let mut found: Vec<Table> = Vec::new();
    let mut heading = String::new();
    let (mut html, mut pipe) = (false, false);
    for line in text.lines().map(str::trim) {
        if html {
            let Some(table) = found.last_mut() else { break };
            if line.starts_with("</table") {
                html = false;
            } else if line.starts_with("<tr") {
                table.rows.push(Vec::new());
            } else if let Some(row) = table.rows.last_mut() {
                // "<td" and "<th", but not "<thead" or "<tbody".
                if let Some((_, rest)) = ["<td", "<th"]
                    .iter()
                    .find_map(|tag| line.strip_prefix(tag))
                    .filter(|rest| rest.starts_with(['>', ' ']))
                    .and_then(|rest| rest.split_once('>'))
                {
                    row.push(rest.split("</t").next().unwrap_or("").to_owned());
                } else if !line.starts_with("</t")
                    && let Some(cell) = row.last_mut()
                {
                    cell.push(' ');
                    cell.push_str(line.split("</t").next().unwrap_or(""));
                }
            }
            continue;
        }
        let row = line.strip_prefix('|');
        if let Some(row) = row {
            if !pipe {
                found.push(Table {
                    heading: heading.clone(),
                    ..Table::default()
                });
            }
            let cells = row.strip_suffix('|').unwrap_or(row).split('|');
            if let Some(table) = found.last_mut() {
                table.rows.push(cells.map(|c| c.trim().into()).collect());
            }
        } else if line.starts_with("<table") {
            html = true;
            found.push(Table {
                heading: heading.clone(),
                ..Table::default()
            });
        } else if line.starts_with('#') {
            heading = line.to_lowercase();
        }
        pipe = row.is_some();
    }
    found
}

fn models(cell: &str) -> Vec<&str> {
    let id = |value: &&str| {
        value.len() <= 256
            && value.starts_with(|c: char| c.is_ascii_alphanumeric())
            && value
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"._-:/".contains(&b))
    };
    if cell.contains('`') {
        cell.split('`').skip(1).step_by(2).filter(id).collect()
    } else {
        Some(cell.trim()).into_iter().filter(id).collect()
    }
}

/// "January 22, 2027", "**Jan 6, 2027**" or "2027-01-06".
fn date(cell: &str) -> Option<Date> {
    const MONTHS: &str = "janfebmaraprmayjunjulaugsepoctnovdec";
    let clean = cell.replace('\u{2011}', "-");
    let words: Vec<_> = clean
        .split(|c: char| c.is_whitespace() || ",*".contains(c))
        .filter(|word| !word.is_empty())
        .collect();
    let build = |year: &str, month: usize, day: &str| {
        let month = Month::try_from(u8::try_from(month).ok()?).ok()?;
        Date::from_calendar_date(year.parse().ok()?, month, day.parse().ok()?)
            .ok()
            .filter(|date| (2020..2100).contains(&date.year()))
    };
    words
        .iter()
        .find_map(|word| {
            let mut parts = word.split('-');
            let (year, month, day) = (parts.next()?, parts.next()?, parts.next()?);
            build(year, month.parse().ok()?, day)
        })
        .or_else(|| {
            words.windows(3).find_map(|w| {
                let month = w[0].to_ascii_lowercase();
                let at = MONTHS.find(month.get(..3)?)?;
                (at % 3 == 0).then_some(())?;
                build(w[2], at / 3 + 1, w[1])
            })
        })
}

fn parse(provider: &str, text: &str) -> Notices {
    let mut found = Notices::new();
    for table in tables(text) {
        let mut rows = table.rows.iter();
        let Some(header) = rows.next() else { continue };
        let column = |names: &[&str]| {
            header.iter().position(|cell| {
                let cell = cell.to_lowercase();
                !cell.contains("price") && names.iter().any(|name| cell.contains(name))
            })
        };
        let (Some(model), Some(when)) = (column(&["model"]), column(&["shutdown", "retirement"]))
        else {
            continue;
        };
        let replacement = column(&["replacement"]);
        for row in rows {
            let (Some(ids), Some(when)) = (row.get(model), row.get(when)) else {
                continue;
            };
            let retires_on = date(when);
            let hedged = ["sooner", "earliest", "later"]
                .iter()
                .any(|word| when.to_lowercase().contains(word));
            // Google's tables name earliest dates, except for deprecated models.
            let confirmed = retires_on.is_some()
                && !hedged
                && (provider != "google" || table.heading.contains("deprecated models"));
            let next = replacement
                .and_then(|i| row.get(i))
                .and_then(|cell| models(cell).first().map(|id| (*id).to_owned()));
            for id in models(ids) {
                // Current tables come first. Later history only fills gaps.
                let entry = found.entry(id.to_owned()).or_default();
                if entry.retires_on.is_none() {
                    (entry.retires_on, entry.confirmed) = (retires_on, confirmed);
                }
                if entry.replacement.is_none() && next.as_deref() != Some(id) {
                    entry.replacement.clone_from(&next);
                }
            }
        }
    }
    found
}

async fn collect(app: &Gateway, provider: &str, url: &str) -> Result<Notices, &'static str> {
    // The shared client disables proxies and redirects.
    let response = app
        .http
        .get(url)
        .header(reqwest::header::ACCEPT_ENCODING, "identity")
        .send()
        .await
        .map_err(|_| "unavailable")?;
    if !response.status().is_success() {
        return Err("unavailable");
    }
    let data = worker::bounded(response, PAGE_BYTES)
        .await
        .map_err(|_| "invalid_response")?;
    let text = std::str::from_utf8(&data).map_err(|_| "invalid_response")?;
    let found = parse(provider, text);
    // A changed page layout must not look like "nothing retires".
    if found.len() > MODELS || found.values().all(|notice| notice.retires_on.is_none()) {
        return Err("invalid_response");
    }
    Ok(found)
}

/// `None` means the provider has no supported page. Dates are entered manually.
pub(crate) async fn read(app: &Gateway, provider: &str) -> Option<Result<Notices, &'static str>> {
    let url = app.cloud.notices(provider)?;
    Some(
        tokio::time::timeout(BUDGET, collect(app, provider, url))
            .await
            .unwrap_or(Err("unavailable")),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn row(found: &Notices, id: &str) -> (Option<String>, bool, Option<String>) {
        let notice = &found[id];
        (
            notice.retires_on.map(|date| date.to_string()),
            notice.confirmed,
            notice.replacement.clone(),
        )
    }

    fn some(value: &str) -> Option<String> {
        Some(value.to_owned())
    }

    #[test]
    fn pipe_tables_keep_every_alias_and_skip_features() {
        let text = "\
## Upcoming
| Shutdown date | Affected model | Status | Recommended replacement |
| --- | --- | --- | --- |
| **Jan 14, 2027** | <a id=\"x\"></a>`m-1`, `m-1-2025-04-14` | Deprecated | `m-2` or `m-3` |

| Shutdown date | Affected feature or endpoint |
| --- | --- |
| **Jan 11, 2027** | `/v1/files` |

## History
| Shutdown date | Affected model or feature | Model price | Listed replacement |
| --- | --- | --- | --- |
| 2024\u{2011}01\u{2011}04 | `old` | $1 | `m-1` |
| 2024-02-04 | `m-1` | $1 | `m-0` |
| Dec 15, 2026 | Self-serve tuning | — | — |
";
        let found = parse("openai", text);
        for id in ["m-1", "m-1-2025-04-14"] {
            assert_eq!(row(&found, id), (some("2027-01-14"), true, some("m-2")));
        }
        assert_eq!(row(&found, "old"), (some("2024-01-04"), true, some("m-1")));
        assert_eq!(found.len(), 3);
    }

    #[test]
    fn an_earliest_date_is_never_confirmed() {
        let text = "\
| API model name | Current state | Deprecated | Tentative retirement date |
| :-- | :-- | :-- | :-- |
| c-3 | Active | N/A | Not sooner than February 17, 2027 |
| c-2 | Deprecated | November 23, 2026 | January 22, 2027 |
| c-1 | Deprecated | June 9, 2026 | To be announced |

| Retirement date | Deprecated model | Recommended replacement |
| --- | --- | --- |
| January 22, 2027 | `c-2` | `c-3` |
";
        let found = parse("anthropic", text);
        assert_eq!(row(&found, "c-3"), (some("2027-02-17"), false, None));
        assert_eq!(row(&found, "c-2"), (some("2027-01-22"), true, some("c-3")));
        assert_eq!(row(&found, "c-1"), (None, false, None));
    }

    #[test]
    fn html_tables_use_the_section_heading() {
        let table = |id: &str, when: &str| {
            format!(
                "<table>\n<thead>\n<tr>\n<th>\n\nModel\n\n</th>\n<th>\n\nShutdown date\n\n</th>\n\
                 <th>\n\nRecommended replacement\n\n</th>\n</tr>\n</thead>\n<tbody>\n<tr>\n<th>\n\n\
                 `{id}`\n\n</th>\n<th>\n\n{when}\n\n</th>\n<th></th>\n</tr>\n<tr>\n<td>\n\n`{id}-b`\n\n</td>\n\
                 <td>\n\nN/A\n\n</td>\n<td>\n\n`g-9` (`{id}-b` routes to\n`g-9`)\n\n</td>\n</tr>\n</tbody>\n</table>\n"
            )
        };
        let text = format!(
            "## G 3 models\n{}### Deprecated models {{#x}}\n{}",
            table("g-3", "May 7, 2027"),
            table("g-2", "June 1, 2026")
        );
        let found = parse("google", &text);
        assert_eq!(row(&found, "g-3"), (some("2027-05-07"), false, None));
        assert_eq!(row(&found, "g-3-b"), (None, false, some("g-9")));
        assert_eq!(row(&found, "g-2"), (some("2026-06-01"), true, None));
    }

    #[test]
    fn unusable_text_yields_nothing() {
        for text in [
            "",
            "|",
            "<table>",
            "<table>\n<tr>\n<td",
            "| Model | Shutdown date |\n| `a b` | Jan 40, 2027 |",
            "<!doctype html><html><body>moved</body></html>",
        ] {
            assert!(parse("google", text).is_empty(), "{text}");
        }
        for bad in [
            "May",
            "é 1, 2027",
            "Jan 40, 2027",
            "2027-13-01",
            "Jan 1, 27",
        ] {
            assert_eq!(date(bad), None, "{bad}");
        }
    }
}
