// SMAP Enhanced L3 Soil Moisture (9 km) — weekly mean composites over a date range
// Weeks always restart at day 1 of each calendar month (trailing week per
// month is shorter, never longer, than weekDays).
// Combines both AM (descending, ~6am) and PM (ascending, ~6pm) passes.
// Dataset: NASA/SMAP/SPL3SMP_E/006 (2023-12-04 onward)
// For dates before 2023-12-04, swap in NASA/SMAP/SPL3SMP_E/005 instead (2015 to 2023-12).

var startDate = '2022-01-01'; // will be snapped down to day 1 of its month
var endDate   = '2023-12-31';
var weekDays  = 7;            // window length in days; change to reslice differently

var collection = ee.ImageCollection('NASA/SMAP/SPL3SMP_E/005');

// Merge AM (descending) and PM (ascending) passes into one collection so both
// contribute equally to the weekly mean, instead of only ever using one pass.
var collectionAM = collection.select('soil_moisture_am')
  .map(function (img) {
    return img.rename('soil_moisture').copyProperties(img, ['system:time_start']);
  });
var collectionPM = collection.select('soil_moisture_pm')
  .map(function (img) {
    return img.rename('soil_moisture').copyProperties(img, ['system:time_start']);
  });
var collectionAll = collectionAM.merge(collectionPM);

// Antimeridian-safe AND pole-safe extent.
// SMAP has a real ~400 km pole hole near +-85.044 deg; a rectangle touching
// the exact poles (-90/90) fails to transform.
var globalExtent = ee.Geometry.Rectangle([-180, -85, 180, 85], null, false);

var visParams = {
  min: 0,
  max: 0.5,
  palette: ['f2e0b1', 'c9d98c', '78b86f', '3f9bb0', '17537d']
  // dry (beige) -> vegetated/moist (green) -> saturated (blue)
};

// Snaps any date down to the first day of its month (UTC).
function snapToMonthStart(dateStr) {
  var d = new Date(dateStr + 'T00:00:00Z');
  return new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth(), 1));
}

// Builds week windows that always restart at day 1 of each calendar month.
// The trailing window of a month is clipped to the month's actual end, so it
// will typically be shorter than weekDays (never longer). Also clips to
// endDate overall. All arithmetic is done in UTC to avoid browser-timezone
// day-shift bugs.
function buildMonthlyWeekWindows(startStr, endStr, stepDays) {
  var windows = [];
  var limit = new Date(endStr + 'T00:00:00Z');
  var monthCursor = snapToMonthStart(startStr);

  while (monthCursor < limit) {
    var monthEnd = new Date(Date.UTC(
      monthCursor.getUTCFullYear(), monthCursor.getUTCMonth() + 1, 1
    ));
    var weekCursor = new Date(monthCursor.getTime());

    while (weekCursor < monthEnd && weekCursor < limit) {
      var winStart = new Date(weekCursor.getTime());
      var winEnd = new Date(weekCursor.getTime() + stepDays * 24 * 60 * 60 * 1000);
      if (winEnd > monthEnd) winEnd = monthEnd; // reset at month boundary
      if (winEnd > limit) winEnd = limit;        // respect overall endDate
      windows.push({
        start: winStart.toISOString().slice(0, 10),
        end: winEnd.toISOString().slice(0, 10)
      });
      weekCursor = new Date(weekCursor.getTime() + stepDays * 24 * 60 * 60 * 1000);
    }
    monthCursor = monthEnd;
  }
  return windows;
}

var weekWindows = buildMonthlyWeekWindows(startDate, endDate, weekDays);

Map.setCenter(0, 5, 2);

weekWindows.forEach(function (win) {
  var start = ee.Date(win.start);
  var end = ee.Date(win.end);

  var image = collectionAll
    .filterDate(start, end)
    .mean()
    .clip(globalExtent)
    .toFloat();

  var label = win.start + 'U' + win.end;

  // Map.addLayer(image, visParams, 'SMAP SM 9km ' + label);

  Export.image.toDrive({
    image: image,
    description: 'SMAP_SM_9km_7d_' + label.replace(/-/g, ''),
    folder: 'SMAP_SM_9km_Weekly',
    fileNamePrefix: 'SMAP_SM_9km_7d_' + label.replace(/-/g, ''),
    region: globalExtent,
    scale: 9000,
    crs: 'EPSG:4326',
    maxPixels: 1e13,
    fileFormat: 'GeoTIFF',
    formatOptions: { cloudOptimized: true }
  });
});print("hello")