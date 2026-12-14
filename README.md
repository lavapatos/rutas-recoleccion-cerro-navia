# Rutas de recolección de residuos domiciliarios en Cerro Navia

Grafos y Algoritmos, 2026-2. Grupo 7: Benjamín Jiménez, Benjamín Manríquez, Miguel Pereira y Edicson Solar. Profesor Karol Suchan.

Este código calcula el recorrido de menor distancia del camión recolector en el sector A 03 de Cerro Navia. El camión descarga en la Estación de Transferencia de Quilicura (ETQ). El informe final está en `informe/informe_final.pdf`.

Página web: https://rutas-recoleccion-cerro-navia.streamlit.app/

## Contenido

| Carpeta | Contenido |
|---|---|
| `datos/` | Instancia del sector A 03 (`instancia_A03.json`): red de calles, basura estimada por tramo, capacidades y distancias a la ETQ. Instancia de las calles del croquis A-6 (`instancia_croquis.json`). Coordenadas de las calles del sector para el mapa de la página web (`geometria_A03.json`) |
| `modelo_exacto/` | Modelo de flujo de carga resuelto con HiGHS (`modelo_flujo_carga.py`), versión con solución inicial y restricción R10 (`modelo_con_r10.py`) y relajación lineal con y sin R10 (`relajacion_r10.py`), con sus resultados |
| `heuristica/` | Heurística constructiva (`heuristica.py`) y búsqueda local (`busqueda_local.py`), con sus resultados |
| `comparacion_croquis/` | Recorrido mínimo sobre las calles del croquis A-6 (`cartero_rural.py`) y su resultado |
| `web/` | Página web que calcula la ruta con la heurística y la búsqueda local de `heuristica/` y la dibuja sobre el mapa del sector |
| `informe/` | Informe final en PDF |

Las instancias vienen armadas. La red de calles se obtuvo de OpenStreetMap y la basura por tramo se estimó con el Censo 2024 y la Cuenta Pública 2025 de la comuna. El procedimiento está en la sección III del informe.

## Instalación

Lo usamos con Python 3.15.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

La heurística y la búsqueda local solo usan la biblioteca estándar de Python. El modelo exacto y la comparación con el croquis necesitan las bibliotecas de `requirements.txt`, entre ellas el solver HiGHS (`highspy`).

## Uso

### Página web

```bash
pip install -r web/requirements.txt
streamlit run web/app.py
```

Se ingresan la basura acumulada (48 o 72 horas), la capacidad del camión y los kilos de basura por persona al día. La basura de cada tramo se recalcula en proporción a ese último valor (el informe usa 1,185). La página muestra la distancia total, los viajes a la ETQ y, en los seis casos del informe, la diferencia con el óptimo de HiGHS. También dibuja la ruta sobre un mapa de OpenStreetMap, con botones y una barra para seguir al camión calle por calle, y entrega el itinerario calle por calle. Los seis casos del informe tardan entre 5 y 21 segundos en nuestro equipo.

### Heurística y búsqueda local

Tardan unos segundos.

```bash
cd heuristica
python heuristica.py ../datos/instancia_A03.json resultados/resultado_heuristica.json ../modelo_exacto/resultados_optimos/*.json
python busqueda_local.py ../datos/instancia_A03.json resultados/resultado_heuristica.json resultados/resultado_mejora.json --referencias ../modelo_exacto/resultados_optimos/*.json
```

La heurística construye las seis corridas con cinco reglas de desempate. La búsqueda local parte de la mejor regla de cada corrida. Con `--todas` parte de las 30 soluciones. Cada salida informa la distancia, los viajes, la carga por viaje y el resultado de las revisiones de factibilidad.

### Modelo exacto

```bash
cd modelo_exacto
python modelo_flujo_carga.py ../datos/instancia_A03.json resultados_30min/ --tiempo 1800
python modelo_con_r10.py ../datos/instancia_A03.json resultados_30min/ resultados_optimos/
```

El primer comando resuelve las seis corridas con un límite de 30 minutos cada una. La corrida 3 terminó con óptimo en 22 segundos en nuestro equipo. El segundo comando toma las corridas que no terminaron con óptimo, les agrega R10 y les entrega la ruta encontrada como solución inicial. En nuestras pruebas terminaron con óptimo en 2 a 5 minutos cada una. Con `--corrida N` se resuelve una sola corrida.

### Comparación con el croquis A-6

```bash
cd comparacion_croquis
python -u cartero_rural.py ../datos/instancia_croquis.json resultado_cartero.json
```

Calcula el recorrido mínimo que pasa por las mismas calles y sentidos que dibuja el croquis A-6. Tarda menos de un minuto.

## Resultados

| Corrida | Basura | Capacidad | Viajes | Óptimo (HiGHS) | Heurística con búsqueda local |
|---|---|---|---|---|---|
| 1 | 48 h | 9.500 kg | 2 | 43.726,6 m | 45.699,3 m |
| 2 | 48 h | 10.925 kg | 2 | 43.726,6 m | 45.192,5 m |
| 3 | 48 h | 12.350 kg | 1 | 23.122,8 m | 24.537,2 m |
| 4 | 72 h | 9.500 kg | 2 | 43.726,6 m | 44.946,6 m |
| 5 | 72 h | 10.925 kg | 2 | 43.726,6 m | 45.104,2 m |
| 6 | 72 h | 12.350 kg | 2 | 43.726,6 m | 44.854,2 m |

Sobre las calles del croquis A-6, el recorrido mínimo mide 8.876,0 m y el del croquis 10.702,6 m.
