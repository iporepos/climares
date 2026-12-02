/**
 * Export global monthly NDVI or EVI (MODIS MOD13A3, ~1km) as GeoTIFF, for
 * an arbitrary list of year/month pairs, in one run.
 *
 * Paste into the GEE Code Editor: https://code.earthengine.google.com
 *
 * Keeps the source product's own encoding -- int16, scale factor 0.0001,
 * fill value -3000 -- matching MOD13A3's native convention for both
 * NDVI and EVI. No rescaling, no extra precision loss.
 *
 * Usage: set BAND to 'NDVI' or 'EVI', fill in MONTHS below, click "Run".
 * This queues one export task per month in the "Tasks" tab -- each still
 * needs to be started manually (the Code Editor doesn't auto-start tasks,
 * and there's no bulk "run all" button, so click through them one by one).
 *
 * Note: GEE's GeoTIFF export does not embed a NoData tag in the file
 * metadata -- masked pixels are written as FILL_VALUE. Tag it explicitly
 * after download if your tools need it, e.g.:
 *   gdal_edit.py -a_nodata -3000 NDVI_202006.tif
 */

// ---------------- CONFIG ----------------
var BAND = 'NDVI';   // 'NDVI' or 'EVI'
var YEARS = [2017];   // <-- just list the years you want
var MONTHS_TO_INCLUDE = [1,2,3,4,5,6,7,8,9,10,11,12]; // subset if you don't want all 12

var MONTHS = [];
YEARS.forEach(function(year) {
  MONTHS_TO_INCLUDE.forEach(function(month) {
    MONTHS.push({year: year, month: month});
  });
});

var CRS = 'EPSG:4326';
var SCALE_M = 1000;
var APPLY_QA_MASK = true;     // drop bad-quality pixels via SummaryQA
var FILL_VALUE = -3000;       // MOD13A3's own fill value convention
var DRIVE_FOLDER = 'MOD13A3_' + BAND + '_monthly';
// -----------------------------------------

var collectionAll = ee.ImageCollection('MODIS/061/MOD13A3');
var world = ee.Geometry.Rectangle([-180, -90, 180, 90], null, false);

function pad(n) {
  return n < 10 ? '0' + n : '' + n;
}

function maskQA(img) {
  var qa = img.select('SummaryQA');
  var good = qa.eq(0).or(qa.eq(1));  // 0 = good, 1 = marginal
  return img.updateMask(good);
}

MONTHS.forEach(function(entry) {
  var year = entry.year;
  var month = entry.month;

  var start = ee.Date.fromYMD(year, month, 1);
  var end = start.advance(1, 'month');

  var monthly = collectionAll.filterDate(start, end);
  print('Images found for ' + year + '-' + pad(month) + ':', monthly.size());

  var img = ee.Image(monthly.first());

  if (APPLY_QA_MASK) {
    img = maskQA(img);
  }

  var out = img.select(BAND)
    .toInt16()
    .unmask(FILL_VALUE, false);

  var fname = BAND + '_' + year + pad(month);

  Map.addLayer(
    out,
    {min: -2000, max: 10000, palette: ['a50026', 'ffffbf', '1a9850']},
    fname,
    false  // off by default so many layers don't clutter the map
  );

  Export.image.toDrive({
    image: out,
    description: fname,
    folder: DRIVE_FOLDER,
    fileNamePrefix: fname,
    region: world,
    scale: SCALE_M,
    crs: CRS,
    maxPixels: 1e13,
    fileFormat: 'GeoTIFF'
  });
});

Map.setCenter(0, 20, 2);