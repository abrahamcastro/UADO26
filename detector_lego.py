"""
Detector de bloque LEGO 2x4: color (amarillo, azul, verde) y orientación.
Resultado CORRECTO cuando el bloque está HORIZONTAL.
Cada pieza INCORRECTA envía su código a la NodeMCU (ver envio_esp.py):
AZUL=1, VERDE=2, AMARILLO=3.

Requisitos:
    python3 -m pip install opencv-python numpy pyserial

Controles en la ventana:
    clic izquierdo -> muestra el valor HSV del píxel (para calibrar colores)
    m              -> mostrar / ocultar las máscaras de color
    q o ESC        -> salir
"""

import math
import platform
import time
from collections import Counter, deque

import cv2
import numpy as np

from envio_esp import EnviadorESP

# ------------------------- CONFIGURACIÓN -------------------------
CAM_INDEX = 0            # 0 = cámara integrada de la laptop, 1 = cámara USB (prueba ambos)
ANCHO, ALTO = 1280, 720  # resolución solicitada a la cámara

AREA_MINIMA = 2000       # píxeles; sube este valor si detecta ruido
TOLERANCIA_ANGULO = 12   # grados de margen para considerar "horizontal"
RELACION_MIN = 1.5       # largo/ancho mínimo (un 2x4 visto desde arriba ≈ 2.0)
RELACION_MAX = 2.8
FRAMES_ESTABILIDAD = 8   # frames para suavizar el resultado (evita parpadeo)
VOTOS_MINIMOS = 6        # de esos frames, cuántos deben coincidir para darlo por seguro
ESPERA_ENTRE_ENVIOS = 2  # segundos mínimos entre dos envíos a la NodeMCU

# Rangos HSV en OpenCV: H 0-179, S 0-255, V 0-255
# Ajusta con clic izquierdo sobre el bloque si tu iluminación es distinta.
COLORES = {
    "AMARILLO": {"rangos": [((18, 100, 100), (35, 255, 255))], "bgr": (0, 255, 255)},
    "VERDE":    {"rangos": [((40, 70, 50),   (85, 255, 255))], "bgr": (0, 200, 0)},
    "AZUL":     {"rangos": [((95, 100, 50),  (130, 255, 255))], "bgr": (255, 120, 0)},
}
# ------------------------------------------------------------------

KERNEL = np.ones((5, 5), np.uint8)
ultimo_clic = None  # (x, y, h, s, v)


class ControlEnvios:
    """
    Decide cuándo avisar a la NodeMCU: UNA vez por pieza incorrecta,
    no en cada frame. Se vuelve a registrar cuando la pieza se retira
    (o se acomoda bien) y aparece otra incorrecta, o si cambia de color.
    """

    def __init__(self, espera):
        self.espera = espera
        self.reportado = None   # color ya registrado de la pieza actual
        self.ultimo_envio = 0.0

    def revisar(self, resultado, estable):
        """resultado: (color, orientacion) o None. Devuelve el color a registrar o None."""
        if not estable:
            return None                      # lectura dudosa: no cambiar nada
        if resultado is None or resultado[1] == "HORIZONTAL":
            self.reportado = None            # sin pieza o correcta: listo para la siguiente
            return None
        color = resultado[0]
        if color == self.reportado:
            return None                      # esta pieza ya se registró
        if time.time() - self.ultimo_envio < self.espera:
            return None
        self.reportado = color
        self.ultimo_envio = time.time()
        return color


def crear_mascara(hsv, rangos):
    """Une todos los rangos HSV de un color y limpia el ruido."""
    mascara = np.zeros(hsv.shape[:2], np.uint8)
    for bajo, alto in rangos:
        mascara |= cv2.inRange(hsv, np.array(bajo), np.array(alto))
    mascara = cv2.morphologyEx(mascara, cv2.MORPH_OPEN, KERNEL, iterations=2)
    mascara = cv2.morphologyEx(mascara, cv2.MORPH_CLOSE, KERNEL, iterations=2)
    return mascara


def angulo_lado_largo(caja):
    """Ángulo (0-180°) del lado más largo del rectángulo respecto a la horizontal."""
    p0, p1, p2 = caja[0], caja[1], caja[2]
    lado_a = p1 - p0
    lado_b = p2 - p1
    largo = lado_a if np.linalg.norm(lado_a) >= np.linalg.norm(lado_b) else lado_b
    ang = math.degrees(math.atan2(-largo[1], largo[0]))  # -y porque la imagen crece hacia abajo
    return ang % 180


def clasificar_orientacion(angulo):
    if angulo <= TOLERANCIA_ANGULO or angulo >= 180 - TOLERANCIA_ANGULO:
        return "HORIZONTAL"
    if abs(angulo - 90) <= TOLERANCIA_ANGULO:
        return "VERTICAL"
    return "INCLINADO"


def detectar_bloque(frame):
    """Devuelve el bloque más grande encontrado o None."""
    hsv = cv2.cvtColor(cv2.GaussianBlur(frame, (7, 7), 0), cv2.COLOR_BGR2HSV)
    mejor = None
    mascaras = {}

    for nombre, datos in COLORES.items():
        mascara = crear_mascara(hsv, datos["rangos"])
        mascaras[nombre] = mascara
        contornos, _ = cv2.findContours(mascara, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        for c in contornos:
            area = cv2.contourArea(c)
            if area < AREA_MINIMA:
                continue
            rect = cv2.minAreaRect(c)
            (w, h) = rect[1]
            if min(w, h) == 0:
                continue
            relacion = max(w, h) / min(w, h)
            if not (RELACION_MIN <= relacion <= RELACION_MAX):
                continue  # no tiene forma de 2x4
            if mejor is None or area > mejor["area"]:
                caja = cv2.boxPoints(rect)
                angulo = angulo_lado_largo(caja)
                mejor = {
                    "color": nombre,
                    "area": area,
                    "rect": rect,
                    "caja": np.intp(caja),
                    "relacion": relacion,
                    "angulo": angulo,
                    "orientacion": clasificar_orientacion(angulo),
                }
    return mejor, mascaras


def al_hacer_clic(evento, x, y, _flags, frame):
    global ultimo_clic
    if evento == cv2.EVENT_LBUTTONDOWN and frame["img"] is not None:
        hsv = cv2.cvtColor(frame["img"], cv2.COLOR_BGR2HSV)
        h, s, v = hsv[y, x]
        ultimo_clic = (x, y, int(h), int(s), int(v))
        print(f"HSV en ({x},{y}) -> H={h} S={s} V={v}")


def dibujar_texto(img, texto, pos, color, escala=1.0, grosor=2):
    cv2.putText(img, texto, pos, cv2.FONT_HERSHEY_SIMPLEX, escala, (0, 0, 0), grosor + 3, cv2.LINE_AA)
    cv2.putText(img, texto, pos, cv2.FONT_HERSHEY_SIMPLEX, escala, color, grosor, cv2.LINE_AA)


def abrir_camara(indice):
    if platform.system() == "Windows":
        cap = cv2.VideoCapture(indice, cv2.CAP_DSHOW)  # abre más rápido en Windows
    else:
        cap = cv2.VideoCapture(indice)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, ANCHO)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, ALTO)
    return cap


def main():
    cap = abrir_camara(CAM_INDEX)
    if not cap.isOpened():
        print(f"No se pudo abrir la cámara {CAM_INDEX}. Cambia CAM_INDEX (0, 1, 2...).")
        return

    ventana = "Detector LEGO 2x4"
    cv2.namedWindow(ventana)
    contenedor = {"img": None}
    cv2.setMouseCallback(ventana, al_hacer_clic, contenedor)

    historial = deque(maxlen=FRAMES_ESTABILIDAD)
    ver_mascaras = False

    esp = EnviadorESP()                             # conexión a la NodeMCU (USB o WiFi)
    control = ControlEnvios(ESPERA_ENTRE_ENVIOS)

    while True:
        ok, frame = cap.read()
        if not ok:
            print("No llegan imágenes de la cámara.")
            break
        contenedor["img"] = frame.copy()

        bloque, mascaras = detectar_bloque(frame)
        historial.append((bloque["color"], bloque["orientacion"]) if bloque else None)

        # Resultado estable: el más repetido en los últimos frames
        votos, repeticiones = Counter(historial).most_common(1)[0]
        estable = len(historial) == FRAMES_ESTABILIDAD and repeticiones >= VOTOS_MINIMOS

        # Si la pieza está INCORRECTA: avisar UNA sola vez a la NodeMCU
        color_a_registrar = control.revisar(votos, estable)
        if color_a_registrar:
            esp.enviar_color(color_a_registrar)      # AZUL=1, VERDE=2, AMARILLO=3
        esp.revisar()                                # muestra en terminal lo que responde la placa

        if bloque:
            color_dibujo = COLORES[bloque["color"]]["bgr"]
            cv2.drawContours(frame, [bloque["caja"]], 0, color_dibujo, 3)
            cx, cy = map(int, bloque["rect"][0])
            cv2.circle(frame, (cx, cy), 5, (255, 255, 255), -1)
            dibujar_texto(frame, f"{bloque['angulo']:.0f} deg", (cx + 10, cy - 10), (255, 255, 255), 0.6, 1)

        if votos:
            color, orientacion = votos
            correcto = orientacion == "HORIZONTAL"
            veredicto = "CORRECTO" if correcto else "INCORRECTO"
            color_veredicto = (0, 220, 0) if correcto else (0, 0, 255)
            dibujar_texto(frame, f"Color: {color}", (20, 40), COLORES[color]["bgr"])
            dibujar_texto(frame, f"Orientacion: {orientacion}", (20, 80), (255, 255, 255))
            dibujar_texto(frame, veredicto, (20, 135), color_veredicto, 1.6, 4)
        else:
            dibujar_texto(frame, "Sin bloque detectado", (20, 40), (200, 200, 200))

        if ultimo_clic:
            x, y, h, s, v = ultimo_clic
            cv2.drawMarker(frame, (x, y), (255, 255, 255), cv2.MARKER_CROSS, 15, 2)
            dibujar_texto(frame, f"HSV: {h},{s},{v}", (20, frame.shape[0] - 20), (255, 255, 255), 0.7, 2)

        # Estado de la NodeMCU en la esquina inferior derecha
        (tw, _), _ = cv2.getTextSize(esp.estado, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
        dibujar_texto(frame, esp.estado, (frame.shape[1] - tw - 20, frame.shape[0] - 20),
                      (255, 255, 255), 0.6, 2)

        cv2.imshow(ventana, frame)

        if ver_mascaras:
            mini = [cv2.resize(m, (320, 180)) for m in mascaras.values()]
            for img, nombre in zip(mini, mascaras):
                dibujar_texto(img, nombre, (10, 25), 255, 0.7, 2)
            cv2.imshow("Mascaras", np.hstack(mini))

        tecla = cv2.waitKey(1) & 0xFF
        if tecla in (ord("q"), 27):
            break
        if tecla == ord("m"):
            ver_mascaras = not ver_mascaras
            if not ver_mascaras:
                cv2.destroyWindow("Mascaras")

    cap.release()
    cv2.destroyAllWindows()
    esp.cerrar()


if __name__ == "__main__":
    main()
