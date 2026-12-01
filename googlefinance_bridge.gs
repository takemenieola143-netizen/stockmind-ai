/**
 * StockMind Google Sheets observation bridge.
 * Bind this script to a Google Sheet with a tab named "Quotes".
 * Columns (row 1): Symbol, Category, Action, Entry, Stop, Target,
 * Price, Volume, UpdatedAt, SignalTime, Eligible
 *
 * Price and Volume cells may use GOOGLEFINANCE formulas, e.g.
 * =GOOGLEFINANCE("NSE:"&A2,"price")
 * =GOOGLEFINANCE("NSE:"&A2,"volume")
 *
 * Set Script Property STOCKMIND_BRIDGE_KEY to a long random value.
 * Deploy as Web app, execute as yourself, access: Anyone with link.
 * Keep the URL and key private; store the full URL including ?key=... as
 * GitHub Actions repository secret GOOGLEFINANCE_FEED_URL.
 *
 * This returns delayed informational observations, not executable prices.
 */
function doGet(e) {
  const expected = PropertiesService.getScriptProperties().getProperty("STOCKMIND_BRIDGE_KEY");
  const supplied = e && e.parameter ? e.parameter.key : "";
  if (!expected || supplied !== expected) {
    return ContentService.createTextOutput(JSON.stringify({error:"unauthorized"}))
      .setMimeType(ContentService.MimeType.JSON);
  }
  const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheetByName("Quotes");
  if (!sheet) {
    return ContentService.createTextOutput(JSON.stringify({error:"Quotes tab missing"}))
      .setMimeType(ContentService.MimeType.JSON);
  }
  const values = sheet.getDataRange().getValues();
  if (values.length < 2) {
    return ContentService.createTextOutput(JSON.stringify({
      provider:"Google Finance via Google Sheets",
      mode:"delayed_observation_only",
      disclaimer:"Informational delayed observations; not executable prices.",
      events:[]
    })).setMimeType(ContentService.MimeType.JSON);
  }
  const headers = values[0].map(v => String(v).trim());
  const idx = name => headers.indexOf(name);
  const required = ["Symbol","Category","Action","Entry","Stop","Target","Price","Volume","UpdatedAt","SignalTime","Eligible"];
  const missing = required.filter(name => idx(name) < 0);
  if (missing.length) {
    return ContentService.createTextOutput(JSON.stringify({error:"Missing columns: "+missing.join(", ")}))
      .setMimeType(ContentService.MimeType.JSON);
  }
  const events = values.slice(1).filter(r => r[idx("Symbol")]).map((r,i) => {
    const updated = r[idx("UpdatedAt")] instanceof Date ? r[idx("UpdatedAt")].toISOString() : String(r[idx("UpdatedAt")]);
    const signal = r[idx("SignalTime")] instanceof Date ? r[idx("SignalTime")].toISOString() : String(r[idx("SignalTime")]);
    const symbol = String(r[idx("Symbol")]).trim().toUpperCase();
    return {
      id: [symbol, updated, String(r[idx("Action")]).toUpperCase()].join(":"),
      time: updated,
      signal_time: signal,
      verified: true,
      eligible: String(r[idx("Eligible")]).toUpperCase() === "TRUE" || r[idx("Eligible")] === true,
      source: "Google Finance delayed observation via Google Sheets",
      category: String(r[idx("Category")]).trim().toLowerCase(),
      symbol: symbol,
      action: String(r[idx("Action")]).trim().toUpperCase(),
      entry_price: Number(r[idx("Entry")]),
      stop: Number(r[idx("Stop")]),
      target: Number(r[idx("Target")]),
      price: Number(r[idx("Price")]),
      volume: Number(r[idx("Volume")]),
      session_close: false
    };
  }).filter(x => x.time && x.signal_time && Number.isFinite(x.price) && x.price > 0);
  return ContentService.createTextOutput(JSON.stringify({
    verified:true,
    provider:"Google Finance via Google Sheets",
    mode:"delayed_observation_only",
    disclaimer:"Delayed informational observations; not executable prices or proof of intraday fills.",
    events:events
  })).setMimeType(ContentService.MimeType.JSON);
}
