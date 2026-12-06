# =====================================================
# Cinepailas - chunking.py
# Las 3 estrategias para cortar un documento en pedazos (chunks).
# Cada función recibe un texto y devuelve una lista de textos (los chunks).
#
#   1) fixed-size:     128 tokens por chunk, 16 tokens de traslape (overlap).
#   2) sentence-aware: 3 oraciones por chunk, 1 oración de traslape.
#   3) semantic:       junta oraciones seguidas mientras hablen de lo mismo
#                      (similitud coseno >= 0.80) y no pasen de 128 tokens.
#
# Los parámetros son los de la Entrega 1 (sección 7.2).
# =====================================================
from functools import lru_cache

import nltk
from langchain_text_splitters import SentenceTransformersTokenTextSplitter

from modelos import NOMBRE_MODELO_TEXTO, modelo_texto

# ---------- Parámetros del experimento ----------
TOKENS_POR_CHUNK = 128      # límite del modelo multilingüe
OVERLAP_TOKENS = 16         # 12,5 % de traslape
ORACIONES_POR_CHUNK = 3
OVERLAP_ORACIONES = 1
UMBRAL_SEMANTICO = 0.80

ESTRATEGIAS = ["fixed-size", "sentence-aware", "semantic"]


def separar_oraciones(texto):
    """Parte un texto en oraciones con NLTK, usando las reglas del español."""
    return nltk.sent_tokenize(texto, language="spanish")


def contar_tokens(texto):
    """Cuenta cuántos tokens ve el modelo en un texto (con su propio tokenizador).
    Solo cuenta: si una oración pasa de 128 tokens, el tokenizador muestra un aviso
    ("longer than the specified maximum"), pero no es un error."""
    return len(modelo_texto().tokenizer.tokenize(texto))


# ---------- 1) Fixed-size ----------
@lru_cache(maxsize=None)
def _splitter_fijo():
    # SentenceTransformersTokenTextSplitter cuenta los tokens con el tokenizador
    # del MISMO modelo de embeddings, así cada chunk cabe exacto en lo que el modelo lee.
    return SentenceTransformersTokenTextSplitter(
        model_name=NOMBRE_MODELO_TEXTO,
        tokens_per_chunk=TOKENS_POR_CHUNK,
        chunk_overlap=OVERLAP_TOKENS,
    )


def chunks_fixed_size(texto):
    """Corta el texto cada 128 tokens, repitiendo 16 tokens entre un chunk y el siguiente.
    No mira dónde terminan las oraciones: puede cortar una idea (o una palabra) por la mitad.
    Esa es justamente su debilidad frente a las otras dos estrategias."""
    return _splitter_fijo().split_text(texto)


# ---------- 2) Sentence-aware ----------
def chunks_sentence_aware(texto):
    """Agrupa de a 3 oraciones. El siguiente chunk empieza con la última oración
    del anterior (overlap de 1), así no se pierde el hilo entre chunks."""
    oraciones = separar_oraciones(texto)
    paso = ORACIONES_POR_CHUNK - OVERLAP_ORACIONES   # avanzamos de 2 en 2
    chunks = []
    for inicio in range(0, len(oraciones), paso):
        grupo = oraciones[inicio:inicio + ORACIONES_POR_CHUNK]
        chunks.append(" ".join(grupo))
        if inicio + ORACIONES_POR_CHUNK >= len(oraciones):
            break   # ya incluimos la última oración
    return chunks


# ---------- 3) Semantic ----------
def chunks_semantic(texto):
    """Lógica propia:
    1. Se separan las oraciones con NLTK.
    2. Cada oración se convierte en vector con el modelo multilingüe.
    3. Se recorre la lista: si la oración actual se parece a la anterior
       (coseno >= 0.80) y el chunk no pasa de 128 tokens, se agrega al chunk;
       si no, se cierra el chunk y se empieza uno nuevo (cambio de tema).
    """
    oraciones = separar_oraciones(texto)
    if len(oraciones) <= 1:
        return oraciones

    # normalize_embeddings=True deja cada vector con largo 1,
    # así el producto punto entre dos vectores ES la similitud coseno
    vectores = modelo_texto().encode(oraciones, normalize_embeddings=True)

    chunks = []
    actual = [oraciones[0]]
    tokens_actual = contar_tokens(oraciones[0])
    for i in range(1, len(oraciones)):
        similitud = float(vectores[i - 1] @ vectores[i])   # coseno entre oraciones seguidas
        tokens_oracion = contar_tokens(oraciones[i])
        mismo_tema = similitud >= UMBRAL_SEMANTICO
        cabe = tokens_actual + tokens_oracion <= TOKENS_POR_CHUNK
        if mismo_tema and cabe:
            actual.append(oraciones[i])
            tokens_actual += tokens_oracion
        else:
            chunks.append(" ".join(actual))
            actual = [oraciones[i]]
            tokens_actual = tokens_oracion
    chunks.append(" ".join(actual))
    return chunks


def hacer_chunks(texto, estrategia):
    """Punto de entrada: corta el texto con la estrategia pedida."""
    if estrategia == "fixed-size":
        return chunks_fixed_size(texto)
    if estrategia == "sentence-aware":
        return chunks_sentence_aware(texto)
    if estrategia == "semantic":
        return chunks_semantic(texto)
    raise ValueError(f"Estrategia desconocida: {estrategia}")
