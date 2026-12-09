# =====================================================
# Página: Detalle de película
# Sinopsis, ficha técnica, reparto, reseñas de clientes, crítica extensa
# y funciones disponibles (con botón para comprar).
# =====================================================
# streamlit dibuja la página; las funciones de db.py ejecutan el SQL
import streamlit as st

from db import (detalle_pelicula, documentos, formato_fecha_hora, funciones_proximas,
                lista_peliculas, reparto, usuarios)
from estilos import afiche, encabezado, estrellas, etiquetas, pesos

# ---------- Elegir película (llega desde la cartelera o el asistente) ----------
# SQL: lista de películas (id y título) para el selector
peliculas = lista_peliculas()
ids = [p["id_pelicula"] for p in peliculas]
titulos = {p["id_pelicula"]: p["titulo"] for p in peliculas}
# session_state guarda datos entre páginas: si vienen de la cartelera, trae la película elegida
actual = st.session_state.get("id_pelicula", ids[0])
id_pelicula = st.selectbox("Película", ids, index=ids.index(actual) if actual in ids else 0,
                           format_func=lambda i: titulos[i])
st.session_state["id_pelicula"] = id_pelicula

# SQL: datos completos de la película (JOIN con clasificación, director, imagen...)
p = detalle_pelicula(id_pelicula)
encabezado(p["titulo"], f"{p['fecha_estreno'].year} · dirigida por {p['director']}")

# ---------- Afiche + ficha ----------
izquierda, derecha = st.columns([1, 2.5], gap="large")
with izquierda:
    afiche(p["id_pelicula"], p["url_imagen"])

with derecha:
    etiquetas([p["clasificacion"]], "dorada")
    etiquetas((p["generos"] or "").split(", "))
    if p["calificacion_promedio"]:
        st.markdown(f"### {estrellas(p['calificacion_promedio'])} {p['calificacion_promedio']} / 5")
        st.caption("Promedio de las reseñas de nuestros clientes")

    # SQL: el documento tipo 'sinopsis' de esta película
    sinopsis = documentos(id_pelicula, "sinopsis")
    st.subheader("Sinopsis")
    st.write(sinopsis[0]["texto"] if sinopsis else "Sin sinopsis.")

    c1, c2, c3 = st.columns(3)
    c1.metric("Duración", f"{p['duracion_min']} min")
    c2.metric("Idioma original", p["idioma"])
    c3.metric("Estreno", f"{p['fecha_estreno']:%d/%m/%Y}")

    # SQL: actores de la película (tabla puente pelicula_actor)
    actores = reparto(id_pelicula)
    st.markdown("**Director:** " + p["director"] + (f" ({p['nacionalidad_director']})" if p["nacionalidad_director"] else ""))
    st.markdown("**Reparto:** " + ", ".join(a["nombre"] for a in actores))

# ---------- Funciones disponibles ----------
st.subheader("🎟️ Funciones disponibles")
# SQL: funciones futuras con capacidad de la sala y boletas vendidas
funciones = funciones_proximas(id_pelicula)
if not funciones:
    st.info("Esta película no tiene funciones próximas (está fuera de cartelera).")
else:
    # Se muestran de a 4 funciones por fila
    for inicio in range(0, len(funciones), 4):
        columnas = st.columns(4)
        for columna, f in zip(columnas, funciones[inicio:inicio + 4]):
            # Puestos libres = asientos de la sala - boletas vendidas
            libres = f["capacidad"] - f["vendidas"]
            with columna.container(border=True):
                st.markdown(f"**{formato_fecha_hora(f['fecha_hora'])}**")
                st.caption(f"{f['sala']} · {pesos(f['precio'])}")
                # Barra de ocupación de la sala
                st.progress(f["vendidas"] / f["capacidad"], text=f"{libres} de {f['capacidad']} puestos libres")
                if libres == 0:
                    st.button("Agotada", key=f"agotada_{f['id_funcion']}", disabled=True, width="stretch")
                elif st.button("Comprar", key=f"comprar_{f['id_funcion']}", type="primary", width="stretch"):
                    st.session_state["id_funcion"] = f["id_funcion"]
                    st.switch_page("pages/comprar.py")

# ---------- Reseñas y crítica ----------
resenas, critica = st.tabs(["💬 Reseñas de clientes", "📰 Crítica extensa"])
with resenas:
    # Formulario para que un cliente deje su reseña (se guarda en documento + embeddings_texto)
    with st.expander("✍️ Escribir una reseña"):
        with st.form("nueva_resena", clear_on_submit=True):
            # SQL: usuarios con rol 'cliente' para el selector
            clientes = usuarios("cliente")
            id_cliente = st.selectbox("Cliente", [c["id_usuario"] for c in clientes],
                                      format_func=lambda i: next(c["nombre"] for c in clientes if c["id_usuario"] == i))
            calificacion = st.slider("Calificación (estrellas)", 1, 5, 4)
            texto = st.text_area("Tu reseña", placeholder="¿Qué te pareció la película?")
            if st.form_submit_button("Publicar reseña", type="primary"):
                if len(texto.strip()) < 10:
                    st.warning("Escribe al menos una frase.")
                else:
                    from rag import guardar_resena   # carga el modelo solo cuando se usa
                    with st.spinner("Guardando y creando sus embeddings..."):
                        # INSERT en documento + INSERT de sus chunks en embeddings_texto (ver rag.guardar_resena)
                        id_doc, n = guardar_resena(id_pelicula, id_cliente, calificacion, texto.strip())
                    st.success(f"Reseña #{id_doc} guardada con {n} chunks (3 estrategias). "
                               "El asistente ya la puede usar.")

    # SQL: reseñas de clientes de esta película (con el nombre del autor)
    for r in documentos(id_pelicula, "resena"):
        with st.container(border=True):
            st.markdown(f"**{r['autor']}** · <span style='color:#F5C518'>{estrellas(r['calificacion'])}</span> · "
                        f"<span class='subtitulo'>{r['fecha']:%d/%m/%Y}</span>", unsafe_allow_html=True)
            st.write(r["texto"])
with critica:
    # SQL: la crítica extensa (documento tipo 'critica')
    criticas = documentos(id_pelicula, "critica")
    if criticas:
        st.caption(f"Fuente: {criticas[0]['fuente']} · {len(criticas[0]['texto'].split())} palabras")
        st.write(criticas[0]["texto"])
