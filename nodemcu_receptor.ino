/*
  Receptor de códigos del detector LEGO (ESP8266 NodeMCU) — WiFi + Google Sheets

  Recibe un número desde la laptop (UDP puerto 4210, o por USB a 115200):
    0 = prueba de conexión (contesta PONG)
    1 = pieza AZUL incorrecta
    2 = pieza VERDE incorrecta
    3 = pieza AMARILLA incorrecta

  Por cada pieza INCORRECTA, la NodeMCU agrega una fila a Google Sheets:
    Fecha | Hora | Color
  La fecha y hora se toman de internet (NTP) en el momento en que llega la pieza.

  Placa en Arduino IDE: "NodeMCU 1.0 (ESP-12E Module)"
  OJO: el ESP8266 solo se conecta a redes de 2.4 GHz (no 5 GHz).
*/

#include <ESP8266WiFi.h>
#include <ESP8266mDNS.h>
#include <ESP8266HTTPClient.h>
#include <WiFiClientSecureBearSSL.h>
#include <WiFiUdp.h>
#include <time.h>

// ------------------------- CONFIGURACIÓN -------------------------
const char* RED        = "Robotry2";
const char* CLAVE_WIFI = "20262026";

// URL de la "Aplicación web" de Apps Script (termina en /exec)
const char* URL_SCRIPT = "https://script.google.com/macros/s/AKfycbyY_AgGH-abvCiCzeWVA9bFPAvASUlvGBYmNe08-GUo19IrVzidZwzrcbd6xv8Colxs/exec";
// Debe ser igual a CLAVE en el Apps Script (evita que otros escriban en tu hoja)
const char* CLAVE_HOJA = "robotio2026";

// Zona horaria de Mazatlán / Sinaloa: UTC-7 todo el año (sin horario de verano)
const char* ZONA_HORARIA = "MST7";

const char* NOMBRE_EN_RED = "detector-lego";   // -> detector-lego.local
const unsigned int PUERTO_UDP = 4210;          // igual que PUERTO_UDP en envio_esp.py
// ------------------------------------------------------------------

const int LED = LED_BUILTIN;   // LED azul de la placa (D4). Se enciende con LOW.

WiFiUDP udp;
String bufferSerie = "";
bool respuestaPorUDP = false;
IPAddress ipLaptop;              // a quién avisar el resultado del envío a Sheets
uint16_t puertoLaptop = 0;

unsigned long totalAzul = 0, totalVerde = 0, totalAmarillo = 0;

// ---------- Cola de filas pendientes para Google Sheets ----------
struct Registro {
  char color[10];
  char fecha[11];   // AAAA-MM-DD
  char hora[9];     // HH:MM:SS
  uint8_t intentos;
};

const int TAM_COLA = 20;
Registro cola[TAM_COLA];
int inicioCola = 0, cantidadCola = 0;
unsigned long proximoIntento = 0;
const int MAX_INTENTOS = 3;


// Manda texto al Monitor Serie y, si se puede, a la laptop por UDP
void avisar(const String& texto) {
  Serial.println(texto);
  if (puertoLaptop != 0) {
    udp.beginPacket(ipLaptop, puertoLaptop);
    udp.print(texto);
    udp.endPacket();
  }
}


void responder(const String& texto) {
  Serial.println(texto);
  if (respuestaPorUDP) {
    udp.beginPacket(udp.remoteIP(), udp.remotePort());
    udp.print(texto);
    udp.endPacket();
  }
}


void parpadear(int veces) {
  for (int i = 0; i < veces; i++) {
    digitalWrite(LED, LOW);   delay(120);
    digitalWrite(LED, HIGH);  delay(120);
  }
}


bool horaLista() {
  return time(nullptr) > 1700000000;   // ya se sincronizó con internet
}


// Guarda la pieza en la cola con la fecha y hora de ESTE momento
void encolar(const char* color) {
  if (cantidadCola == TAM_COLA) {
    avisar("COLA LLENA: se descarta el registro mas viejo");
    inicioCola = (inicioCola + 1) % TAM_COLA;
    cantidadCola--;
  }
  Registro& r = cola[(inicioCola + cantidadCola) % TAM_COLA];
  strncpy(r.color, color, sizeof(r.color) - 1);
  r.color[sizeof(r.color) - 1] = '\0';
  r.intentos = 0;

  if (horaLista()) {
    time_t ahora = time(nullptr);
    struct tm* t = localtime(&ahora);
    strftime(r.fecha, sizeof(r.fecha), "%Y-%m-%d", t);
    strftime(r.hora, sizeof(r.hora), "%H:%M:%S", t);
  } else {
    r.fecha[0] = '\0';   // sin hora de internet: el Apps Script pone la suya
    r.hora[0] = '\0';
  }
  cantidadCola++;
}


bool enviarASheets(const Registro& r) {
  std::unique_ptr<BearSSL::WiFiClientSecure> cliente(new BearSSL::WiFiClientSecure);
  cliente->setInsecure();   // no valida el certificado (suficiente para este uso)

  HTTPClient http;
  http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);   // Apps Script redirige
  http.setTimeout(15000);

  String url = String(URL_SCRIPT) + "?clave=" + CLAVE_HOJA + "&color=" + r.color;
  if (r.fecha[0] != '\0') {
    url += String("&fecha=") + r.fecha + "&hora=" + r.hora;
  }

  if (!http.begin(*cliente, url)) {
    Serial.println("No se pudo iniciar la conexion HTTPS");
    return false;
  }
  int codigo = http.GET();
  String respuesta = (codigo > 0) ? http.getString() : http.errorToString(codigo);
  http.end();
  respuesta.trim();

  Serial.printf("Sheets -> HTTP %d: %s\n", codigo, respuesta.c_str());
  return codigo == 200 && respuesta.startsWith("OK");
}


// Envía la fila más vieja de la cola (una por vuelta del loop)
void atenderCola() {
  if (cantidadCola == 0 || millis() < proximoIntento) return;
  if (WiFi.status() != WL_CONNECTED) return;

  Registro& r = cola[inicioCola];
  digitalWrite(LED, LOW);                 // LED encendido mientras envía
  bool ok = enviarASheets(r);
  digitalWrite(LED, HIGH);

  if (ok) {
    avisar(String("SHEETS OK: ") + r.color + " " + r.fecha + " " + r.hora);
  } else {
    r.intentos++;
    if (r.intentos < MAX_INTENTOS) {
      avisar(String("SHEETS ERROR, reintento ") + r.intentos + ": " + r.color);
      proximoIntento = millis() + 5000UL * r.intentos;
      return;                             // se queda en la cola
    }
    avisar(String("SHEETS FALLO, se descarta: ") + r.color + " " + r.hora);
  }
  inicioCola = (inicioCola + 1) % TAM_COLA;
  cantidadCola--;
}


void procesarCodigo(int codigo) {
  const char* color = nullptr;

  switch (codigo) {
    case 0:
      responder("PONG");
      return;
    case 1:
      color = "AZUL";
      totalAzul++;
      // TODO: acción física para pieza azul (servo, relevador, buzzer...)
      break;
    case 2:
      color = "VERDE";
      totalVerde++;
      // TODO: acción física para pieza verde
      break;
    case 3:
      color = "AMARILLO";
      totalAmarillo++;
      // TODO: acción física para pieza amarilla
      break;
    default:
      responder("CODIGO DESCONOCIDO: " + String(codigo));
      return;
  }

  encolar(color);   // primero se guarda la hora; el envío a Sheets va después
  responder(String("RECIBIDO ") + codigo + " " + color + " (en cola: " + cantidadCola + ")");
  parpadear(codigo);
}


void conectarWiFi() {
  WiFi.mode(WIFI_STA);
  WiFi.hostname(NOMBRE_EN_RED);
  WiFi.begin(RED, CLAVE_WIFI);
  Serial.print("Conectando a ");
  Serial.print(RED);

  while (WiFi.status() != WL_CONNECTED) {
    digitalWrite(LED, !digitalRead(LED));   // LED parpadea mientras conecta
    delay(300);
    Serial.print(".");
  }
  digitalWrite(LED, HIGH);

  Serial.println();
  Serial.print("Conectada. IP: ");
  Serial.println(WiFi.localIP());

  if (MDNS.begin(NOMBRE_EN_RED)) {
    Serial.printf("Nombre en la red: %s.local\n", NOMBRE_EN_RED);
  }
  udp.begin(PUERTO_UDP);
  Serial.printf("Escuchando UDP en el puerto %u\n", PUERTO_UDP);
}


void sincronizarHora() {
  configTime(ZONA_HORARIA, "pool.ntp.org", "time.google.com");
  Serial.print("Obteniendo hora de internet");
  unsigned long limite = millis() + 15000;
  while (!horaLista() && millis() < limite) {
    delay(300);
    Serial.print(".");
  }
  Serial.println();
  if (horaLista()) {
    time_t ahora = time(nullptr);
    char texto[25];
    strftime(texto, sizeof(texto), "%Y-%m-%d %H:%M:%S", localtime(&ahora));
    Serial.printf("Hora local: %s\n", texto);
  } else {
    Serial.println("Sin hora de internet aun: el Apps Script pondra la suya");
  }
}


void setup() {
  Serial.begin(115200);
  pinMode(LED, OUTPUT);
  digitalWrite(LED, HIGH);
  delay(200);
  Serial.println();
  Serial.println("NodeMCU receptor del detector LEGO (WiFi + Google Sheets)");
  conectarWiFi();
  sincronizarHora();
  parpadear(3);
  Serial.println("Lista.");
}


void loop() {
  MDNS.update();

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi perdido, reconectando...");
    conectarWiFi();
  }

  // ---- Mensajes por WiFi (UDP) desde la laptop ----
  int tam = udp.parsePacket();
  if (tam > 0) {
    char paquete[16];
    int n = udp.read(paquete, sizeof(paquete) - 1);
    paquete[n > 0 ? n : 0] = '\0';
    respuestaPorUDP = true;
    ipLaptop = udp.remoteIP();
    puertoLaptop = udp.remotePort();
    procesarCodigo(atoi(paquete));
  }

  // ---- Mensajes por USB (para probar desde el Monitor Serie) ----
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      bufferSerie.trim();
      if (bufferSerie.length() > 0) {
        respuestaPorUDP = false;
        procesarCodigo(bufferSerie.toInt());
      }
      bufferSerie = "";
    } else if (bufferSerie.length() < 10) {
      bufferSerie += c;
    }
  }

  // ---- Enviar a Google Sheets lo pendiente ----
  atenderCola();
}
