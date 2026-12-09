# =====================================================
# Página: Buscar por afiche (búsquedas multimodales con CLIP)
# CLIP pone textos e imágenes en el MISMO espacio de 512 números,
# así que se puede comparar cualquier cosa con cualquier cosa:
#   Pestaña 1) texto  -> imagen: describes un afiche y se buscan los afiches (RF-03)
#   Pestaña 2) imagen -> imagen: subes una imagen y se buscan afiches parecidos
#   Pestaña 3) imagen -> texto:  subes una imagen y se buscan las sinopsis más cercanas
# (La cuarta, texto -> texto, es el RAG de la página "Asistente IA".)
# =====================================================
# hashlib: calcula una "huella" (md5) de la imagen para saber si cambió
# PIL (Pillow): abre imágenes en Python
import hashlib

import streamlit as st
from PIL import Image

# Funciones de búsqueda con CLIP (rag.py) y de consulta SQL (db.py)
from estilos import CARPETA_AFICHES, afiche, encabezado
from rag import buscar_afiches, buscar_afiches_por_imagen, buscar_textos_por_imagen
from db import consultar

encabezado("Buscar por afiche", "Búsquedas multimodales con CLIP: texto → imagen, imagen → imagen e imagen → texto.")


def mostrar_afiches(resultados, prefijo):
    """Dibuja los afiches encontrados en filas de 6, con su similitud y botón de detalle."""
    # Recibe: la lista de resultados y un prefijo (para claves únicas de botones).
    POR_FILA = 6
    for inicio in range(0, len(resultados), POR_FILA):
        columnas = st.columns(POR_FILA)
        for posicion, (columna, r) in enumerate(zip(columnas, resultados[inicio:inicio + POR_FILA]), start=inicio + 1):
            with columna:
                afiche(r["id_pelicula"], r["url_imagen"])
                st.markdown(f'<div class="titulo-afiche">{posicion}. {r["titulo"]}</div>'
                            f'<div class="subtitulo">similitud {r["similitud"]:.3f}</div>', unsafe_allow_html=True)
                if st.button("Ver detalle", key=f"{prefijo}_{r['id_pelicula']}", width="stretch"):
                    st.session_state["id_pelicula"] = r["id_pelicula"]
                    st.switch_page("pages/detalle.py")


def elegir_imagen(prefijo):
    """Deja subir una imagen o escoger un afiche del catálogo (útil para la demo).

    Devuelve (imagen PIL, nombre, bytes) o (None, None, None) si aún no hay imagen."""
    # Recibe: un prefijo (para que cada pestaña tenga sus propios controles).
    origen = st.radio("¿De dónde sale la imagen?", ["Subir una imagen", "Usar un afiche del catálogo"],
                      horizontal=True, key=f"{prefijo}_origen")
    if origen == "Subir una imagen":
        archivo = st.file_uploader("Imagen (JPG o PNG)", type=["jpg", "jpeg", "png", "webp"], key=f"{prefijo}_archivo")
        if archivo is None:
            return None, None, None
        # getvalue(): los bytes del archivo subido
        datos = archivo.getvalue()
        return Image.open(archivo), archivo.name, datos

    # Afiches ya descargados en data/afiches/<id_pelicula>.jpg
    # SQL: id y título de todas las películas, en orden alfabético
    peliculas = consultar("SELECT id_pelicula, titulo FROM pelicula ORDER BY titulo;")
    # Se dejan solo las que tienen su archivo de afiche descargado
    peliculas = [p for p in peliculas if (CARPETA_AFICHES / f"{p['id_pelicula']}.jpg").exists()]
    if not peliculas:
        st.warning("No se encontraron afiches en data/afiches/. Sube una imagen.")
        return None, None, None
    elegida = st.selectbox("Afiche", peliculas, format_func=lambda p: p["titulo"], key=f"{prefijo}_catalogo")
    ruta = CARPETA_AFICHES / f"{elegida['id_pelicula']}.jpg"
    return Image.open(ruta), f"afiche de {elegida['titulo']}", ruta.read_bytes()


def buscar_una_vez(clave, funcion, imagen, nombre, datos, k):
    """Ejecuta la búsqueda solo si cambió la imagen o el k.

    Streamlit vuelve a correr la página con cada clic; sin esto, cada clic
    guardaría otra consulta repetida en la base de datos."""
    # Recibe: una clave, la función de búsqueda, la imagen, su nombre, sus bytes y k.
    # Devuelve: la lista de resultados (nueva o la que ya estaba guardada).
    huella = (hashlib.md5(datos).hexdigest(), k)
    if st.session_state.get(f"{clave}_huella") != huella:
        st.session_state[f"{clave}_resultados"] = funcion(imagen, nombre, k=k)
        st.session_state[f"{clave}_huella"] = huella
    return st.session_state[f"{clave}_resultados"]


# Tres pestañas, una por cada tipo de búsqueda
texto_imagen, imagen_imagen, imagen_texto = st.tabs(
    ["✍️ Texto → imagen", "🖼️ Imagen → imagen", "📝 Imagen → texto"])

# ---------- 1) Texto -> imagen ----------
with texto_imagen:
    st.caption("Describe cómo es el afiche y CLIP lo busca mirando las imágenes, no los títulos.")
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
    k = c2.number_input("Resultados", min_value=1, max_value=12, value=6, key="k_texto")

    if descripcion:
        with st.spinner("Comparando tu descripción con los 40 afiches..."):
            # rag.buscar_afiches: vector CLIP de la frase + SELECT ... ORDER BY <=> en embeddings_imagen
            resultados = buscar_afiches(descripcion, k=int(k))
        mostrar_afiches(resultados, "ti")
        st.caption("Quedó guardada como consulta 'vectorial' con el vector CLIP de la frase en query_embeddings.")

# ---------- 2) Imagen -> imagen ----------
with imagen_imagen:
    st.caption("Sube un afiche (o cualquier imagen) y CLIP busca los afiches que más se le parecen. "
               "El vector se calcula con clip-ViT-B-32, el mismo modelo de embeddings_imagen.")
    c1, c2 = st.columns([4, 1])
    with c1:
        imagen, nombre, datos = elegir_imagen("ii")
    k = c2.number_input("Resultados", min_value=1, max_value=12, value=6, key="k_ii")

    if imagen is not None:
        st.image(datos, caption=f"Imagen de consulta: {nombre}", width=160)
        with st.spinner("Calculando el vector de la imagen y comparando con los 40 afiches..."):
            # rag.buscar_afiches_por_imagen: vector CLIP de la imagen + mismo SELECT con <=>
            resultados = buscar_una_vez("ii", buscar_afiches_por_imagen, imagen, nombre, datos, int(k))
        mostrar_afiches(resultados, "ii")
        st.caption("Si la imagen es un afiche del catálogo, el primero es él mismo (similitud ≈ 1.000). "
                   "Quedó guardada como consulta 'vectorial' con el vector CLIP de la imagen y los afiches en resultado.")

# ---------- 3) Imagen -> texto ----------
with imagen_texto:
    st.caption("Sube una imagen y CLIP busca las sinopsis cuyo texto está más cerca de ella. "
               "Se compara la imagen con los chunks de sinopsis (sentence-aware) leídos por el lector de texto de CLIP.")
    c1, c2 = st.columns([4, 1])
    with c1:
        imagen, nombre, datos = elegir_imagen("it")
    k = c2.number_input("Resultados", min_value=1, max_value=10, value=5, key="k_it")

    if imagen is not None:
        st.image(datos, caption=f"Imagen de consulta: {nombre}", width=160)
        with st.spinner("Comparando la imagen con las sinopsis (la primera vez tarda unos segundos más)..."):
            # rag.buscar_textos_por_imagen: compara la imagen con los chunks de sinopsis
            resultados = buscar_una_vez("it", buscar_textos_por_imagen, imagen, nombre, datos, int(k))
        for posicion, r in enumerate(resultados, start=1):
            with st.container(border=True):
                col_afiche, col_texto = st.columns([1, 6])
                with col_afiche:
                    afiche(r["id_pelicula"], r["url_imagen"])
                with col_texto:
                    st.markdown(f"**{posicion}. {r['titulo']}** · similitud {r['similitud']:.3f}")
                    st.markdown(f'<div class="fuente">{r["chunk_texto"]}</div>', unsafe_allow_html=True)
                    if st.button("Ver detalle", key=f"it_{r['id_pelicula']}"):
                        st.session_state["id_pelicula"] = r["id_pelicula"]
                        st.switch_page("pages/detalle.py")
        st.caption("Quedó guardada como consulta 'vectorial' (estrategia sentence-aware) con el vector CLIP "
                   "de la imagen, y cada chunk devuelto en resultado con su id_embedding.")
