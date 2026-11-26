/**
 * Recibe las piezas INCORRECTAS que envía la NodeMCU y las guarda en la hoja.
 *
 * Columnas:  Fecha | Hora | Color
 *
 * Se pega en: tu hoja de Google > Extensiones > Apps Script
 * y se publica como "Aplicación web" (ver instrucciones).
 *
 * Prueba desde el navegador (cambia TU_URL):
 *   TU_URL?clave=robotio2026&color=AZUL
 */

const CLAVE = "robotio2026";          // igual que CLAVE_HOJA en el sketch
const NOMBRE_PESTANA = "";            // vacío = la primera pestaña; o pon "Hoja 1"
const COLORES_VALIDOS = ["AZUL", "VERDE", "AMARILLO"];

function doGet(e) {
  const p = (e && e.parameter) || {};

  if (p.clave !== CLAVE) return salida("ERROR clave incorrecta");

  const color = String(p.color || "").toUpperCase().trim();
  if (COLORES_VALIDOS.indexOf(color) === -1) return salida("ERROR color no valido: " + color);

  // Fecha y hora de la NodeMCU; si no llegan, se usa la hora de Google
  let fecha = p.fecha || "";
  let hora = p.hora || "";
  if (!/^\d{4}-\d{2}-\d{2}$/.test(fecha) || !/^\d{2}:\d{2}:\d{2}$/.test(hora)) {
    const ahora = new Date();
    const zona = Session.getScriptTimeZone();
    fecha = Utilities.formatDate(ahora, zona, "yyyy-MM-dd");
    hora = Utilities.formatDate(ahora, zona, "HH:mm:ss");
  }

  const lock = LockService.getScriptLock();   // evita choques si llegan dos a la vez
  lock.waitLock(10000);
  try {
    const libro = SpreadsheetApp.getActiveSpreadsheet();
    const hoja = NOMBRE_PESTANA ? libro.getSheetByName(NOMBRE_PESTANA) : libro.getSheets()[0];
    if (!hoja) return salida("ERROR no existe la pestaña " + NOMBRE_PESTANA);

    if (hoja.getLastRow() === 0) {
      hoja.appendRow(["Fecha", "Hora", "Color"]);
      hoja.getRange("A1:C1").setFontWeight("bold");
    }
    hoja.appendRow([fecha, hora, color]);
  } finally {
    lock.releaseLock();
  }

  return salida("OK " + color + " " + fecha + " " + hora);
}

function salida(texto) {
  return ContentService.createTextOutput(texto).setMimeType(ContentService.MimeType.TEXT);
}
