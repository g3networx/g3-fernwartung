use arboard::{ClipboardData, ImageData};
use image::{codecs::png::PngDecoder, DynamicImage, ImageDecoder};
use std::io::Cursor;

// Greenshot and other Win32 clipboard producers use this registered format.
// Arboard's ImagePng uses the separate registered format "image/png".
pub(super) const PNG_FORMAT: &str = "PNG";
const PNG_SIGNATURE: &[u8] = b"\x89PNG\r\n\x1a\n";
const MAX_BITMAP_BYTES: u64 = 128 * 1024 * 1024;

pub(super) fn normalize_captured(mut data: Vec<ClipboardData>) -> Vec<ClipboardData> {
    let mut have_png = data.iter().any(|item| {
        matches!(item, ClipboardData::Image(ImageData::Png(bytes)) if bytes.starts_with(PNG_SIGNATURE))
    });
    data.retain_mut(|item| match item {
        ClipboardData::Special((name, bytes)) if name == PNG_FORMAT => {
            if have_png || !bytes.starts_with(PNG_SIGNATURE) {
                return false;
            }
            *item = ClipboardData::Image(ImageData::png(std::mem::take(bytes).into()));
            have_png = true;
            true
        }
        ClipboardData::Image(ImageData::Png(bytes)) => bytes.starts_with(PNG_SIGNATURE),
        _ => true,
    });
    data
}

pub(super) fn prepare_received(data: &mut Vec<ClipboardData>) {
    let Some((index, bytes)) = data
        .iter()
        .enumerate()
        .find_map(|(index, item)| match item {
            ClipboardData::Image(ImageData::Png(bytes)) if bytes.starts_with(PNG_SIGNATURE) => {
                Some((index, bytes))
            }
            _ => None,
        })
    else {
        return;
    };

    // Keep the original PNG, including its alpha channel and metadata. A DIB
    // also lets Windows synthesize CF_BITMAP for applications using GetImage.
    let bitmap = if data
        .iter()
        .any(|item| matches!(item, ClipboardData::Image(ImageData::Rgba(_))))
    {
        None
    } else {
        match decode_png(bytes) {
            Ok(bitmap) => Some(ClipboardData::Image(bitmap)),
            Err(error) => {
                hbb_common::log::trace!("Could not prepare clipboard bitmap from PNG: {error}");
                None
            }
        }
    };
    let original = bytes.to_vec();
    data.insert(index, ClipboardData::Special((PNG_FORMAT.into(), original)));
    if let Some(bitmap) = bitmap {
        // Arboard also encodes a PNG when writing RGBA. Write the original
        // ImagePng after the bitmap so its bytes win for the MIME alias too.
        data.insert(index + 1, bitmap);
    }
}

fn decode_png(bytes: &[u8]) -> image::ImageResult<ImageData<'static>> {
    let mut limits = image::io::Limits::default();
    limits.max_alloc = Some(MAX_BITMAP_BYTES);
    let decoder = PngDecoder::with_limits(Cursor::new(bytes), limits.clone())?;
    let (width, height) = decoder.dimensions();
    // Bound the Windows bitmap fallback independently of the encoded size.
    let rgba_bytes = u64::from(width)
        .saturating_mul(u64::from(height))
        .saturating_mul(4);
    limits.reserve(rgba_bytes.max(decoder.total_bytes()))?;
    let rgba = DynamicImage::from_decoder(decoder)?.into_rgba8();
    Ok(ImageData::rgba(
        width as usize,
        height as usize,
        rgba.into_raw().into(),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use image::{codecs::png::PngEncoder, ColorType, ImageEncoder};

    fn png() -> Vec<u8> {
        let mut bytes = Vec::new();
        PngEncoder::new(&mut bytes)
            .write_image(&[13, 37, 91, 128], 1, 1, ColorType::Rgba8)
            .unwrap();
        bytes
    }

    #[test]
    fn captures_greenshot_png_as_the_standard_protocol_format() {
        let image = png();
        let capture = normalize_captured(vec![
            ClipboardData::Text("caption".into()),
            ClipboardData::Special((PNG_FORMAT.into(), image.clone())),
        ]);
        assert!(
            matches!(&capture[..], [ClipboardData::Text(text), ClipboardData::Image(ImageData::Png(bytes))]
            if text == "caption" && bytes.as_ref() == image.as_slice())
        );
        assert_eq!(
            normalize_captured(vec![
                ClipboardData::Image(ImageData::png(image.clone().into())),
                ClipboardData::Special((PNG_FORMAT.into(), image)),
            ])
            .len(),
            1
        );
    }

    #[test]
    fn publishes_both_png_names_and_a_bitmap_with_original_alpha() {
        let image = png();
        let mut received = vec![ClipboardData::Image(ImageData::png(image.clone().into()))];
        prepare_received(&mut received);
        assert!(
            matches!(&received[..], [ClipboardData::Special((name, original)),
            ClipboardData::Image(ImageData::Rgba(bitmap)), ClipboardData::Image(ImageData::Png(bytes))]
            if name == PNG_FORMAT && original == &image && bytes.as_ref() == image.as_slice()
                && bitmap.width == 1 && bitmap.height == 1 && bitmap.bytes.as_ref() == [13, 37, 91, 128])
        );
    }
}
