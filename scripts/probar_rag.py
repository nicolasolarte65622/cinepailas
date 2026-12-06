# =====================================================
# Cinepailas - scripts/probar_rag.py  (Fase 4)
# Hace unas preguntas de prueba al asistente desde la consola,
# para comprobar que el RAG funciona antes de construir la app.
#
# Se corre dentro del contenedor con:
#   docker compose exec app python scripts/probar_rag.py
# O con una pregunta propia:
#   docker compose exec app python scripts/probar_rag.py "una película de terror para esta noche"
# =====================================================
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))
from db import formato_fecha_hora  # noqa: E402
from rag import buscar_afiches, responder  # noqa: E402

PREGUNTAS_DE_PRUEBA = [
    "Recomiéndame una comedia para ver en familia esta noche",     # híbrida + RF-08
    "¿Qué dijo la crítica sobre la música de Interstellar?",       # crítica, sin RF-08
    "Quiero ver algo de terror el fin de semana",                  # filtro de género y día
    "¿De qué trata El padrino?",                                   # película SIN funciones
]


def mostrar(pregunta, estrategia="semantic", k=5):
    print("=" * 80)
    print(f"❓ {pregunta}   (estrategia: {estrategia}, k = {k})")
    r = responder(pregunta, estrategia=estrategia, k=k)
    print(f"🔎 Filtros detectados: {r['filtros']}")
    print("📚 Chunks recuperados:")
    for i, c in enumerate(r["chunks"], start=1):
        print(f"   [{i}] {c['similitud']:.3f} · {c['titulo']} ({c['tipo']}): {c['chunk_texto'][:90]}...")
    if r["funciones"] is not None:
        print("🎟️  Funciones disponibles (RF-08):")
        for c in {c["id_pelicula"]: c for c in r["chunks"]}.values():
            lista = r["funciones"].get(c["id_pelicula"], [])
            texto = ", ".join(f"{formato_fecha_hora(f['fecha_hora'])} ({f['libres']} libres)" for f in lista)
            print(f"   - {c['titulo']}: {texto or 'sin funciones disponibles'}")
    print(f"🤖 Respuesta:\n{r['respuesta']}")
    print(f"🖼️  Afiches: {', '.join(a['titulo'] for a in r['afiches'])}")
    print(f"⏱️  {r['tiempo_ms']} ms · guardada como consulta #{r['id_consulta']}")


def main():
    preguntas = sys.argv[1:] or PREGUNTAS_DE_PRUEBA
    for pregunta in preguntas:
        mostrar(pregunta)

    print("=" * 80)
    descripcion = "un afiche oscuro con un hombre de traje"
    print(f"🖼️  Búsqueda por afiche (CLIP): '{descripcion}'")
    for a in buscar_afiches(descripcion, k=5):
        print(f"   {a['similitud']:.3f} · {a['titulo']}")


if __name__ == "__main__":
    main()
