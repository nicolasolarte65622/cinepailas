# =====================================================
# Página: Experimento (RF-06)
# Compara las 3 estrategias de chunking con las métricas RAGAS
# guardadas en la tabla evaluacion (faithfulness, answer_relevancy, context_recall).
# =====================================================
# json/Path: leer el archivo de preguntas; altair: gráficas; pandas: tablas
import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

# Funciones de db.py que ejecutan los SELECT sobre evaluacion, consulta y embeddings_texto
from db import chunks_por_estrategia, metricas_por_estrategia, metricas_por_pregunta, resumen_consultas
from estilos import encabezado

encabezado("Experimento de chunking", "30 preguntas × 3 estrategias = 90 consultas, k = 5, evaluadas con RAGAS.")

# Un color fijo por estrategia (siempre el mismo, en todas las gráficas)
ESTRATEGIAS = ["fixed-size", "sentence-aware", "semantic"]
COLORES = ["#338ced", "#e76624", "#00a888"]

# ---------- 1) Métricas RAGAS por estrategia ----------
st.subheader("Métricas RAGAS promedio por estrategia")
# SQL (db.metricas_por_estrategia): AVG de cada métrica agrupado por estrategia
metricas = pd.DataFrame(metricas_por_estrategia())

if metricas.empty:
    st.info("Todavía no hay evaluaciones. Corre el experimento (Fase 6): "
            "`docker compose exec app python scripts/experimento.py`")
else:
    columnas_metricas = ["faithfulness", "answer_relevancy", "context_recall"]
    # Los números vienen de PostgreSQL como Decimal; se pasan a float para graficar
    metricas[columnas_metricas + ["tiempo_ms"]] = metricas[columnas_metricas + ["tiempo_ms"]].astype(float)

    # Tarjetas: qué estrategia ganó en cada métrica
    tarjetas = st.columns(3)
    for tarjeta, metrica in zip(tarjetas, columnas_metricas):
        # idxmax: la fila con el valor más alto de esa métrica
        mejor = metricas.loc[metricas[metrica].idxmax()]
        tarjeta.metric(metrica, f"{mejor[metrica]:.3f}", f"mejor: {mejor['estrategia_chunking']}", delta_color="off")

    # Gráfica de barras agrupadas: una barra por estrategia dentro de cada métrica
    # melt pasa la tabla de "ancha" a "larga": una fila por (estrategia, métrica, valor)
    largo = metricas.melt(id_vars="estrategia_chunking", value_vars=columnas_metricas,
                          var_name="métrica", value_name="valor")
    grafica = (
        alt.Chart(largo)
        .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4, size=28)
        .encode(
            x=alt.X("métrica:N", title=None, sort=columnas_metricas, axis=alt.Axis(labelAngle=0)),
            xOffset=alt.XOffset("estrategia_chunking:N", sort=ESTRATEGIAS),
            y=alt.Y("valor:Q", title="Promedio (0 a 1)", scale=alt.Scale(domain=[0, 1])),
            color=alt.Color("estrategia_chunking:N", title="Estrategia",
                            scale=alt.Scale(domain=ESTRATEGIAS, range=COLORES),
                            legend=alt.Legend(orient="top")),
            tooltip=[alt.Tooltip("estrategia_chunking:N", title="Estrategia"),
                     alt.Tooltip("métrica:N", title="Métrica"),
                     alt.Tooltip("valor:Q", title="Promedio", format=".3f")],
        )
        .properties(height=360)
        .configure_view(stroke=None)
        .configure_axis(gridColor="#2A2A35", domainColor="#3A3A48", labelColor="#B3B3C0", titleColor="#B3B3C0")
        .configure_legend(labelColor="#F5F5F5", titleColor="#B3B3C0")
    )
    st.altair_chart(grafica, width="stretch")

    st.dataframe(metricas.rename(columns={"estrategia_chunking": "estrategia", "tiempo_ms": "tiempo promedio (ms)"}),
                 hide_index=True, width="stretch")

with st.expander("Ver la consulta SQL (sección 7.3 de la Entrega 1)"):
    # Solo se MUESTRA el texto del SQL (no se ejecuta aquí)
    st.code("""SELECT c.estrategia_chunking,
       ROUND(AVG(e.faithfulness), 3)     AS faithfulness,
       ROUND(AVG(e.answer_relevancy), 3) AS answer_relevancy,
       ROUND(AVG(e.context_recall), 3)   AS context_recall
FROM evaluacion AS e
JOIN consulta AS c ON c.id_consulta = e.id_consulta
JOIN pregunta AS p ON p.id_pregunta = c.id_pregunta
WHERE p.ground_truth IS NOT NULL
GROUP BY c.estrategia_chunking
ORDER BY context_recall DESC;""", language="sql")

# ---------- 1b) Por tipo de pregunta (hipótesis de la sección 7.4) ----------
# El tipo de cada pregunta está en docs/preguntas_experimento.json
preguntas = json.loads((Path(__file__).resolve().parent.parent / "docs" / "preguntas_experimento.json")
                       .read_text(encoding="utf-8"))
NOMBRES_CATEGORIA = {"sinopsis_resenas": "Sinopsis y reseñas", "criticas": "Críticas extensas",
                     "hibrida": "Híbridas (con filtros)"}
# Diccionario pregunta -> categoría (para agrupar las métricas por tipo de pregunta)
categoria_de = {p["texto"]: NOMBRES_CATEGORIA[p["categoria"]] for p in preguntas}
# SQL (db.metricas_por_pregunta): métricas de cada una de las 90 consultas
detalle = pd.DataFrame(metricas_por_pregunta())
if not detalle.empty:
    st.subheader("context_recall por tipo de pregunta")
    st.caption("Hipótesis: semantic obtiene el mayor context_recall en las preguntas sobre críticas extensas; "
               "en sinopsis y reseñas cortas las tres estrategias dan resultados parecidos.")
    detalle["tipo de pregunta"] = detalle["texto"].map(categoria_de).fillna("Otra")
    for columna in ["faithfulness", "answer_relevancy", "context_recall"]:
        detalle[columna] = detalle[columna].astype(float)
    # pivot_table: filas = tipo de pregunta, columnas = estrategia, valor = promedio de context_recall
    por_tipo = detalle.pivot_table(index="tipo de pregunta", columns="estrategia_chunking",
                                   values="context_recall", aggfunc="mean")
    st.dataframe(por_tipo[[e for e in ESTRATEGIAS if e in por_tipo.columns]], width="stretch",
                 column_config={e: st.column_config.NumberColumn(e, format="%.3f") for e in ESTRATEGIAS})
    with st.expander("Ver las métricas de cada una de las 90 consultas"):
        st.dataframe(detalle[["tipo de pregunta", "texto", "estrategia_chunking", "faithfulness",
                              "answer_relevancy", "context_recall", "tiempo_respuesta_ms"]]
                     .rename(columns={"texto": "pregunta", "estrategia_chunking": "estrategia"}),
                     hide_index=True, width="stretch")

with st.expander("Ver las 30 preguntas del experimento con su ground_truth"):
    st.dataframe(pd.DataFrame([{"tipo": NOMBRES_CATEGORIA[p["categoria"]], "pregunta": p["texto"],
                                "ground_truth": p["ground_truth"]} for p in preguntas]),
                 hide_index=True, width="stretch")

# ---------- 2) Cómo cortó cada estrategia ----------
st.subheader("Chunks generados por estrategia")
st.caption("En las críticas largas es donde las estrategias se diferencian; sinopsis y reseñas casi no se dividen.")
# SQL (db.chunks_por_estrategia): chunks por estrategia y tipo de documento
chunks = pd.DataFrame(chunks_por_estrategia())
if not chunks.empty:
    # pivot: filas = tipo de documento, columnas = estrategia
    tabla = chunks.pivot(index="tipo", columns="estrategia_chunking", values="chunks_por_documento")
    st.dataframe(tabla[[e for e in ESTRATEGIAS if e in tabla.columns]].astype(float),
                 width="stretch", column_config={e: st.column_config.NumberColumn(e, format="%.1f")
                                                 for e in ESTRATEGIAS})
    st.caption("Valores = chunks promedio por documento.")

# ---------- 3) Uso del asistente ----------
st.subheader("Consultas registradas")
# SQL (db.resumen_consultas): COUNT de consultas por tipo_consulta
uso = resumen_consultas()
columnas = st.columns(max(len(uso), 1))
for columna, fila in zip(columnas, uso):
    columna.metric(fila["tipo_consulta"], fila["cantidad"])
