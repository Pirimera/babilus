//! Read the same bounded, filtered audit snapshot for JSON and CSV exports.
use crate::{Error, Gateway};
use axum::{
    Json,
    extract::{Query, State, rejection::QueryRejection},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
};
use serde_json::{Value, json};
use std::{collections::HashMap, time::SystemTime};
use time::{Date, Duration, Month, Weekday};
use tokio_postgres::Row;

type Filters = Result<Query<HashMap<String, String>>, QueryRejection>;

fn unavailable() -> Error {
    Error::new(
        StatusCode::SERVICE_UNAVAILABLE,
        "STORE_UNAVAILABLE",
        "Audit log unavailable",
    )
}

fn digits(text: &str, width: usize) -> Option<(u32, &str)> {
    let (field, rest) = text.split_at_checked(width)?;
    if !field.bytes().all(|b| b.is_ascii_digit()) {
        return None;
    }
    Some((field.parse().ok()?, rest))
}

// datetime.fromisoformat accepts calendar and ISO week dates in basic or
// extended form, followed by a single Unicode separator and a clock.
fn calendar(value: &str) -> Option<(Date, &str)> {
    let (year, rest) = digits(value, 4)?;
    if year == 0 {
        return None;
    }
    let sep = if rest.starts_with('-') { "-" } else { "" };
    let rest = rest.strip_prefix(sep)?;
    let (date, rest) = if let Some(week) = rest.strip_prefix('W') {
        let (week, rest) = digits(week, 2)?;
        let (day, rest) = rest
            .strip_prefix(sep)
            .and_then(|s| digits(s, 1))
            .unwrap_or((1, rest));
        let day = match day {
            1 => Weekday::Monday,
            2 => Weekday::Tuesday,
            3 => Weekday::Wednesday,
            4 => Weekday::Thursday,
            5 => Weekday::Friday,
            6 => Weekday::Saturday,
            7 => Weekday::Sunday,
            _ => return None,
        };
        (
            Date::from_iso_week_date(year as i32, week as u8, day).ok()?,
            rest,
        )
    } else {
        let (month, rest) = digits(rest, 2)?;
        let (day, rest) = digits(rest.strip_prefix(sep)?, 2)?;
        (
            Date::from_calendar_date(year as i32, Month::try_from(month as u8).ok()?, day as u8)
                .ok()?,
            rest,
        )
    };
    if date.year() > 9999 {
        return None;
    }
    let mut rest = rest.chars();
    rest.next()?;
    Some((date, rest.as_str()))
}

// The same compact or colon-delimited fields occur in clocks and offsets.
// Truncate fractional seconds to the database's microsecond precision.
fn clock(value: &str) -> Option<[u32; 4]> {
    let (whole, micros) = if let Some((whole, fraction)) = value.split_once(['.', ',']) {
        let width = fraction.len().min(6);
        let (n, tail) = digits(fraction, width)?;
        if !tail.bytes().all(|b| b.is_ascii_digit()) {
            return None;
        }
        (whole, n * 10u32.pow(6 - width as u32))
    } else {
        (value, 0)
    };
    let (hour, mut rest) = digits(whole, 2)?;
    let sep = if rest.starts_with(':') { ":" } else { "" };
    let mut fields = [hour, 0, 0, micros];
    for field in &mut fields[1..=2] {
        if rest.is_empty() {
            break;
        }
        (*field, rest) = digits(rest.strip_prefix(sep)?, 2)?;
    }
    rest.is_empty().then_some(fields)
}

fn instant(value: &str) -> Option<SystemTime> {
    let (date, value) = calendar(value)?;
    let (time, zone) = value.split_at(value.find(['Z', '+', '-'])?);
    let [h, m, s, us] = clock(time)?;
    let local = date.with_hms_micro(h as u8, m as u8, s as u8, us).ok()?;
    let offset = if zone == "Z" {
        0
    } else {
        let (sign, zone) = zone.split_at(1);
        let [h, m, s, us] = clock(zone)?;
        let seconds = i64::from(h * 3600 + m * 60 + s);
        if seconds >= 86400 {
            return None;
        }
        // Python canonicalizes a zero whole-second offset to UTC.
        let micros = if seconds == 0 {
            0
        } else {
            seconds * 1_000_000 + i64::from(us)
        };
        match sign {
            "+" => micros,
            "-" => -micros,
            _ => return None,
        }
    };
    let utc = local.checked_sub(Duration::microseconds(offset))?;
    Some(utc.assume_utc().into())
}

fn since(value: &str) -> Result<SystemTime, Error> {
    instant(value).ok_or_else(|| {
        Error::new(
            StatusCode::BAD_REQUEST,
            "INVALID_SINCE",
            "Expected datetime with time zone",
        )
    })
}

async fn rows(
    app: &Gateway,
    headers: &HeaderMap,
    query: Filters,
    default: i64,
) -> Result<Vec<Row>, Error> {
    app.admin(headers)?;
    let query = query.map_err(|_| Error::invalid())?;
    let limit = query
        .get("limit")
        .map_or(Ok(default), |raw| raw.trim().parse::<i64>())
        .map_err(|_| Error::invalid())?;
    if !(1..=500).contains(&limit) {
        return Err(Error::invalid());
    }
    let filter = |key: &str| query.get(key).map(String::as_str).filter(|s| !s.is_empty());
    let from = query.get("since").map(|s| since(s)).transpose()?;
    let db = app.stores.pg.get().await.map_err(|_| unavailable())?;
    db.query(
        r#"SELECT id,tenant_id,action,actor,details_json::text AS details,
                replace(to_char(created_at AT TIME ZONE 'UTC',
                    'YYYY-MM-DD"T"HH24:MI:SS.US"+00:00"'), '.000000+', '+') AS stamp
           FROM audit_log
           WHERE ($1::text IS NULL OR tenant_id=$1)
             AND ($2::text IS NULL OR action=$2)
             AND ($3::text IS NULL OR actor=$3)
             AND ($4::timestamptz IS NULL OR created_at >= $4)
           ORDER BY created_at DESC LIMIT $5"#,
        &[
            &filter("tenant_id"),
            &filter("action"),
            &filter("actor"),
            &from,
            &limit,
        ],
    )
    .await
    .map_err(|_| unavailable())
}

pub(super) async fn list(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Filters,
) -> Result<Json<Value>, Error> {
    let rows = rows(&app, &headers, query, 50).await?;
    let mut items = Vec::with_capacity(rows.len());
    for row in rows {
        let details = row
            .get::<_, Option<&str>>("details")
            .map(serde_json::from_str::<Value>)
            .transpose()
            .map_err(|_| unavailable())?;
        items.push(json!({
            "id":row.get::<_,&str>("id"),
            "tenant_id":row.get::<_,Option<&str>>("tenant_id"),
            "action":row.get::<_,&str>("action"),
            "actor":row.get::<_,Option<&str>>("actor"),
            "created_at":row.get::<_,Option<&str>>("stamp"),
            "details":details.filter(Value::is_object).unwrap_or_else(|| json!({})),
        }));
    }
    Ok(Json(json!({"items":items})))
}

fn csv_text(value: &str) -> std::borrow::Cow<'_, str> {
    let stripped = value.trim_start_matches([' ', '\t', '\r', '\n', '\x0b', '\x0c', '\u{feff}']);
    if value.starts_with(['\t', '\r', '\n'])
        || stripped.starts_with(['=', '+', '-', '@', '＝', '＋', '－', '＠'])
    {
        format!("'{value}").into()
    } else {
        value.into()
    }
}

pub(super) async fn export(
    State(app): State<Gateway>,
    headers: HeaderMap,
    query: Filters,
) -> Result<Response, Error> {
    let rows = rows(&app, &headers, query, 500).await?;
    let mut writer = csv::WriterBuilder::new()
        .terminator(csv::Terminator::CRLF)
        .from_writer(Vec::new());
    writer
        .write_record(["created_at", "action", "actor", "tenant_id", "details"])
        .map_err(|_| unavailable())?;
    for row in rows {
        let field = |name: &str| row.get::<_, Option<&str>>(name).unwrap_or_default();
        let details = match field("details") {
            "" | "null" | "[]" | "false" | "0" | "\"\"" => "{}",
            raw => raw,
        };
        writer
            .write_record([
                field("stamp"),
                &csv_text(field("action")),
                &csv_text(field("actor")),
                &csv_text(field("tenant_id")),
                details,
            ])
            .map_err(|_| unavailable())?;
    }
    let body = writer.into_inner().map_err(|_| unavailable())?;
    Ok((
        [
            (header::CONTENT_TYPE, "text/csv; charset=utf-8"),
            (
                header::CONTENT_DISPOSITION,
                "attachment; filename=\"audit-export.csv\"",
            ),
        ],
        body,
    )
        .into_response())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn csv_export_never_reinterprets_actor_or_tenant_as_a_formula() {
        for value in [
            "=2+2",
            " +1",
            "-1",
            "@A1",
            "\tcell",
            "\rline",
            "\nline",
            "\u{feff}＝2+2",
        ] {
            assert_eq!(csv_text(value), format!("'{value}"));
        }
        assert_eq!(csv_text("me@example.test"), "me@example.test");
    }

    #[test]
    fn audit_cutoffs_are_absolute_at_microsecond_precision() {
        let expected = SystemTime::UNIX_EPOCH + std::time::Duration::from_micros(500_000);
        for value in [
            "1970-01-01T00:00:00.5000009Z",
            "19700101T00,5Z",
            "1970-W01-4 03:00:00.5+03",
            "1970W014T053000.5+0530",
            "1969-12-31T23:59:59.5-00:00:01",
            "1970-01-01🕛00:00:02.000001+00:00:01.500001",
        ] {
            assert_eq!(instant(value), Some(expected), "{value}");
        }
        assert_eq!(instant("2025-W01T00Z"), instant("2024-12-30T00Z"));
    }

    #[test]
    fn week_dates_and_offsets_at_calendar_boundaries() {
        for (week, date) in [
            ("2020-W53-7T00Z", "2021-01-03T00Z"),
            ("2000-W09-2T01+01", "2000-02-29T00Z"),
            ("0001-W01-1T00+01", "0001-01-01T00+01"),
            ("9999-W52-5T23-02", "9999-12-31T23-02"),
        ] {
            assert_eq!(instant(week), Some(instant(date).unwrap()), "{week}");
        }
        for invalid in ["9999-W52-6T00Z", "1900-02-29T00Z", "2024-00-01T00Z"] {
            assert!(instant(invalid).is_none());
        }
    }

    #[test]
    fn filters_require_real_dates_and_an_offset() {
        for bad in [
            "2026-12-01",
            "20261201Z",
            "2025-W01-0T00Z",
            "2025-W01-8T00Z",
            "2025-W53T00Z",
            "0000-01-01T00Z",
            "2025-01-01T00:00:00z",
            "2025-01-01T00:00:00+24",
            "2025-01-01T00:00:00Z01",
            "2025-01-01T24:00Z",
            "2025-01-01T00:00.Z",
            "2025-01-01T0000:00Z",
            "2025-01-01T00:00:00.123456xyzZ",
            "2025-01-01T00:00:00+01:02:03.",
            "202🙂-01-01T00Z",
            "2026-02-29T03:00:00Z",
            "2026-02-28T12:00:00",
            "2026-03-01T12:00:60Z",
            "",
        ] {
            assert!(since(bad).is_err());
        }
    }
}
