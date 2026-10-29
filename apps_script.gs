/**
 * Google Apps Script untuk rekap nota.
 *
 * Cara pakai:
 *  1. Buka Google Sheet tujuan > menu Extensions > Apps Script.
 *  2. Hapus isi Code.gs, tempel seluruh file ini.
 *  3. Ganti SECRET di bawah dengan kata rahasia pilihanmu.
 *  4. Deploy > New deployment > Select type: Web app.
 *       - Description: rekap nota
 *       - Execute as: Me
 *       - Who has access: Anyone
 *     Klik Deploy, lalu salin "Web app URL".
 *  5. Buka url itu di browser; kalau muncul {"ok":true} berarti berhasil.
 *  6. Masukkan URL ke APPS_SCRIPT_URL dan SECRET ke APPS_SCRIPT_SECRET di .env.
 *
 * Ada dua tab:
 *  - "Rekap": hasil matching lengkap (dengan kode produk + kategori).
 *  - "Lib"  : barang belanja saja (tanpa kode/kategori).
 */

const SECRET = "GANTI_DENGAN_SECRET_RAHASIA";
const SHEET_TAB = "Rekap";
const HEADER = ["Tanggal", "Kode Produk", "Qty base", "UOM Aktual", "Price", "Nama Nota"];
const SHEET_TAB_LIB = "Lib";
const HEADER_LIB = ["Tanggal", "Nama Barang", "Qty", "Harga Satuan", "Total"];

function tabConfig_(tab) {
  if (tab === SHEET_TAB_LIB) return { tab: SHEET_TAB_LIB, header: HEADER_LIB };
  return { tab: SHEET_TAB, header: HEADER };
}

function getSheet_(tab) {
  var config = tabConfig_(tab);
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  var sh = ss.getSheetByName(config.tab);
  if (!sh) sh = ss.insertSheet(config.tab);
  if (sh.getLastRow() === 0) sh.appendRow(config.header);
  return sh;
}

function json_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}

function doGet() {
  getSheet_(SHEET_TAB);
  getSheet_(SHEET_TAB_LIB);
  return json_({ ok: true, mode: "rekap-nota", tabs: [SHEET_TAB, SHEET_TAB_LIB] });
}

function doPost(e) {
  try {
    var body = JSON.parse(e.postData.contents);
    if (body.secret !== SECRET) {
      return json_({ ok: false, error: "unauthorized" });
    }
    var tab = body.tab || SHEET_TAB;
    if (tab !== SHEET_TAB && tab !== SHEET_TAB_LIB) {
      return json_({ ok: false, error: "tab tidak dikenal: " + tab });
    }
    var rows = body.rows || [];
    if (rows.length > 0) {
      var sh = getSheet_(tab);
      var width = tabConfig_(tab).header.length;
      sh.getRange(sh.getLastRow() + 1, 1, rows.length, width).setValues(rows);
    }
    return json_({ ok: true, count: rows.length, tab: tab });
  } catch (err) {
    return json_({ ok: false, error: String(err) });
  }
}
