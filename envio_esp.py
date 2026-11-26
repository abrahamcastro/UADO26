"""
Envío de códigos a la ESP8266 NodeMCU cuando una pieza está INCORRECTA.

Códigos:  AZUL = 1, VERDE = 2, AMARILLO = 3
Se manda el número seguido de salto de línea, por ejemplo "2\n".

Por defecto se envía por WiFi (UDP) a la NodeMCU, que se anuncia en la red
como "detector-lego.local". Para volver a USB cambia MODO a "usb".

Requisito solo para USB:
    python3 -m pip install pyserial

Prueba rápida sin cámara:
    python3 envio_esp.py
"""

import socket
import time

# ------------------------- CONFIGURACIÓN -------------------------
MODO = "wifi"            # "wifi" o "usb"

PUERTO = None            # None = buscarlo solo. O fíjalo, ej: "/dev/cu.usbserial-1410"
BAUDIOS = 115200         # debe coincidir con Serial.begin() del sketch

# Nombre o IP de la NodeMCU. Si "detector-lego.local" no funciona,
# pon la IP que muestra el Monitor Serie al arrancar, ej: "192.168.1.50"
IP_ESP = "detector-lego.local"
PUERTO_UDP = 4210

CODIGOS = {"AZUL": 1, "VERDE": 2, "AMARILLO": 3}
# ------------------------------------------------------------------


def buscar_puerto():
    """Busca el puerto de la NodeMCU (chips CH340 o CP2102)."""
    from serial.tools import list_ports

    claves = ("usbserial", "wchusbserial", "slab_usbtouart", "ch340", "ch910", "cp210",
              "ttyusb", "usb-serial", "usb serial")
    for p in list_ports.comports():
        texto = f"{p.device} {p.description}".lower()
        if "bluetooth" in texto:
            continue
        if any(c in texto for c in claves):
            return p.device
    return None


def listar_puertos():
    from serial.tools import list_ports
    return [f"{p.device}  ({p.description})" for p in list_ports.comports()]


class EnviadorESP:
    """
    Uso desde el detector:
        esp = EnviadorESP()
        esp.enviar_color("AZUL")   # manda 1
        esp.revisar()              # en cada frame: muestra lo que responde la placa
        esp.estado                 # texto para mostrar en pantalla
        esp.cerrar()
    Nunca detiene al detector: si falla, solo cambia `estado`.
    """

    def __init__(self):
        self.estado = "ESP: conectando..."
        self._ser = None
        self._sock = None
        self._destino = None
        self._ultimo_intento = 0.0
        self._conectar()

    # ---------- uso desde el detector ----------
    def enviar_color(self, color):
        codigo = CODIGOS.get(color)
        if codigo is None:
            return
        if not self._listo():
            # reintentar como máximo cada 10 s para no congelar el video
            if time.time() - self._ultimo_intento < 10 or not self._conectar():
                print(f"[ESP] No se envió {codigo} ({color}): sin conexión")
                return
        try:
            mensaje = f"{codigo}\n".encode()
            if MODO == "wifi":
                self._sock.sendto(mensaje, self._destino)
            else:
                self._ser.write(mensaje)
            self.estado = f"ESP: enviado {codigo} ({color})"
            print(f"[ESP] Enviado {codigo} ({color})")
        except Exception as error:  # noqa: BLE001 - cable desconectado, etc.
            self.estado = f"ESP: error ({type(error).__name__})"
            print(f"[ESP] Error al enviar: {error}")
            self._cerrar_conexion()   # se intenta reconectar en el siguiente envío

    def revisar(self):
        """Imprime lo que conteste la NodeMCU. Llamar en cada frame (no bloquea)."""
        if MODO == "wifi":
            self._revisar_wifi()
            return
        if self._ser is None:
            return
        try:
            while self._ser.in_waiting:
                linea = self._ser.readline().decode(errors="ignore").strip()
                if linea:
                    print(f"[ESP dice] {linea}")
        except Exception:  # noqa: BLE001
            self.estado = "ESP: desconectada"
            self._cerrar_conexion()

    def cerrar(self):
        self._cerrar_conexion()

    # ---------- interno ----------
    def _revisar_wifi(self):
        if self._sock is None:
            return
        while True:
            try:
                datos, _ = self._sock.recvfrom(256)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:
                return
            texto = datos.decode(errors="ignore").strip()
            if texto == "PONG":
                self.estado = f"ESP: WiFi conectada ({self._destino[0]})"
                print("[ESP] La NodeMCU contestó: conexión WiFi OK")
            elif texto:
                print(f"[ESP dice] {texto}")

    def _listo(self):
        return self._sock is not None if MODO == "wifi" else self._ser is not None

    def _conectar(self):
        self._ultimo_intento = time.time()
        try:
            if MODO == "wifi":
                try:
                    ip = socket.gethostbyname(IP_ESP)   # resuelve "detector-lego.local"
                except socket.gaierror:
                    self.estado = "ESP: no encontrada en la red"
                    print(f"[ESP] No encontré '{IP_ESP}' en la red.")
                    print("      ¿Está encendida y en la misma red? Si no, pon su IP en IP_ESP.")
                    return False
                self._destino = (ip, PUERTO_UDP)
                self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._sock.setblocking(False)
                self._sock.sendto(b"0\n", self._destino)   # prueba: debe contestar PONG
                self.estado = f"ESP: WiFi {ip} (sin respuesta aún)"
                print(f"[ESP] Enviando por WiFi a {IP_ESP} ({ip}):{PUERTO_UDP}")
                return True

            import serial  # se importa aquí para que el detector funcione aunque falte

            puerto = PUERTO or buscar_puerto()
            if not puerto:
                self.estado = "ESP: no encontrada"
                print("[ESP] No encontré la NodeMCU. Puertos disponibles:")
                for p in listar_puertos():
                    print(f"       {p}")
                print("      Fija PUERTO en envio_esp.py si la tuya aparece en la lista.")
                return False

            self._ser = serial.Serial(puerto, BAUDIOS, timeout=0.05)
            print(f"[ESP] Abriendo {puerto}... (la placa se reinicia, espera 2 s)")
            time.sleep(2)
            self._ser.reset_input_buffer()
            self.estado = f"ESP: USB {puerto.split('/')[-1]}"
            print("[ESP] Lista.")
            return True

        except ImportError:
            self.estado = "ESP: falta pyserial"
            print("[ESP] Instala pyserial:  python3 -m pip install pyserial")
        except Exception as error:  # noqa: BLE001 - puerto ocupado, sin permiso, etc.
            self.estado = f"ESP: error ({type(error).__name__})"
            print(f"[ESP] No se pudo conectar: {error}")
            print("      ¿Está abierto el Monitor Serie del Arduino IDE? Ciérralo.")
        self._cerrar_conexion()
        return False

    def _cerrar_conexion(self):
        for recurso in (self._ser, self._sock):
            try:
                if recurso:
                    recurso.close()
            except Exception:  # noqa: BLE001
                pass
        self._ser = None
        self._sock = None
        self._destino = None


if __name__ == "__main__":
    esp = EnviadorESP()
    for color in ("AZUL", "VERDE", "AMARILLO"):
        esp.enviar_color(color)
        for _ in range(15):          # 1.5 s leyendo respuestas
            esp.revisar()
            time.sleep(0.1)
    esp.cerrar()
    print(esp.estado)
