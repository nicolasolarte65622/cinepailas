# =====================================================
# Cinepailas - app.py
# Programa principal de Streamlit. Solo hace dos cosas:
#   1) configura la página y aplica el estilo de cine;
#   2) arma el menú lateral con las 6 páginas (cada una está en pages/).
# Se abre en http://localhost:8501
# =====================================================
# streamlit: la librería que dibuja la página web con Python
import streamlit as st

# Funciones propias: registro del SQL ejecutado (db.py) y estilo visual (estilos.py)
from db import empezar_registro_sql, sql_registradas
from estilos import aplicar_estilo

# Título de la pestaña del navegador, ícono y página a todo lo ancho
st.set_page_config(page_title="Cinepailas", page_icon="🎬", layout="wide")
# Se inserta el CSS de cine (colores, letras) en la página
aplicar_estilo()

# Cada página es un archivo de la carpeta pages/
paginas = [
    st.Page("pages/asistente.py", title="Asistente IA", icon="🤖", default=True),
    st.Page("pages/cartelera.py", title="Cartelera", icon="🎬"),
    st.Page("pages/detalle.py", title="Detalle de película", icon="🎞️"),
    st.Page("pages/comprar.py", title="Comprar boleta", icon="🎟️"),
    st.Page("pages/afiches.py", title="Buscar por afiche", icon="🖼️"),
    st.Page("pages/experimento.py", title="Experimento", icon="📊"),
]

# Logo y nombre en la barra lateral
st.sidebar.markdown(
    "<h2 style='margin-bottom:0'>🎬 CINEPAILAS</h2>"
    "<p style='color:#9A9AA8;margin-top:0'>Cine con asistente inteligente</p>",
    unsafe_allow_html=True,
)

# st.navigation arma el menú con la lista de páginas y devuelve la página elegida
navegacion = st.navigation(paginas)
empezar_registro_sql()   # lista vacía: aquí se van anotando los SQL que ejecute la página
# Ejecuta (dibuja) la página que el usuario eligió en el menú
navegacion.run()

# Al final de cada página: el SQL exacto que se ejecutó para dibujarla (para la sustentación).
# El asistente no lo necesita aquí porque muestra el SQL debajo de cada respuesta.
if navegacion.title != "Asistente IA" and sql_registradas():
    st.divider()
    with st.expander(f"🔍 Ver consultas SQL de esta página ({len(sql_registradas())})"):
        for nombre, sql in sql_registradas():
            st.markdown(f"**{nombre}**")
            st.code(sql, language="sql")
