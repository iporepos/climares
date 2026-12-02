/**
 * MOD16A2GF (v061, year-end gap-filled) monthly ET/PET, aggregated from
 * 8-day composites and resampled to a configurable resolution, exported
 * to Google Drive - run for every full calendar year listed in YEARS.
 *
 * Set scaleMeters below to choose the output resolution (e.g. 1000 for
 * 1 km or 10000 for 10 km); the export filenames and internal pixel-count
 * safety margin adjust automatically - no other edits needed.
 *
 * Uses the gap-filled product (MOD16A2GF) rather than the plain MOD16A2:
 * MOD16A2 only covers 2021 onward and can have real per-period gaps;
 * MOD16A2GF covers 2000-01-01 through 2025-12-27 and has cloud/quality
 * gaps filled in during end-of-year reprocessing, so it's the right choice
 * for a long, multi-year time series like this one. Coverage note: since
 * the gap-filled product is only produced once a year is complete, the
 * final (most recent) year in that window may lag - check the dataset's
 * current end date in the Earth Engine catalog before relying on it.
 *
 * For each year in YEARS, for each of its 12 calendar months:
 *   1. Sum all 8-day MOD16A2GF composites that fall in that month (native
 *      500 m grid) -> a monthly total.
 *   2. Aggregate 500 m -> scaleMeters via mean (reduceResolution), keeping
 *      the collection's native (sinusoidal) projection.
 *   3. Export one GeoTIFF per band per month, named with the resolution
 *      and a plain "YYYY-MM" suffix (e.g. MOD16A2GF_ET_10km_monthly_2022-01,
 *      or MOD16A2GF_ET_1km_monthly_2022-01 if scaleMeters = 1000).
 *
 * DATA TYPE NOTES (read before changing bands/years):
 * - MOD16A2GF ET/PET are natively signed 16-bit integers, same encoding as
 *   the non-gap-filled MOD16A2 product; the pixel values returned by
 *   ee.Image are the RAW (unscaled) integers - GEE does not pre-multiply
 *   by the product's 0.1 scale factor. That's why an 8-day raw value tops
 *   out around 300 and a monthly sum (~4 composites) tops out around
 *   1200-1600, matching the visParams below (physical units = raw * 0.1 mm).
 * - Summing raw Int16 values across a single month (max ~5 composites)
 *   stays well within Int16 range (max ~32700 per composite) - not a
 *   realistic overflow case.
 * - reduceResolution's mean() reducer *does* produce fractional results
 *   (e.g. averaging four raw integers rarely divides evenly). Rounding
 *   before casting to Int16 keeps this lossless relative to the source's
 *   own precision (1 raw unit = 0.1 mm) instead of truncating silently.
 * - Casting straight to Float32 (the original .toFloat()) doubles file
 *   size for no precision benefit once the value is rounded to an integer
 *   grid anyway.
 * - NODATA_VALUE (-32768) is the one Int16 value outside the band's real
 *   data range, used as a dedicated "no data" sentinel: masked pixels are
 *   unmasked to it before export and it's registered as the GeoTIFF nodata
 *   tag via formatOptions, so GIS tools recognize it on load.
 *
 * NOTE ON COVERAGE: MOD16A2GF v061 spans 2000-01-01 to 2025-12-27 (verify
 * the current end date in the Earth Engine catalog page, as it's extended
 * periodically). Years fully outside that range will simply produce empty
 * exports for every month - the same nImages check below still catches
 * that case.
 *
 * UNITS (read before using these files - not stored in the GeoTIFF itself):
 * - Every exported pixel is a RAW Int16, still on MOD16A2GF's native
 *   encoding. Multiply by 0.1 to get physical units:
 *     raw_value * 0.1 = ET (or PET) in kg/m^2 for that month
 *                      = mm of water depth for that month (kg/m^2 and
 *                        mm are numerically equivalent for water)
 *   e.g. a stored value of 850 means 85.0 mm for that month. NODATA_VALUE
 *   pixels (-32768) are not data and must be excluded before any math.
 * - Spatial resolution (scaleMeters / resolutionLabel) does NOT change
 *   these units. The reduceResolution step uses mean(), which averages an
 *   already area-normalized quantity (depth per unit area) - so a 10 km
 *   pixel's value is the spatial average monthly depth over that larger
 *   area, same units as a 1 km pixel, just spatially smoother. It is not
 *   a sum over sub-pixels, which would have made the value grow with
 *   coarser resolution.
 * - "Monthly" here means "the sum of every 8-day composite whose period
 *   START date falls inside that calendar month" - not a true calendar
 *   fraction-weighted total. Since 8-day periods don't align with month
 *   boundaries, a period starting May 30 is counted entirely in May, and
 *   June's total will be missing those first ~6 days that period covered
 *   with no compensation. This is a known limitation of naive 8-day ->
 *   monthly aggregation, usually small relative to MOD16's own
 *   measurement uncertainty, but worth knowing before doing tight
 *   month-to-month comparisons or water-balance closure checks.
 */

// ---------------------------------------------------------------------
// Configuration
// ---------------------------------------------------------------------

var years = [2021]; // one full Jan-Dec export batch per year
var addToMap = false; // set false to skip adding layers, export tasks only
var region = ee.Geometry.Rectangle([-180, -85, 180, 85], null, false);
var bands = ['ET', 'PET'];

// Output pixel size in meters. Pick one - naming and the reduceResolution
// aggregation below adjust automatically:
//   1000  -> "1km" files,  ~1.5 GB/band/month uncompressed, ~757M px/band
//   10000 -> "10km" files, ~15 MB/band/month uncompressed, ~7.6M px/band
var scaleMeters = 10000;

// Derived label used in every export filename, e.g. 1000 -> "1km",
// 10000 -> "10km". No manual renaming needed when scaleMeters changes.
var resolutionLabel = (scaleMeters / 1000) + 'km';

// Sentinel value written into Drive-exported GeoTIFFs for masked/invalid
// pixels. Must stay inside Int16 range (-32768..32767) and outside the
// realistic data range (0..~1600 for a monthly ET/PET sum).
var NODATA_VALUE = -32768;

var visParams = {
  ET: {min: 0, max: 1200, palette: ['ffffff', 'fcd163', '99b718', '66a000', '3e8601', '207401', '056201', '004c00', '011301']},
  PET: {min: 0, max: 2000, palette: ['5e4fa2', '3288bd', '66c2a5', 'abdda4', 'e6f598', 'ffffbf', 'fee08b', 'fdae61', 'f46d43', 'd53e4f', '9e0142']}
};

// ---------------------------------------------------------------------
// Shared setup, computed once regardless of how many years we process.
// ---------------------------------------------------------------------

var source = ee.ImageCollection('MODIS/061/MOD16A2GF').select(bands);
var nativeProjection = source.first().projection();

// Resolve the CRS to a plain string once, client-side. Export.image.toDrive
// expects "crs" as a string (e.g. 'SR-ORG:6974'); passing the ee.Projection
// object itself is not the documented usage and can produce an export task
// with an unintended/undefined CRS.
var nativeCrs = nativeProjection.crs().getInfo();

// reduceResolution's maxPixels caps how many native (500 m) input pixels
// can feed one output pixel. That count is (scaleMeters / 500)^2 - e.g.
// 4 for 1km, 400 for 10km. We compute it from scaleMeters with a 4x
// safety margin so this stays correct if scaleMeters changes later,
// instead of hardcoding a number tied to one specific resolution.
var reduceResolutionMaxPixels = Math.pow(Math.ceil(scaleMeters / 500), 2) * 4;

if (addToMap) {
  Map.setCenter(0, 0, 2);
}

// ---------------------------------------------------------------------
// Build and export the 12 monthly images for a single calendar year.
// ---------------------------------------------------------------------

function exportYear(year) {
  var yearStart = ee.Date.fromYMD(year, 1, 1);
  var monthOffsets = ee.List.sequence(0, 11); // 12 calendar months

  var monthly = ee.ImageCollection(monthOffsets.map(function (offset) {
    var monthStart = yearStart.advance(offset, 'month');
    var monthEnd = monthStart.advance(1, 'month');

    // Sum all 8-day composites overlapping this calendar month. Pixels
    // masked in every contributing image stay masked here; we resolve
    // that to NODATA_VALUE later, right before export.
    var monthAgg = source.filterDate(monthStart, monthEnd).sum()
      .setDefaultProjection(nativeProjection);

    // Aggregate 500 m -> scaleMeters by averaging the native pixels under
    // each output pixel (up to reduceResolutionMaxPixels of them, sized
    // for the chosen resolution above).
    var monthAggResampled = monthAgg
      .reduceResolution({reducer: ee.Reducer.mean(), maxPixels: reduceResolutionMaxPixels})
      .reproject({crs: nativeProjection, scale: scaleMeters});

    var suffix = monthStart.format('YYYY-MM');

    // Track how many 8-day composites actually fed into this month. If a
    // month has zero contributing images (a real gap in the MOD16A2
    // record), .sum() collapses to an image with no bands at all, and
    // .select(band) on it fails with "Image with no bands". We detect
    // that case client-side below and skip the month instead of crashing.
    var nImages = source.filterDate(monthStart, monthEnd).size();

    return monthAggResampled
      .set('suffix', suffix)
      .set('nImages', nImages)
      .set('system:time_start', monthStart.millis());
  }));

  var suffixes = monthly.aggregate_array('suffix').getInfo();
  var imageCounts = monthly.aggregate_array('nImages').getInfo();
  var imageList = monthly.toList(monthly.size());

  for (var i = 0; i < suffixes.length; i++) {
    var suffix = suffixes[i];

    if (imageCounts[i] === 0) {
      print('Skipping ' + suffix + ': no MOD16A2GF composites found for this month.');
      continue;
    }

    var image = ee.Image(imageList.get(i));

    bands.forEach(function (band) {
      var name = 'MOD16A2GF_' + band + '_' + resolutionLabel + '_monthly_' + suffix;

      // Round the averaged value back onto the source's native integer
      // grid, replace masked pixels with the nodata sentinel, then cast
      // to signed 16-bit for a lossless, half-the-size-of-Float32 export.
      var exportImage = image
        .select(band)
        .round()
        .unmask(NODATA_VALUE)
        .toInt16();

      Export.image.toDrive({
        image: exportImage,
        description: name,
        folder: 'MOD16A2GF_exports',
        fileNamePrefix: name,
        region: region,
        scale: scaleMeters,
        crs: nativeCrs,
        maxPixels: 1e13,
        formatOptions: {
          cloudOptimized: true,
          noData: NODATA_VALUE
        }
      });

      if (addToMap) {
        // Map display uses the pre-nodata image so masked areas render
        // transparent instead of as a solid nodata-colored block.
        Map.addLayer(image.select(band), visParams[band], name);
      }
    });
  }
}

// ---------------------------------------------------------------------
// Run the full pipeline for every requested year.
// ---------------------------------------------------------------------

years.forEach(exportYear);