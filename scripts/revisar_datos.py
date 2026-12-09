# =====================================================
# Cinepailas - scripts/revisar_datos.py
# Revisión rápida de la base de datos (sirve para depurar y para la sustentación).
#
#   docker compose exec app python scripts/revisar_datos.py
#   docker compose exec app python scripts/revisar_datos.py Interstellar música
#      -> además muestra los chunks de esa película que contienen esa palabra
# =====================================================
import sys
from pathlib import Path

# Agrega la carpeta del proyecto a la ruta para poder importar db.py
sys.path.append(str(Path(__file__).resolve().parent.parent))
from db import conectar  # noqa: E402

with conectar() as conexion, conexion.cursor() as cursor:
    # 1) ¿Quedaron marcas de Wikipedia en las críticas?
    # SQL: cuenta las críticas cuyo texto todavía contiene "[cita requerida]".
    # LIKE con % busca el texto en cualquier parte; fetchone()[0] es el número.
    cursor.execute("""
        SELECT COUNT(*) FROM documento AS d
        WHERE d.tipo = 'critica' AND d.texto LIKE '%[cita requerida]%';
    """)
    print(f"Críticas que aún tienen '[cita requerida]': {cursor.fetchone()[0]}")

    # SQL: lo mismo pero en los chunks de embeddings_texto
    cursor.execute("""
        SELECT COUNT(*) FROM embeddings_texto AS e WHERE e.chunk_texto LIKE '%[cita requerida]%';
    """)
    print(f"Chunks que aún tienen '[cita requerida]': {cursor.fetchone()[0]}")

    # 2) Chunks por estrategia
    # SQL: GROUP BY estrategia + COUNT(*) = cuántos chunks hay por estrategia.
    # ORDER BY 1 = ordenar por la primera columna del SELECT.
    cursor.execute("""
        SELECT e.estrategia_chunking, COUNT(*) FROM embeddings_texto AS e
        GROUP BY e.estrategia_chunking ORDER BY 1;
    """)
    for estrategia, cantidad in cursor.fetchall():
        print(f"  {estrategia:<16}{cantidad} chunks")

    # 3) Chunks de una película que contienen una palabra
    if len(sys.argv) >= 3:
        # sys.argv[1] = título, sys.argv[2] = palabra (lo que se escribió al correr el script)
        titulo, palabra = sys.argv[1], sys.argv[2]
        # SQL: chunks 'semantic' de esa película que contienen la palabra.
        # ILIKE es como LIKE pero sin importar mayúsculas/minúsculas.
        cursor.execute("""
            SELECT d.tipo, e.estrategia_chunking, e.chunk_id, e.chunk_texto
            FROM embeddings_texto AS e
            JOIN documento AS d ON d.id_documento = e.id_documento
            JOIN pelicula  AS p ON p.id_pelicula = d.id_pelicula
            WHERE p.titulo ILIKE %s AND e.chunk_texto ILIKE %s AND e.estrategia_chunking = 'semantic'
            ORDER BY d.tipo, e.chunk_id;
        """, (f"%{titulo}%", f"%{palabra}%"))
        # (los % del ILIKE se agregaron en los parámetros, no dentro del SQL)
        filas = cursor.fetchall()
        print(f"\nChunks 'semantic' de '{titulo}' que dicen '{palabra}': {len(filas)}")
        for tipo, estrategia, chunk_id, texto in filas:
            print(f"  - ({tipo}, chunk {chunk_id}) {texto[:200]}")
