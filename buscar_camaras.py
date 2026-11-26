"""
Busca las cámaras conectadas y muestra la imagen de cada una con su número.
Presiona cualquier tecla para pasar a la siguiente cámara.

Uso:  python3 buscar_camaras.py
"""

import platform

import cv2

MAX_INDICE = 6


def abrir(indice):
    sistema = platform.system()
    if sistema == "Darwin":      # macOS
        return cv2.VideoCapture(indice, cv2.CAP_AVFOUNDATION)
    if sistema == "Windows":
        return cv2.VideoCapture(indice, cv2.CAP_DSHOW)
    return cv2.VideoCapture(indice)


encontradas = []

for i in range(MAX_INDICE):
    cap = abrir(i)
    if not cap.isOpened():
        cap.release()
        continue

    # Algunas cámaras entregan los primeros cuadros en negro: leemos varios
    ok, frame = False, None
    for _ in range(15):
        ok, frame = cap.read()

    if ok and frame is not None:
        alto, ancho = frame.shape[:2]
        encontradas.append((i, ancho, alto))
        print(f"Cámara {i}: OK  ({ancho}x{alto})")

        texto = f"CAMARA {i}  -  {ancho}x{alto}   (tecla = siguiente)"
        cv2.putText(frame, texto, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 0, 0), 5)
        cv2.putText(frame, texto, (20, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (0, 255, 0), 2)
        cv2.imshow(f"Camara {i}", frame)
        cv2.waitKey(0)
        cv2.destroyAllWindows()
        cv2.waitKey(1)
    else:
        print(f"Cámara {i}: se abre pero no entrega imagen")

    cap.release()

print("\nResumen:")
if encontradas:
    for i, ancho, alto in encontradas:
        print(f"  CAM_INDEX = {i}   ->  {ancho}x{alto}")
else:
    print("  No se encontró ninguna cámara. Revisa permisos de cámara y la conexión USB.")
