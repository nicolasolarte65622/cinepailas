# =====================================================
# Cinepailas - modelos.py
# Carga los modelos de IA UNA sola vez y los reutiliza.
# La primera vez se descargan de internet (HuggingFace) y quedan guardados
# en el volumen "modelos" de Docker, así que después cargan rápido.
# =====================================================
from functools import lru_cache

from sentence_transformers import SentenceTransformer

# Modelo de texto: multilingüe (entiende español), vectores de 384 números,
# lee como máximo 128 tokens por texto.
NOMBRE_MODELO_TEXTO = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# Modelo de imágenes: CLIP ViT-B/32, vectores de 512 números.
NOMBRE_MODELO_CLIP = "sentence-transformers/clip-ViT-B-32"

# Lector de TEXTO de CLIP en versión multilingüe: convierte una frase en español
# en un vector de 512 que queda en el MISMO espacio que los afiches de clip-ViT-B-32.
# (El lector de texto original de CLIP solo entiende inglés.)
NOMBRE_MODELO_CLIP_TEXTO = "sentence-transformers/clip-ViT-B-32-multilingual-v1"


# @lru_cache hace que la función solo se ejecute la primera vez;
# las siguientes veces devuelve el mismo modelo ya cargado en memoria.
@lru_cache(maxsize=None)
def modelo_texto():
    """Devuelve el modelo MiniLM multilingüe (texto -> vector de 384)."""
    return SentenceTransformer(NOMBRE_MODELO_TEXTO, device="cpu")


@lru_cache(maxsize=None)
def modelo_clip():
    """Devuelve el modelo CLIP (imagen -> vector de 512)."""
    return SentenceTransformer(NOMBRE_MODELO_CLIP, device="cpu")


@lru_cache(maxsize=None)
def modelo_clip_texto():
    """Devuelve el lector de texto multilingüe de CLIP (frase -> vector de 512)."""
    return SentenceTransformer(NOMBRE_MODELO_CLIP_TEXTO, device="cpu")


def vector_a_texto(vector):
    """Convierte un vector de números al formato que entiende pgvector: '[0.12,-0.5,...]'."""
    return "[" + ",".join(f"{numero:.6f}" for numero in vector) + "]"
