"""Página web: ruta de recolección del sector A 03 de Cerro Navia.

Uso local, desde la raíz del repositorio:
  pip install -r web/requirements.txt
  streamlit run web/app.py
"""
import streamlit as st

from calculo import TASA_INFORME, basura, itinerario, mapa, pasos, preparar, resolver

st.set_page_config(page_title="Ruta de recolección, Cerro Navia A 03")


def num(x, dec=1):
    return f"{x:,.{dec}f}".replace(",", " ").replace(".", ",").replace(" ", ".")


@st.cache_resource
def datos():
    return preparar()


@st.cache_data(show_spinner=False)
def calcular(horizonte, capacidad, tasa):
    return resolver(datos(), horizonte, capacidad, tasa)


st.title("Ruta de recolección, sector A 03 de Cerro Navia")

d = datos()
c1, c2, c3 = st.columns(3)
horizonte = c1.radio("Basura acumulada", ["48h", "72h"], format_func=lambda h: h[:2] + " horas",
                     index=1, horizontal=True)
capacidad = float(c2.number_input("Capacidad del camión (kg)", min_value=500, max_value=30000,
                                  value=12350, step=50))
tasa = round(c3.number_input("Basura por persona (kg al día)", min_value=0.100, max_value=5.000,
                             value=TASA_INFORME, step=0.005, format="%.3f"), 3)

with st.spinner("Calculando la ruta"):
    r = calcular(horizonte, capacidad, tasa)

if r is None:
    mayor = max(t[horizonte] for t in basura(d, horizonte, tasa).values())
    st.error(f"El tramo con más basura tiene {num(mayor)} kg y no cabe en el camión. "
             "Aumenta la capacidad.")
    st.stop()

m1, m2, m3, m4 = st.columns(4)
m1.metric("Basura del sector", num(r["basura_total_kg"] / 1000, 1) + " t")
m2.metric("Distancia total", num(r["total_m"] / 1000, 2) + " km")
m3.metric("Viajes a la ETQ", len(r["viajes"]))
m4.metric("Sobre el óptimo", num(100 * (r["total_m"] - r["optimo_m"]) / r["optimo_m"], 2) + " %"
          if r["optimo_m"] else "sin calcular")
st.markdown(f"Recolectando: **{num(r['recolectando_m'] / 1000, 2)} km**. "
            f"Sin recolectar, en el sector: **{num(r['sin_recolectar_m'] / 1000, 2)} km**. "
            f"Ida y vuelta a la ETQ: **{num(r['etq_m'] / 1000, 2)} km**.")

st.subheader("La ruta")
c1, c2 = st.columns([3, 1])
opciones = ["todos"] + [v["viaje"] for v in r["viajes"]]
ver = c1.radio("Viaje", opciones, horizontal=True,
               format_func=lambda v: "todos" if v == "todos" else f"viaje {v}")
acercar = c2.checkbox("Acercar al camión")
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
b2.button("Paso anterior", on_click=ir, args=(paso - 1,), disabled=paso == 1, width="stretch")
b3.button("Paso siguiente", on_click=ir, args=(paso + 1,), disabled=paso == n, width="stretch")
b4.button("Ruta completa", on_click=ir, args=(n,), disabled=paso == n, width="stretch")
if n > 1:
    st.slider("Avance", 1, n, key="paso", label_visibility="collapsed")
paso = st.session_state.paso

f = filas[paso - 1]
detalle = f"{num(f['Metros'], 0)} m"
if f["Acción"] == "recolecta":
    detalle += f" y {num(f['Kilos'])} kg"
st.markdown(f"**Paso {paso} de {n}.** Viaje {f['Viaje']}, {f['Calle']}: {f['Acción']} "
            f"({detalle}). Carga del camión: {num(f['carga'])} kg.")
st.iframe(mapa(d["geo"], recorrido, f["fin"], acercar).get_root().render(), height=540)

with st.expander("Itinerario calle por calle"):
    st.dataframe([{"Paso": i, "Viaje": x["Viaje"], "Calle": x["Calle"], "Acción": x["Acción"],
                   "Metros": round(x["Metros"]), "Kilos": round(x["Kilos"], 1)}
                  for i, x in enumerate(filas, start=1)], hide_index=True, width="stretch")

st.subheader("Viajes")
st.dataframe([{"Viaje": v["viaje"], "Tramos recolectados": v["tareas"], "Carga (kg)": num(v["carga_kg"]),
               "Distancia (km)": num(v["distancia_m"] / 1000, 2)} for v in r["viajes"]],
             hide_index=True, width="stretch")
