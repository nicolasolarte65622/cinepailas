# =====================================================
# Página: Buscar por afiche (RF-03, búsqueda texto -> imagen con CLIP)
# Se describe un afiche con palabras y CLIP encuentra los más parecidos.
# CLIP pone textos e imágenes en el MISMO espacio de 512 números,
# así que se puede comparar una frase con los píxeles de un afiche.
# =====================================================
import streamlit as st

from estilos import afiche, encabezado
from rag import buscar_afiches

encabezado("Buscar por afiche", "Describe cómo es el afiche y CLIP lo busca mirando las imágenes, no los títulos.")

ejemplo = st.pills("Ejemplos", label_visibility="collapsed", options=[
    "un afiche oscuro con un hombre de traje",
    "dibujos animados de colores con juguetes",
    "una nave espacial y planetas",
    "un payaso o una figura que da miedo",
    "una pareja bailando de noche",
    "un dinosaurio",
])
c1, c2 = st.columns([4, 1])
descripcion = c1.text_input("Descripción del afiche", value=ejemplo or "")
k = c2.number_input("Resultados", min_value=1, max_value=12, value=6)

if descripcion:
    with st.spinner("Comparando tu descripción con los 40 afiches..."):
        resultados = buscar_afiches(descripcion, k=int(k))

    POR_FILA = 6
    for inicio in range(0, len(resultados), POR_FILA):
        columnas = st.columns(POR_FILA)
        for posicion, (columna, r) in enumerate(zip(columnas, resultados[inicio:inicio + POR_FILA]), start=inicio + 1):
            with columna:
                afiche(r["id_pelicula"], r["url_imagen"])
                st.markdown(f'<div class="titulo-afiche">{posicion}. {r["titulo"]}</div>'
                            f'<div class="subtitulo">similitud {r["similitud"]:.3f}</div>', unsafe_allow_html=True)
                if st.button("Ver detalle", key=f"afiche_{r['id_pelicula']}", width="stretch"):
                    st.session_state["id_pelicula"] = r["id_pelicula"]
                    st.switch_page("pages/detalle.py")
    st.caption("La búsqueda quedó guardada como consulta 'vectorial' con su vector CLIP en query_embeddings.")
