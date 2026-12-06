# =====================================================
# Cinepailas - scripts/crear_tablas.py  (Fase 1)
# Crea las 22 tablas en Neon ejecutando docs/schema.sql
# y después revisa que todas existan.
#
# Se corre dentro del contenedor con:
#   docker compose exec app python scripts/crear_tablas.py
# Para borrar todo y crearlo de nuevo (¡se pierden los datos!):
#   docker compose exec app python scripts/crear_tablas.py --reiniciar
# =====================================================
import sys
from pathlib import Path

# Permite importar db.py, que está en la carpeta de arriba (/app)
sys.path.append(str(Path(__file__).resolve().parent.parent))
from db import conectar  # noqa: E402

# Ruta del script SQL del esquema (no se modifica, es el de la Entrega 1)
RUTA_SCHEMA = Path(__file__).resolve().parent.parent / "docs" / "schema.sql"

# Las 22 tablas que deben quedar creadas, según el diseño lógico
TABLAS_ESPERADAS = [
    "usuario", "clasificacion", "director", "genero", "actor", "sala", "asiento",
    "metodo_pago", "pregunta", "pelicula", "pelicula_genero", "pelicula_actor",
    "imagen", "documento", "funcion", "boleta", "embeddings_texto",
    "embeddings_imagen", "consulta", "query_embeddings", "resultado", "evaluacion",
]


def tablas_existentes(cursor):
    """Devuelve la lista de tablas que hay hoy en el esquema 'public' de la base."""
    cursor.execute("""
        SELECT t.table_name
        FROM information_schema.tables AS t
        WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'
        ORDER BY t.table_name;
    """)
    return [fila[0] for fila in cursor.fetchall()]


def main():
    reiniciar = "--reiniciar" in sys.argv

    conexion = conectar()
    cursor = conexion.cursor()
    print("✅ Conectado a Neon")

    # Si piden reiniciar, se borran las tablas (CASCADE borra también sus FK)
    if reiniciar:
        print("⚠️  Borrando las tablas existentes...")
        for tabla in TABLAS_ESPERADAS:
            cursor.execute(f"DROP TABLE IF EXISTS {tabla} CASCADE;")
        conexion.commit()

    # Si ya hay tablas, no se vuelve a ejecutar el schema (daría error de "ya existe")
    if tablas_existentes(cursor):
        print("ℹ️  Las tablas ya existían, no se ejecuta schema.sql otra vez.")
    else:
        print(f"Ejecutando {RUTA_SCHEMA.name} ...")
        sql = RUTA_SCHEMA.read_text(encoding="utf-8")
        cursor.execute(sql)   # psycopg2 puede ejecutar varias sentencias de una vez
        conexion.commit()     # confirma los cambios en la base
        print("✅ schema.sql ejecutado sin errores")

    # ---------- Verificación ----------
    existentes = tablas_existentes(cursor)
    faltan = [t for t in TABLAS_ESPERADAS if t not in existentes]

    # Revisamos que la extensión pgvector esté activa (necesaria para VECTOR(384) y VECTOR(512))
    cursor.execute("SELECT e.extversion FROM pg_extension AS e WHERE e.extname = 'vector';")
    fila = cursor.fetchone()
    print(f"✅ pgvector activo (versión {fila[0]})" if fila else "❌ pgvector NO está activo")

    print(f"\nTablas encontradas: {len(existentes)}")
    for tabla in existentes:
        marca = "✅" if tabla in TABLAS_ESPERADAS else "  "
        print(f"  {marca} {tabla}")

    if faltan:
        print(f"\n❌ Faltan {len(faltan)} tablas: {', '.join(faltan)}")
    else:
        print(f"\n🎉 Están las {len(TABLAS_ESPERADAS)} tablas del esquema.")

    cursor.close()
    conexion.close()


if __name__ == "__main__":
    main()
