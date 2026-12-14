"""Página web: ruta de recolección del sector A 03 de Cerro Navia.

Uso local, desde la raíz del repositorio:
  pip install -r web/requirements.txt
  streamlit run web/app.py
"""
from html import escape

import streamlit as st

from calculo import COLORES, TASA_INFORME, basura, itinerario, mapa, pasos, preparar, resolver

st.set_page_config(page_title="Ruta de recolección, Cerro Navia A 03", layout="wide")
st.markdown("""<style>
.block-container{padding-top:2.5rem;padding-bottom:1rem;max-width:1400px}
button[kind="secondary"]{border:1px solid #17496b;color:#17496b;background:#fff}
[data-testid="stVerticalBlockBorderWrapper"]{background:#fff}
.itin{border-collapse:collapse;width:100%;font-size:13px}
.itin th{font-weight:600;color:#6b6a64;font-size:12px}
.itin td,.itin th{text-align:center;padding:6px 4px;border-bottom:1px solid #dddad2}
.itin td.calle{text-align:left}
.itin tr.actual{background:#e3ecf3;font-weight:600}
.punto{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}
</style>""", unsafe_allow_html=True)


@st.cache_resource
def datos():
    return preparar()


@st.cache_data(show_spinner=False)
def calcular(horizonte, capacidad, tasa):
    return resolver(datos(), horizonte, capacidad, tasa)


d = datos()
arriba_izq, arriba_der = st.columns([1.2, 2])
arriba_izq.markdown("## Ruta de recolección")
resumen = arriba_izq.empty()
c1, c2, c3 = arriba_der.columns(3)
horizonte = c1.segmented_control("Basura acumulada", ["48h", "72h"], default="72h",
                                 format_func=lambda h: h[:2] + " horas") or "72h"
capacidad = float(c2.number_input("Capacidad del camión (kg)", min_value=500, max_value=30000,
                                  value=12350, step=50))
tasa = round(c3.number_input("Basura por persona (kg al día)", min_value=0.100, max_value=5.000,
                             value=TASA_INFORME, step=0.005, format="%.3f"), 3)

with st.spinner("Calculando la ruta"):
    r = calcular(horizonte, capacidad, tasa)

if r is None:
    mayor = max(t[horizonte] for t in basura(d, horizonte, tasa).values())
    st.error(f"El tramo con más basura tiene {mayor:.1f} kg y no cabe en el camión. Aumenta la capacidad.")
    st.stop()

texto = (f"Sector A 03, Cerro Navia. {r['basura_total_kg'] / 1000:.1f} t de basura, "
         f"{r['total_m'] / 1000:.2f} km, {len(r['viajes'])} "
         f"{'viaje' if len(r['viajes']) == 1 else 'viajes'} a la ETQ")
if r["optimo_m"]:
    texto += f", {100 * (r['total_m'] - r['optimo_m']) / r['optimo_m']:.2f} % sobre el óptimo de HiGHS"
resumen.caption(texto + ".")

izq, der = st.columns([1, 1.75])
with izq, st.container(border=True):
    a, b = st.columns([2, 1.3])
    opciones = ["todos"] + [v["viaje"] for v in r["viajes"]]
    ver = a.radio("Viaje", opciones, horizontal=True,
                  format_func=lambda v: "todos" if v == "todos" else f"viaje {v}")
    acercar = b.checkbox("Acercar al camión")
    recorrido = pasos(r["movimientos"], None if ver == "todos" else ver)
    filas = itinerario(d["geo"], recorrido)
    n = len(filas)

    clave = (horizonte, capacidad, tasa, ver)
    if st.session_state.get("clave") != clave:
        st.session_state.clave = clave
        st.session_state.paso = n

    def ir(destino):
        st.session_state.paso = min(max(destino, 1), n)

    paso = st.session_state.paso
    b1, b2, b3, b4 = st.columns(4)
    b1.button("Inicio", on_click=ir, args=(1,), disabled=paso == 1, width="stretch")
    b2.button("Anterior", on_click=ir, args=(paso - 1,), disabled=paso == 1, width="stretch")
    b3.button("Siguiente", on_click=ir, args=(paso + 1,), disabled=paso == n, type="primary",
              width="stretch")
    b4.button("Completa", on_click=ir, args=(n,), disabled=paso == n, width="stretch")
    if n > 1:
        st.slider("Avance", 1, n, key="paso", label_visibility="collapsed")
    paso = st.session_state.paso
    st.markdown(f"**Paso {paso} de {n}.** Carga del camión: {filas[paso - 1]['carga']:.1f} kg.")

    hi = min(n, max(paso + 5, 10))
    lo = max(1, hi - 9)
    cuerpo = "".join(
        f'<tr class="{"actual" if k == paso else ""}"><td>{k}</td>'
        f'<td><span class="punto" style="background:{COLORES[(x["Viaje"] - 1) % 4]}"></span>{x["Viaje"]}</td>'
        f'<td class="calle">{escape(x["Calle"])}</td><td>{x["Acción"]}</td>'
        f'<td>{x["Metros"]:.0f}</td><td>{x["Kilos"]:.1f}</td></tr>'
        for k, x in enumerate(filas[lo - 1:hi], start=lo))
    st.markdown('<table class="itin"><tr><th>Paso</th><th>Viaje</th><th>Calle</th><th>Acción</th>'
                f'<th>m</th><th>kg</th></tr>{cuerpo}</table>', unsafe_allow_html=True)

with der:
    st.iframe(mapa(d["geo"], recorrido, filas, paso, acercar).get_root().render(), height=600)
