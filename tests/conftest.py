"""Configuracion de pytest para la carpeta tests/.

Las pruebas importan modulos de la raiz del proyecto (server, rubrica, host_*,
proveedor). Sin instalar el proyecto como paquete, esa raiz debe estar en
sys.path; este conftest la agrega una sola vez.
"""

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))
