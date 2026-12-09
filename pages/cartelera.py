# =====================================================
# Página: Cartelera (RF-01)
# Muestra los afiches de todas las películas con filtros por género,
# clasificación, idioma, fecha de estreno y día de función.
# =====================================================
# date/timedelta: fechas para los filtros; streamlit: dibuja la página
from datetime import date, timedelta

import streamlit as st

# cartelera() y opciones_filtros() están en db.py y ejecutan el SQL
from db import ahora, cartelera, opciones_filtros
from estilos import afiche, encabezado, etiquetas

# Título grande de la página
encabezado("Cartelera", "Todas las películas de Cinepailas. Haz clic en una para ver su detalle.")


# Las listas de filtros casi no cambian: se guardan 10 minutos en caché
@st.cache_data(ttl=600)
def filtros_disponibles():
    # SQL (en db.opciones_filtros): SELECT de géneros, clasificaciones e idiomas
    return opciones_filtros()


# Se reciben las 3 listas para llenar los selectores
generos, clasificaciones, idiomas = filtros_disponibles()

# ---------- Filtros ----------
# Caja con borde que agrupa los filtros, repartidos en columnas
with st.container(border=True):
    c1, c2, c3 = st.columns([2, 1, 1])
    elegidos = c1.multiselect("Género", generos, placeholder="Todos los géneros")
    clasificacion = c2.selectbox("Clasificación", ["Todas"] + [c["nombre"] for c in clasificaciones])
    idioma = c3.selectbox("Idioma original", ["Todos"] + idiomas)

    c4, c5, c6 = st.columns([1, 1, 2])
    desde = c4.date_input("Estreno desde", value=date(1970, 1, 1), min_value=date(1950, 1, 1), format="DD/MM/YYYY")
    hasta = c5.date_input("Estreno hasta", value=date.today(), format="DD/MM/YYYY")
    # Lista de días: "Cualquier día" + los próximos 10 días (desde hoy en Colombia)
    hoy = ahora().date()
    dias = ["Cualquier día"] + [hoy + timedelta(days=i) for i in range(10)]
    dia = c6.selectbox("Con función el día", dias,
                       format_func=lambda d: d if isinstance(d, str) else f"{d:%d/%m/%Y}")

# Se llama a db.cartelera() con lo que eligió el usuario; "Todas"/"Todos" = sin filtro (None).
# Esa función arma el SELECT con un WHERE según los filtros (ver db.py).
peliculas = cartelera(
    generos=elegidos,
    clasificacion=None if clasificacion == "Todas" else clasificacion,
    idioma=None if idioma == "Todos" else idioma,
    estreno_desde=desde, estreno_hasta=hasta,
    dia_funcion=None if isinstance(dia, str) else dia,
)

st.markdown(f"**{len(peliculas)} películas**")

# ---------- Rejilla de afiches (5 por fila) ----------
# Se recorre la lista de películas de 5 en 5 y cada una va en su columna
POR_FILA = 5
for inicio in range(0, len(peliculas), POR_FILA):
    columnas = st.columns(POR_FILA)
    for columna, p in zip(columnas, peliculas[inicio:inicio + POR_FILA]):
        with columna:
            afiche(p["id_pelicula"], p["url_imagen"])
            st.markdown(f'<div class="titulo-afiche">{p["titulo"]}</div>'
                        f'<div class="subtitulo">{p["fecha_estreno"].year} · {p["duracion_min"]} min · '
                        f'{p["idioma"]}</div>', unsafe_allow_html=True)
            # Etiqueta roja si tiene funciones próximas; gris si no tiene
            estado = ("roja", f"{p['funciones_proximas']} funciones") if p["funciones_proximas"] else ("gris", "Sin funciones")
            etiquetas([p["clasificacion"]], "dorada")
            etiquetas([estado[1]], estado[0])
            # Al hacer clic se guarda la película elegida y se pasa a la página de detalle
            if st.button("Ver detalle", key=f"ver_{p['id_pelicula']}", width="stretch"):
                st.session_state["id_pelicula"] = p["id_pelicula"]
                st.switch_page("pages/detalle.py")
