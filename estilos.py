# =====================================================
# Cinepailas - estilos.py
# Apariencia de cine que comparten todas las páginas:
#   - CSS (colores, tipografía de cartelera, tarjetas, mapa de asientos)
#   - pequeñas funciones para dibujar piezas que se repiten (encabezado, afiche)
# =====================================================
# Path: manejar rutas de archivos; streamlit: para insertar el CSS y las imágenes
from pathlib import Path

import streamlit as st

# Carpeta donde están los afiches descargados: <carpeta del proyecto>/data/afiches
CARPETA_AFICHES = Path(__file__).resolve().parent / "data" / "afiches"

# Texto CSS que se inserta en todas las páginas (no es Python, es el estilo de la web)
CSS = """
<style>
/* Tipografías: Bebas Neue para títulos (estilo marquesina) e Inter para el texto */
@import url('https://fonts.googleapis.com/css2?family=Bebas+Neue&family=Inter:wght@400;600&display=swap');

html, body, [class*="css"] { font-family: 'Inter', sans-serif; }
h1, h2, h3 { font-family: 'Bebas Neue', sans-serif !important; letter-spacing: 1.5px; }

/* Fondo con un brillo rojo suave arriba, como las luces de una sala */
.stApp {
    background: radial-gradient(1200px 500px at 50% -150px, rgba(229, 9, 20, 0.25), transparent 70%),
                #0B0B0F;
}

/* Barra lateral */
section[data-testid="stSidebar"] { background: #121218; border-right: 1px solid #2A2A35; }

/* Encabezado de cada página */
.encabezado { padding: 0.2rem 0 1rem 0; border-bottom: 2px solid #E50914; margin-bottom: 1.2rem; }
.encabezado h1 { margin: 0; font-size: 3rem; color: #FFFFFF; }
.encabezado p  { margin: 0; color: #B3B3C0; }

/* Etiquetas pequeñas (clasificación, género, filtros detectados) */
.etiqueta {
    display: inline-block; padding: 2px 10px; margin: 2px 4px 2px 0; border-radius: 999px;
    font-size: 0.75rem; font-weight: 600; background: #2A2A35; color: #F5F5F5;
}
.etiqueta.roja    { background: #E50914; color: white; }
.etiqueta.dorada  { background: #F5C518; color: #111; }
.etiqueta.gris    { background: #3A3A48; color: #B3B3C0; }

/* Título debajo de cada afiche */
.titulo-afiche { font-weight: 600; font-size: 0.95rem; margin-top: 0.3rem; line-height: 1.2; }
.subtitulo     { color: #9A9AA8; font-size: 0.8rem; }

/* Fragmentos (chunks) usados como fuente por la IA */
.fuente {
    border-left: 3px solid #E50914; background: #16161D; padding: 0.6rem 0.8rem;
    border-radius: 6px; margin-bottom: 0.5rem; font-size: 0.88rem;
}

/* Pantalla del mapa de asientos */
.pantalla {
    text-align: center; color: #B3B3C0; font-size: 0.8rem; letter-spacing: 6px;
    border-top: 4px solid #E50914; border-radius: 50% 50% 0 0 / 30px 30px 0 0;
    padding-top: 0.5rem; margin: 0 8% 1.2rem 8%;
    box-shadow: 0 -8px 25px rgba(229, 9, 20, 0.35);
}

/* Botones de los asientos: más pequeños y compactos */
div[class*="st-key-asiento_"] button {
    min-height: 2rem; height: 2rem; padding: 0; font-size: 0.7rem; border-radius: 8px 8px 4px 4px;
}
div[class*="st-key-asiento_"] button:disabled { background: #3A3A48; color: #5A5A68; border-color: #3A3A48; }
.letra-fila { text-align: center; color: #9A9AA8; font-weight: 600; padding-top: 0.35rem; }

/* Boleta impresa al terminar la compra */
.boleta {
    background: linear-gradient(135deg, #1E1E28, #2A1416); border: 1px dashed #E50914;
    border-radius: 12px; padding: 1rem 1.2rem;
}
</style>
"""


def aplicar_estilo():
    """Inserta el CSS de cine en la página actual."""
    # unsafe_allow_html=True deja que Streamlit acepte etiquetas HTML/CSS
    st.markdown(CSS, unsafe_allow_html=True)


def encabezado(titulo, subtitulo=""):
    """Título grande de la página con una línea roja debajo."""
    # Recibe: título y subtítulo. Dibuja un bloque HTML con la clase "encabezado" del CSS.
    st.markdown(f'<div class="encabezado"><h1>{titulo}</h1><p>{subtitulo}</p></div>', unsafe_allow_html=True)


def etiquetas(textos, estilo=""):
    """Dibuja una fila de etiquetas redondeadas."""
    # Recibe: lista de textos y un estilo (roja, dorada, gris). Une un <span> por texto.
    html = "".join(f'<span class="etiqueta {estilo}">{t}</span>' for t in textos if t)
    st.markdown(html, unsafe_allow_html=True)


def afiche(id_pelicula, url_imagen=None):
    """Muestra el afiche: primero el archivo descargado en data/afiches/, si no, la URL de TMDB."""
    # Recibe: el id de la película y la URL. Busca el archivo <id>.jpg en data/afiches
    archivo = CARPETA_AFICHES / f"{id_pelicula}.jpg"
    if archivo.exists():
        st.image(str(archivo), width="stretch")
    elif url_imagen:
        st.image(url_imagen, width="stretch")


def estrellas(calificacion):
    """3 -> '★★★☆☆'"""
    # Recibe: un número de 1 a 5 (o None). Devuelve: estrellas llenas y vacías.
    if calificacion is None:
        return ""
    # Se redondea al entero más cercano (3.6 -> 4)
    entero = int(round(float(calificacion)))
    return "★" * entero + "☆" * (5 - entero)


def pesos(valor):
    """14000 -> '$14.000' (formato colombiano)."""
    # Python pone comas de miles (14,000); se cambian por puntos como en Colombia
    return "$" + f"{float(valor):,.0f}".replace(",", ".")
