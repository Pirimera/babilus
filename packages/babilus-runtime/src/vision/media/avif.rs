//! AVIF metadata validation. Do not decode AV1 pixels in the gateway.
use super::{MAX_IMAGE_BYTES, MAX_PIXELS};
use crate::operations::Rejection::{self, MediaInvalid, MediaPixels, MediaType};
use std::{borrow::Cow, io::Cursor};
use zenavif_parse::{
    AV1Metadata, DecodeConfig, ExtentSource, ItemLocation, SeekableAnimationParser, SparseAvifMeta,
    Unstoppable, parse_box_header,
};

const MAX_FRAMES: u32 = 10_000;
// Six sample tables per track for color and optional alpha.
const MAX_TABLE_ENTRIES: usize = 6 * 2 * MAX_FRAMES as usize;
type Dimensions = (u32, u32);
type Checked<T = ()> = Result<T, Rejection>;

// The parser applies the same pixel limit, rounded to whole megapixels, and can
// reach it first.
fn parsed<T>(result: zenavif_parse::Result<T>) -> Checked<T> {
    result.map_err(|error| match error.error() {
        zenavif_parse::Error::ResourceLimitExceeded("total megapixels limit exceeded") => {
            MediaPixels
        }
        _ => MediaInvalid,
    })
}

fn budget((width, height): Dimensions, count: usize) -> Checked {
    let area = u64::from(width) * u64::from(height);
    match area.saturating_mul(count as u64) {
        0 => Err(MediaInvalid),
        1..=MAX_PIXELS => Ok(()),
        _ => Err(MediaPixels),
    }
}

fn sequence(data: &[u8], count: usize) -> Checked {
    let meta = AV1Metadata::parse_sequence_header_prefix(data).map_err(|_| MediaInvalid)?;
    budget(
        (meta.max_frame_width.get(), meta.max_frame_height.get()),
        count,
    )
}

fn word(data: &[u8], offset: usize) -> Option<u32> {
    Some(u32::from_be_bytes(
        data.get(offset..offset + 4)?.try_into().ok()?,
    ))
}

// The parser requires a coding brand. Pillow also accepts a generic HEIF
// brand with AVIF compatibility. Only normalize the parser's copy.
fn branded(bytes: &[u8]) -> Checked<Cow<'_, [u8]>> {
    let brand = bytes.get(8..12).ok_or(MediaInvalid)?;
    match brand {
        b"avif" | b"avis" => Ok(Cow::Borrowed(bytes)),
        b"mif1" | b"msf1" => {
            let (compatible, tail) = word(bytes, 0)
                .and_then(|end| bytes.get(16..end as usize))
                .ok_or(MediaInvalid)?
                .as_chunks::<4>();
            if !tail.is_empty() {
                return Err(MediaInvalid);
            }
            let code = [b"avis", b"avif"]
                .into_iter()
                .find(|code| compatible.contains(*code))
                .ok_or(MediaType)?;
            let mut view = bytes.to_vec();
            view[8..12].copy_from_slice(code);
            Ok(Cow::Owned(view))
        }
        _ => Err(MediaType),
    }
}

#[derive(Default)]
struct Container {
    media: Vec<(u64, u64)>,
    metadata: Option<(usize, usize)>,
    track_area: u64,
    movie: bool,
    tables: usize,
}

impl Container {
    // Bound sample tables before the parser builds per-sample offsets. Follow
    // only the five container levels used by the AVIF animation parser.
    fn inspect(&mut self, bytes: &[u8], depth: usize) -> Option<()> {
        const PATH: [&[u8; 4]; 5] = [b"moov", b"trak", b"mdia", b"minf", b"stbl"];
        let mut offset = 0;
        while offset < bytes.len() {
            let header =
                parse_box_header(&bytes[offset..], offset as u64, Some(bytes.len() as u64)).ok()?;
            let start = header.payload_offset() as usize;
            let end = header.end_offset()? as usize;
            let tag = header.fourcc();
            let payload = bytes.get(start..end)?;
            if PATH.get(depth) == Some(&tag.as_bytes()) {
                if depth == 0 && std::mem::replace(&mut self.movie, true) {
                    return None;
                }
                self.inspect(payload, depth + 1)?;
            }
            match (depth, tag.as_bytes()) {
                (0, b"ftyp") if offset != 0 || payload.len() > 65_536 => return None,
                (0, b"meta") => {
                    if self.metadata.replace((start, end)).is_some() {
                        return None;
                    }
                }
                (0, b"mdat") => {
                    if self.media.len() >= MAX_FRAMES as usize {
                        return None;
                    }
                    self.media.push((start as u64, end as u64));
                }
                (2, b"tkhd") => {
                    // libavif uses the track's 16.16 display dimensions. The
                    // Rust parser exposes the coded dimensions separately.
                    let pos = match *payload.first()? {
                        0 => 76,
                        1 => 88,
                        _ => return None,
                    };
                    let dims = (word(payload, pos)? >> 16, word(payload, pos + 4)? >> 16);
                    let area = u64::from(dims.0) * u64::from(dims.1);
                    self.track_area = self.track_area.max(area);
                }
                (5, b"stsz" | b"stts" | b"stss" | b"stsc" | b"stco" | b"co64") => {
                    let field = if tag.as_bytes() == b"stsz" { 8 } else { 4 };
                    let count = word(payload, field)?;
                    self.tables += count as usize;
                    if count > MAX_FRAMES || self.tables > MAX_TABLE_ENTRIES {
                        return None;
                    }
                }
                _ => {}
            }
            offset = end;
        }
        Some(())
    }

    fn animation(&self, bytes: &[u8], config: &DecodeConfig) -> Checked {
        let mut parser = parsed(SeekableAnimationParser::new(
            Cursor::new(bytes),
            config,
            &Unstoppable,
        ))?;
        let info = parser.animation_info();
        if self.track_area == 0 {
            return Err(MediaInvalid);
        }
        if self.track_area.saturating_mul(info.frame_count as u64) > MAX_PIXELS {
            return Err(MediaPixels);
        }
        budget(parser.animation_dimensions(), info.frame_count)?;
        if self.media.is_empty() || info.timescale == 0 {
            return Err(MediaInvalid);
        }
        // Resolve each sample against mdat and cap cumulative copies even if
        // several samples alias the same source range.
        let mut remaining = MAX_IMAGE_BYTES;
        for i in 0..info.frame_count {
            let frame = parser.read_frame(i).map_err(|_| MediaInvalid)?;
            if frame.alpha_data.is_some() != info.has_alpha {
                return Err(MediaInvalid);
            }
            for data in std::iter::once(frame.data).chain(frame.alpha_data) {
                if data.is_empty() {
                    return Err(MediaInvalid);
                }
                remaining = remaining.checked_sub(data.len()).ok_or(MediaInvalid)?;
                if i == 0 {
                    sequence(&data, info.frame_count)?;
                }
            }
        }
        Ok(())
    }

    fn still(&self, bytes: &[u8], config: &DecodeConfig) -> Checked {
        let (start, end) = self.metadata.ok_or(MediaInvalid)?;
        let payload = &bytes[start..end];
        let ftyp = word(bytes, 0)
            .and_then(|end| bytes.get(8..end as usize))
            .ok_or(MediaInvalid)?;
        let mut meta = parsed(SparseAvifMeta::parse(
            ftyp,
            payload,
            start as u64,
            config,
            &Unstoppable,
        ))?;
        let size = meta.spatial_extents().ok_or(MediaInvalid)?;
        budget((size.width, size.height), 1)?;
        let idat = meta
            .idat_range_in_meta()
            .and_then(|(a, b)| payload.get(a..b));
        // Only copy the sequence header prefix. A file can reference the same
        // bytes repeatedly in iloc, so never concatenate arbitrary extents.
        let mut remaining = MAX_IMAGE_BYTES;
        let mut prefix = |item: &ItemLocation| -> Option<Vec<u8>> {
            item.validate_to_end_bounds(&self.media, Some(bytes.len() as u64))
                .ok()?;
            let mut data = Vec::new();
            for part in item.extents() {
                let slice = match *part {
                    ExtentSource::IdatRange { offset, len } => {
                        idat?.get(offset as usize..offset.checked_add(len)? as usize)?
                    }
                    ExtentSource::FileRange { offset, .. }
                    | ExtentSource::FileRangeToEnd { offset } => {
                        let index = self.media.partition_point(|(start, _)| *start <= offset);
                        let (_, end) = *self.media.get(index.checked_sub(1)?)?;
                        let mut slice = bytes.get(offset as usize..end as usize)?;
                        if let ExtentSource::FileRange { len, .. } = *part {
                            slice = slice.get(..len as usize)?;
                        }
                        slice
                    }
                    _ => return None,
                };
                remaining = remaining.checked_sub(slice.len())?;
                data.extend_from_slice(&slice[..slice.len().min(256 - data.len())]);
            }
            (!data.is_empty()).then_some(data)
        };
        let primary = prefix(meta.primary_extents()).ok_or(MediaInvalid)?;
        if meta.is_grid() {
            let grid = parsed(meta.resolve_grid(&primary))?;
            budget((grid.output_width, grid.output_height), 1)?;
            for i in 0..meta.grid_tile_count() {
                let tile = meta.tile_extents(i).and_then(&mut prefix);
                sequence(&tile.ok_or(MediaInvalid)?, 1)?;
                if let Some(alpha) = meta.alpha_tile_extents(i) {
                    sequence(&prefix(alpha).ok_or(MediaInvalid)?, 1)?;
                }
            }
        } else {
            sequence(&primary, 1)?;
            if let Some(alpha) = meta.alpha_extents() {
                sequence(&prefix(alpha).ok_or(MediaInvalid)?, 1)?;
            }
        }
        Ok(())
    }
}

pub(super) fn validate(bytes: &[u8]) -> Checked {
    let bytes = branded(bytes)?;
    let config = DecodeConfig::default()
        .with_max_animation_frames(MAX_FRAMES)
        .with_total_megapixels_limit((MAX_PIXELS / 1_000_000) as u32)
        .with_peak_memory_limit(MAX_IMAGE_BYTES as u64);
    let mut container = Container::default();
    container.inspect(&bytes, 0).ok_or(MediaInvalid)?;
    if container.movie {
        container.animation(&bytes, &config)?;
    }
    if container.metadata.is_some() || !container.movie {
        container.still(&bytes, &config)?;
    }
    if &bytes[8..12] == b"avis" && !container.movie {
        return Err(MediaInvalid);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::vision::media::{frame, raster};
    use base64::{Engine as _, engine::general_purpose::STANDARD};

    #[tokio::test]
    async fn validates_original_bytes_for_images_and_video_keyframes() {
        // 7x5 RGB still, generated with the Pillow pilot fixture.
        let encoded = concat!(
            "AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAADrbWV0YQAAAAAAAAAhaGRscgAAAAAAAAAAcGljdAAA",
            "AAAAAAAAAAAAAAAAAAAOcGl0bQAAAAAAAQAAAB5pbG9jAAAAAEQAAAEAAQAAAAEAAAETAAAAKQAAAChpaW5mAAAA",
            "AAABAAAAGmluZmUCAAAAAAEAAGF2MDFDb2xvcgAAAABqaXBycAAAAEtpcGNvAAAAFGlzcGUAAAAAAAAABwAAAAUA",
            "AAAQcGl4aQAAAAADCAgIAAAADGF2MUOBAAwAAAAAE2NvbHJuY2x4AAEADQAGgAAAABdpcG1hAAAAAAAAAAEAAQQB",
            "AoMEAAAAMW1kYXQSAAoIGAi0aICGg0IyGxTHh4ZlAgggnlAAAABIWtlc1jCzOc4a6iRPIA==",
        );
        let image = frame(encoded).await.unwrap();
        assert_eq!(image.mime_type, "image/avif");
        assert_eq!(image.data, encoded);
        let mut bytes = STANDARD.decode(encoded).unwrap();
        for end in 0..bytes.len() {
            assert!(raster(&bytes[..end]).is_err());
        }
        // The first size passes the parser's rounded limit, the second does not.
        let size = bytes.windows(4).position(|s| s == b"ispe").unwrap() + 8;
        for width in [10_001_u32, 20_000] {
            let mut large = bytes.clone();
            large[size..size + 4].copy_from_slice(&width.to_be_bytes());
            large[size + 4..size + 8].copy_from_slice(&5000_u32.to_be_bytes());
            assert_eq!(raster(&large), Err(MediaPixels), "{width}");
        }
        let payload = bytes.windows(4).position(|s| s == b"mdat").unwrap() + 4;
        bytes[payload..].fill(0);
        assert_eq!(raster(&bytes), Err(MediaInvalid));
        assert!(frame(&STANDARD.encode(bytes)).await.is_err());
    }

    #[test]
    fn cumulative_frame_pixels_must_be_positive_and_bounded() {
        assert_eq!(budget((5000, 2500), 4), Ok(()));
        for (dims, count, reason) in [
            ((5000, 2500), 5, MediaPixels),
            ((0, 1), 1, MediaInvalid),
            ((1, 1), 0, MediaInvalid),
            ((u32::MAX, u32::MAX), 2, MediaPixels),
        ] {
            assert_eq!(budget(dims, count), Err(reason));
        }
    }

    #[test]
    fn rejects_oversized_constant_sample_tables_before_expanding_offsets() {
        let mut table = b"\0\0\0\x14stsz\0\0\0\0\0\0\0\x01".to_vec();
        table.extend_from_slice(&(MAX_FRAMES + 1).to_be_bytes());
        for tag in [b"stbl", b"minf", b"mdia", b"trak", b"moov"] {
            let size = ((table.len() + 8) as u32).to_be_bytes();
            table = [size.as_slice(), tag, &table].concat();
        }
        assert!(Container::default().inspect(&table, 0).is_none());
    }
}
