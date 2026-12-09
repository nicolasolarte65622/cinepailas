# =====================================================
# Página: Asistente IA (la principal del proyecto)
# El cliente pregunta en lenguaje natural y el asistente responde con RAG:
# búsqueda híbrida (vectores + filtros SQL) + RF-08 + LLM.
# Muestra la respuesta, los afiches recomendados y los chunks usados como fuentes.
# =====================================================
# pandas: para mostrar la tabla del ranking; streamlit: dibuja la página
import pandas as pd
import streamlit as st

from chunking import ESTRATEGIAS
from db import formato_fecha_hora
from estilos import afiche, encabezado, etiquetas, pesos
# responder() (rag.py) hace todo el RAG: filtros, búsqueda híbrida, LLM y guardado en la BD
from rag import responder

encabezado("Asistente Cinepailas", "Pregúntame qué ver: solo te recomiendo películas con función y puestos libres.")

# ---------- Configuración del experimento (barra lateral) ----------
st.sidebar.subheader("⚙️ Configuración del RAG")
# El usuario puede cambiar la estrategia de chunking y el k desde la barra lateral
estrategia = st.sidebar.selectbox("Estrategia de chunking", ESTRATEGIAS, index=ESTRATEGIAS.index("semantic"))
k = st.sidebar.slider("k (chunks recuperados)", min_value=1, max_value=10, value=5)
if st.sidebar.button("🗑️ Borrar conversación"):
    st.session_state["chat"] = []

# El historial de la conversación vive en session_state (se mantiene mientras la pestaña esté abierta)
if "chat" not in st.session_state:
    st.session_state["chat"] = []

NOMBRES_TIPO = {"sinopsis": "Sinopsis", "resena": "Reseña", "critica": "Crítica"}


def describir_filtros(filtros):
    """Convierte el diccionario de filtros en etiquetas legibles."""
    # Recibe: el diccionario de filtros. Devuelve: lista de textos con emoji para las etiquetas.
    textos = [f"🎬 {p}" for p in filtros.get("peliculas", [])]
    textos += [f"🎭 {g}" for g in filtros.get("generos", [])]
    if filtros.get("edad_maxima") is not None:
        textos.append(f"👪 hasta +{filtros['edad_maxima']}")
    if filtros.get("dia"):
        textos.append(f"📅 {filtros['dia']}")
    if filtros.get("franja"):
        textos.append(f"🌙 {filtros['franja']}")
    if filtros.get("estadistica"):
        textos.append("📈 consulta SQL de taquilla")
    else:
        textos.append("🎟️ solo con función (RF-08)" if filtros.get("solo_disponibles") else "ℹ️ consulta informativa")
    return textos


def mostrar_respuesta(numero, r):
    """Dibuja la respuesta del asistente con sus afiches y fuentes."""
    # Recibe: el número del mensaje (para claves únicas de botones) y el resultado de responder().
    st.markdown(r["respuesta"])
    etiquetas(describir_filtros(r["filtros"]), "gris")

    # Afiches recomendados, con su próxima función y un botón para comprar
    if r["afiches"]:
        columnas = st.columns(5)
        for columna, peli in zip(columnas, r["afiches"][:5]):
            with columna:
                afiche(peli["id_pelicula"], peli["url_imagen"])
                st.markdown(f'<div class="titulo-afiche">{peli["titulo"]}</div>', unsafe_allow_html=True)
                funciones = (r["funciones"] or {}).get(peli["id_pelicula"], [])
                if funciones:
                    f = funciones[0]
                    st.markdown(f'<div class="subtitulo">{formato_fecha_hora(f["fecha_hora"])} · {f["sala"]}<br>'
                                f'{f["libres"]} puestos libres · {pesos(f["precio"])}</div>', unsafe_allow_html=True)
                    if st.button("🎟️ Comprar", key=f"comprar_{numero}_{peli['id_pelicula']}"):
                        st.session_state["id_pelicula"] = peli["id_pelicula"]
                        st.session_state["id_funcion"] = f["id_funcion"]
                        st.switch_page("pages/comprar.py")
                elif st.button("Ver detalle", key=f"detalle_{numero}_{peli['id_pelicula']}"):
                    st.session_state["id_pelicula"] = peli["id_pelicula"]
                    st.switch_page("pages/detalle.py")

    # El SQL exacto que se ejecutó en PostgreSQL (útil para la sustentación)
    if r.get("consultas_sql"):
        with st.expander("🔍 Ver consulta SQL"):
            for titulo, sql in r["consultas_sql"]:
                st.markdown(f"**{titulo}**")
                st.code(sql, language="sql")

    # Ruta analítica: se muestra la tabla que devolvió el SQL en vez de chunks
    if r.get("tabla"):
        with st.expander(f"📈 {r['titulo_tabla']} (consulta SQL sobre boleta, funcion y asiento)", expanded=True):
            st.dataframe(pd.DataFrame(r["tabla"]).drop(columns=["id_pelicula"]).rename(columns={
                "titulo": "película", "boletas_vendidas": "boletas vendidas", "funciones_proximas": "funciones próximas",
                "puestos_libres": "puestos libres", "ocupacion_pct": "ocupación %", "funciones_agotadas": "agotadas",
                "calificacion": "calificación"}), hide_index=True, width="stretch")
        st.caption(f"⏱️ {r['tiempo_ms']} ms · guardada como consulta #{r['id_consulta']} (tipo sql)")
        return

    # Fuentes: los chunks exactos que se le pasaron al LLM
    with st.expander(f"📚 Fuentes: {len(r['chunks'])} chunks · estrategia {r['estrategia']} · k = {r['k']}"):
        for posicion, c in enumerate(r["chunks"], start=1):
            st.markdown(
                f'<div class="fuente"><b>[{posicion}] {c["titulo"]}</b> · {NOMBRES_TIPO[c["tipo"]]} · '
                f'similitud {c["similitud"]:.3f}<br>{c["chunk_texto"]}</div>',
                unsafe_allow_html=True)
    st.caption(f"⏱️ {r['tiempo_ms']} ms · guardada como consulta #{r['id_consulta']}")


# ---------- Historial ----------
# Se vuelven a dibujar todas las preguntas y respuestas anteriores
for numero, mensaje in enumerate(st.session_state["chat"]):
    with st.chat_message("user", avatar="🧑"):
        st.markdown(mensaje["pregunta"])
    with st.chat_message("assistant", avatar="🎬"):
        mostrar_respuesta(numero, mensaje["resultado"])

# ---------- Preguntas de ejemplo ----------
ejemplo = None
if not st.session_state["chat"]:
    st.markdown("**Prueba con una de estas preguntas:**")
    ejemplo = st.pills("Ejemplos", label_visibility="collapsed", options=[
        "Recomiéndame una comedia para ver en familia esta noche",
        "Quiero ver algo de terror el fin de semana",
        "Una película de ciencia ficción que haga pensar",
        "¿Qué dijo la crítica sobre la actuación en El caballero oscuro?",
        "¿De qué trata Parásitos?",
        "¿Cuáles son las películas más vistas?",
    ])

# ---------- Nueva pregunta ----------
# chat_input: caja de texto del chat; si no escribió nada, se usa el ejemplo elegido
pregunta = st.chat_input("Escribe tu pregunta, por ejemplo: una animada para ir con niños mañana") or ejemplo
if pregunta:
    with st.chat_message("user", avatar="🧑"):
        st.markdown(pregunta)
    with st.chat_message("assistant", avatar="🎬"):
        with st.spinner("Buscando en críticas, reseñas y funciones..."):
            try:
                # Aquí se ejecuta el RAG completo (varias consultas SQL + llamadas al LLM)
                resultado = responder(pregunta, estrategia=estrategia, k=k)
            except Exception as error:   # por ejemplo, si Groq no responde
                st.error(f"No pude responder: {error}")
                st.stop()
        # Se guarda la pregunta y el resultado en el historial y se dibuja la respuesta
        resultado["estrategia"], resultado["k"] = estrategia, k
        st.session_state["chat"].append({"pregunta": pregunta, "resultado": resultado})
        mostrar_respuesta(len(st.session_state["chat"]) - 1, resultado)
