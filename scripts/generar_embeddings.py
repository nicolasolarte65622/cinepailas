# =====================================================
# Cinepailas - scripts/generar_embeddings.py  (Fase 3)
# 1) Corta los 280 documentos con las 3 estrategias de chunking,
#    convierte cada chunk en vector (MiniLM multilingüe, 384) y lo guarda
#    en embeddings_texto.
# 2) Convierte cada afiche en vector (CLIP, 512) y lo guarda en embeddings_imagen.
#
# La primera vez descarga los modelos (~1 GB), después ya quedan guardados.
# Se corre dentro del contenedor con:
#   docker compose exec app python scripts/generar_embeddings.py
# Para borrar los embeddings y generarlos otra vez:
#   docker compose exec app python scripts/generar_embeddings.py --reiniciar
# Para rehacer solo algunas estrategias (los afiches y las demás se quedan):
#   docker compose exec app python scripts/generar_embeddings.py --rehacer sentence-aware semantic
# =====================================================
# sys: argumentos; time: medir tiempos; BytesIO: abrir una imagen descargada en memoria
import sys
import time
from io import BytesIO
from pathlib import Path

# requests: descargar afiches; PIL: abrir imágenes
# execute_values: inserta muchas filas en un solo INSERT (mucho más rápido)
import requests
from PIL import Image
from psycopg2.extras import execute_values

# Agrega la carpeta del proyecto a la ruta para importar los módulos propios
sys.path.append(str(Path(__file__).resolve().parent.parent))
from chunking import ESTRATEGIAS, hacer_chunks  # noqa: E402
from db import conectar, contar_filas  # noqa: E402
from modelos import modelo_clip, modelo_texto, vector_a_texto  # noqa: E402

# Carpeta con los afiches descargados (<proyecto>/data/afiches)
CARPETA_AFICHES = Path(__file__).resolve().parent.parent / "data" / "afiches"


def embeddings_de_texto():
    """Chunking + embeddings de todos los documentos, estrategia por estrategia.

    Para cada estrategia:
      1) se calculan TODOS los chunks y vectores en memoria (no se toca la base);
      2) se abre una conexión nueva, se insertan todos de una vez y se confirma.
    Así la conexión con Neon dura pocos segundos y no se cae mientras el
    modelo calcula. Si una estrategia ya estaba guardada, se salta.
    """
    # Recibe: nada. No devuelve nada; llena la tabla embeddings_texto.
    # SQL 1: id y texto de todos los documentos (sinopsis, reseñas y críticas)
    with conectar() as conexion, conexion.cursor() as cursor:
        cursor.execute("""
            SELECT d.id_documento, d.texto
            FROM documento AS d
            ORDER BY d.id_documento;
        """)
        documentos = cursor.fetchall()
        # Estrategias que ya tienen chunks guardados
        # SQL 2: DISTINCT = estrategias que ya tienen chunks (para no repetirlas)
        cursor.execute("SELECT DISTINCT e.estrategia_chunking FROM embeddings_texto AS e;")
        hechas = {fila[0] for fila in cursor.fetchall()}

    modelo = modelo_texto()

    for estrategia in ESTRATEGIAS:
        if estrategia in hechas:
            print(f"ℹ️  {estrategia}: ya estaba guardada, se salta")
            continue

        # ---------- 1) Calcular (solo Python, sin base de datos) ----------
        inicio = time.time()
        filas = []
        for numero, (id_documento, texto) in enumerate(documentos, start=1):
            # Se descartan chunks vacíos (por ejemplo, si un documento no tiene texto)
            chunks = [c for c in hacer_chunks(texto, estrategia) if c.strip()]
            if not chunks:
                continue
            # Se vectorizan todos los chunks del documento de una vez (más rápido)
            vectores = modelo.encode(chunks, normalize_embeddings=True)
            # chunk_id empieza en 0 (CHECK chunk_id >= 0 del esquema)
            for chunk_id, (chunk, vector) in enumerate(zip(chunks, vectores)):
                filas.append((id_documento, chunk_id, estrategia, chunk, vector_a_texto(vector)))
            if numero % 40 == 0:
                print(f"   {estrategia}: {numero}/{len(documentos)} documentos...")

        # ---------- 2) Guardar todo de una vez (conexión nueva y corta) ----------
        with conectar() as conexion, conexion.cursor() as cursor:
            # SQL: INSERT masivo; execute_values reemplaza "VALUES %s" por muchas filas
            # (de a 200 por envío). El template convierte el texto del vector a tipo vector.
            execute_values(cursor, """
                INSERT INTO embeddings_texto
                    (id_documento, chunk_id, estrategia_chunking, chunk_texto, vector_embedding)
                VALUES %s;
            """, filas, template="(%s, %s, %s, %s, %s::vector)", page_size=200)
        # al salir del "with" la transacción se confirma (commit) automáticamente
        print(f"✅ {estrategia}: {len(filas)} chunks guardados ({time.time() - inicio:.0f} s)")


def abrir_afiche(id_pelicula, url_imagen):
    """Abre el afiche desde data/afiches/; si no está, lo descarga de TMDB."""
    # Recibe: el id de la película y la URL. Devuelve: la imagen en RGB.
    archivo = CARPETA_AFICHES / f"{id_pelicula}.jpg"
    if archivo.exists():
        return Image.open(archivo).convert("RGB")
    # Si no está descargado, se baja de internet
    respuesta = requests.get(url_imagen, timeout=30)
    return Image.open(BytesIO(respuesta.content)).convert("RGB")


def embeddings_de_imagenes():
    """CLIP convierte los PÍXELES de cada afiche (no la URL) en un vector de 512."""
    # Recibe: nada. Llena la tabla embeddings_imagen.
    # SQL 1: id, película y URL de todos los afiches (tabla imagen)
    with conectar() as conexion, conexion.cursor() as cursor:
        cursor.execute("SELECT i.id_imagen, i.id_pelicula, i.url_imagen FROM imagen AS i ORDER BY i.id_imagen;")
        imagenes = cursor.fetchall()

    # Calcular (sin base de datos)
    afiches = [abrir_afiche(id_pelicula, url) for _, id_pelicula, url in imagenes]
    vectores = modelo_clip().encode(afiches, normalize_embeddings=True, batch_size=8)
    filas = [(id_imagen, vector_a_texto(vector)) for (id_imagen, _, _), vector in zip(imagenes, vectores)]

    # Guardar (conexión nueva y corta)
    with conectar() as conexion, conexion.cursor() as cursor:
        # SQL 2: INSERT masivo en embeddings_imagen (id_imagen + vector de 512)
        execute_values(cursor, "INSERT INTO embeddings_imagen (id_imagen, vector_embedding) VALUES %s;",
                       filas, template="(%s, %s::vector)")
    print(f"✅ {len(filas)} afiches vectorizados con CLIP")


def resumen(cursor):
    """Muestra cuántos chunks quedaron por estrategia y tipo de documento.
    Sirve para la sustentación: se ve que las estrategias cortan distinto."""
    # Recibe: un cursor. Imprime una tabla en consola.
    # SQL: une embeddings_texto con documento para agrupar por estrategia Y tipo.
    # COUNT(*) = chunks; ::numeric evita división entera; AVG(LENGTH) = tamaño promedio.
    cursor.execute("""
        SELECT e.estrategia_chunking, d.tipo,
               COUNT(*)                                     AS chunks,
               ROUND(COUNT(*)::numeric / COUNT(DISTINCT d.id_documento), 1) AS chunks_por_doc,
               ROUND(AVG(LENGTH(e.chunk_texto)))            AS caracteres_promedio
        FROM embeddings_texto AS e
        JOIN documento AS d ON d.id_documento = e.id_documento
        GROUP BY e.estrategia_chunking, d.tipo
        ORDER BY d.tipo, e.estrategia_chunking;
    """)
    print(f"\n{'estrategia':<16}{'tipo':<10}{'chunks':>8}{'por doc':>10}{'caract. prom.':>15}")
    for estrategia, tipo, chunks, por_doc, caracteres in cursor.fetchall():
        print(f"{estrategia:<16}{tipo:<10}{chunks:>8}{por_doc:>10}{caracteres:>15}")


def main():
    # Antes de empezar se revisa que haya documentos cargados (Fase 2)
    with conectar() as conexion, conexion.cursor() as cursor:
        if contar_filas(cursor, "documento") == 0:
            sys.exit("❌ Primero corre los scripts de la Fase 2")
        if "--reiniciar" in sys.argv:
            # resultado apunta a embeddings_texto, así que se borra primero
            # SQL: DELETE sin WHERE borra todas las filas de la tabla
            cursor.execute("DELETE FROM resultado;")
            cursor.execute("DELETE FROM embeddings_texto;")
            cursor.execute("DELETE FROM embeddings_imagen;")
            print("⚠️  Embeddings anteriores borrados")
        if "--rehacer" in sys.argv:
            # Rehace solo las estrategias que se escriben después de --rehacer, por ejemplo:
            #   python scripts/generar_embeddings.py --rehacer sentence-aware semantic
            rehacer = [e for e in sys.argv[sys.argv.index("--rehacer") + 1:] if e in ESTRATEGIAS]
            # Primero los resultados de consultas que apuntan a esos chunks (FK de resultado)
            # SQL: DELETE ... USING es un DELETE con JOIN: borra los resultados cuyo
            # chunk (id_embedding) pertenece a una de las estrategias a rehacer
            cursor.execute("""
                DELETE FROM resultado AS r
                USING embeddings_texto AS e
                WHERE e.id_embedding = r.id_embedding AND e.estrategia_chunking = ANY(%s);
            """, (rehacer,))
            # SQL: luego se borran los chunks de esas estrategias
            cursor.execute("DELETE FROM embeddings_texto AS e WHERE e.estrategia_chunking = ANY(%s);", (rehacer,))
            print(f"⚠️  Chunks borrados para rehacer: {', '.join(rehacer)}")
        imagenes_hechas = contar_filas(cursor, "embeddings_imagen") > 0

    print("Cargando modelos (la primera vez se descargan, puede tardar unos minutos)...")
    # Se cargan los modelos antes, para que la descarga no pase en medio del trabajo
    modelo_texto()
    modelo_clip()

    embeddings_de_texto()

    if imagenes_hechas:
        print("ℹ️  embeddings_imagen ya tenía datos, se salta")
    else:
        embeddings_de_imagenes()

    # Resumen final: chunks por estrategia y total de filas de cada tabla
    with conectar() as conexion, conexion.cursor() as cursor:
        resumen(cursor)
        print(f"\n🎉 embeddings_texto: {contar_filas(cursor, 'embeddings_texto')} filas · "
              f"embeddings_imagen: {contar_filas(cursor, 'embeddings_imagen')} filas")


if __name__ == "__main__":
    main()
