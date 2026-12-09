# =====================================================
# Página: Comprar boleta (RF-07)
# 1) elegir película y función, 2) elegir asientos en el mapa de la sala,
# 3) registrar la venta en la tabla boleta (una boleta por asiento).
# =====================================================
# psycopg2: se importa para reconocer el error UniqueViolation (asiento ya vendido)
import psycopg2
import streamlit as st

# Funciones de db.py que hacen los SELECT y el INSERT de la venta
from db import (cartelera, datos_funcion, formato_fecha_hora, funciones_proximas, lista_peliculas,
                mapa_asientos, metodos_pago, usuarios, vender_boletas)
from estilos import afiche, encabezado, pesos

encabezado("Comprar boleta", "Elige la función y tus asientos en el mapa de la sala.")

# Boleta de la última compra (se muestra después de recargar la página)
# pop: saca el dato y lo borra, así la boleta se muestra una sola vez
compra = st.session_state.pop("ultima_compra", None)
if compra:
    st.balloons()
    st.markdown(
        f'<div class="boleta"><h3>🎟️ ¡Compra registrada!</h3>'
        f'<b>{compra["titulo"]}</b> · {compra["fecha"]} · {compra["sala"]}<br>'
        f'Asientos: <b>{", ".join(compra["asientos"])}</b> · Total: <b>{pesos(compra["total"])}</b><br>'
        f'<span class="subtitulo">Boletas n.º {", ".join(map(str, compra["boletas"]))} guardadas en la tabla boleta</span></div>',
        unsafe_allow_html=True)


# ---------- 1) Película y función ----------
# SQL: id y título de todas las películas
peliculas = lista_peliculas()
ids = [p["id_pelicula"] for p in peliculas]
titulos = {p["id_pelicula"]: p["titulo"] for p in peliculas}

c1, c2 = st.columns(2)
# Si no venimos de otra página, arrancamos con una película que sí tenga funciones
# SQL (db.cartelera): películas con su número de funciones próximas
con_funciones = [p["id_pelicula"] for p in cartelera() if p["funciones_proximas"] > 0]
actual = st.session_state.get("id_pelicula", con_funciones[0] if con_funciones else ids[0])
id_pelicula = c1.selectbox("Película", ids, index=ids.index(actual) if actual in ids else 0,
                           format_func=lambda i: titulos[i])
st.session_state["id_pelicula"] = id_pelicula

# Solo funciones futuras que todavía tienen asientos libres
# SQL: funciones futuras de la película (db.funciones_proximas)
funciones = [f for f in funciones_proximas(id_pelicula) if f["vendidas"] < f["capacidad"]]
if not funciones:
    st.warning("Esta película no tiene funciones con asientos disponibles.")
    st.stop()

# Texto de cada opción del selector: fecha, sala y puestos libres
ids_funciones = [f["id_funcion"] for f in funciones]
texto_funcion = {f["id_funcion"]: f"{formato_fecha_hora(f['fecha_hora'])} · {f['sala']} · "
                                  f"{f['capacidad'] - f['vendidas']} libres" for f in funciones}
actual = st.session_state.get("id_funcion")
id_funcion = c2.selectbox("Función", ids_funciones,
                          index=ids_funciones.index(actual) if actual in ids_funciones else 0,
                          format_func=lambda i: texto_funcion[i])
st.session_state["id_funcion"] = id_funcion
# SQL: datos de la función elegida (película, sala, hora, precio)
funcion = datos_funcion(id_funcion)

# Asientos elegidos para ESTA función (se guardan en session_state entre clics)
clave = f"elegidos_{id_funcion}"
if clave not in st.session_state:
    st.session_state[clave] = set()
elegidos = st.session_state[clave]

# ---------- 2) Mapa de asientos ----------
mapa, resumen = st.columns([3, 1], gap="large")
with mapa:
    # SQL: todos los asientos de la sala con ocupado = True/False (db.mapa_asientos)
    asientos = mapa_asientos(id_funcion)
    # Agrupamos por fila: {"A": [asiento1, asiento2, ...], "B": [...]}
    filas = {}
    for a in asientos:
        filas.setdefault(a["fila"], []).append(a)
    # Cuántos asientos tiene la fila más larga (para el número de columnas)
    por_fila = max(len(lista) for lista in filas.values())

    st.markdown('<div class="pantalla">PANTALLA</div>', unsafe_allow_html=True)
    for letra, lista in filas.items():
        # Una columna para la letra a cada lado y una por asiento
        columnas = st.columns([0.6] + [1] * por_fila + [0.6], gap="small")
        columnas[0].markdown(f'<div class="letra-fila">{letra}</div>', unsafe_allow_html=True)
        columnas[-1].markdown(f'<div class="letra-fila">{letra}</div>', unsafe_allow_html=True)
        for columna, a in zip(columnas[1:-1], lista):
            seleccionado = a["id_asiento"] in elegidos
            # Libre = gris, elegido = rojo (primary), ocupado = desactivado
            if columna.button(str(a["numero"]), key=f"asiento_{id_funcion}_{a['id_asiento']}",
                              disabled=a["ocupado"], type="primary" if seleccionado else "secondary",
                              width="stretch"):
                if seleccionado:
                    elegidos.discard(a["id_asiento"])
                else:
                    elegidos.add(a["id_asiento"])
                st.rerun()
    # Cuenta los asientos que no están ocupados
    libres = sum(not a["ocupado"] for a in asientos)
    st.caption(f"⬜ Libre   🟥 Elegido   ⬛ Ocupado · {libres} de {len(asientos)} puestos libres")

# ---------- 3) Resumen y pago ----------
with resumen:
    afiche(funcion["id_pelicula"])
    st.markdown(f"**{funcion['titulo']}**  \n{formato_fecha_hora(funcion['fecha_hora'])}  \n{funcion['sala']}")
    # Diccionario id_asiento -> nombre visible ("A5")
    nombres = {a["id_asiento"]: f"{a['fila']}{a['numero']}" for a in asientos}
    seleccion = sorted(nombres[i] for i in elegidos if i in nombres)
    # Total = cantidad de asientos × precio de la función
    total = len(seleccion) * float(funcion["precio"])
    st.metric("Total", pesos(total), f"{len(seleccion)} × {pesos(funcion['precio'])}", delta_color="off")
    st.markdown("**Asientos:** " + (", ".join(seleccion) if seleccion else "ninguno"))

    # SQL: listas de clientes, taquilleros y métodos de pago para los selectores
    clientes = usuarios("cliente")
    taquilla = usuarios("taquilla")
    metodos = metodos_pago()
    id_cliente = st.selectbox("Cliente", [u["id_usuario"] for u in clientes],
                              format_func=lambda i: next(u["nombre"] for u in clientes if u["id_usuario"] == i))
    id_taquilla = st.selectbox("Registra (taquilla)", [u["id_usuario"] for u in taquilla],
                               format_func=lambda i: next(u["nombre"] for u in taquilla if u["id_usuario"] == i))
    id_metodo = st.selectbox("Método de pago", [m["id_metodo_pago"] for m in metodos],
                             format_func=lambda i: next(m["nombre"] for m in metodos if m["id_metodo_pago"] == i))

    if st.button("Confirmar compra", type="primary", disabled=not seleccion, width="stretch"):
        try:
            # INSERT de una boleta por asiento, en una sola transacción (db.vender_boletas)
            boletas = vender_boletas(id_funcion, sorted(elegidos), id_cliente, id_taquilla, id_metodo)
        except psycopg2.errors.UniqueViolation:
            # UNIQUE (id_funcion, id_asiento): alguien compró ese puesto un momento antes
            st.error("Uno de esos asientos se acaba de vender. Elige otro.")
        else:
            # Venta correcta: se vacía la selección, se guarda el resumen y se recarga la página
            st.session_state[clave] = set()
            st.session_state["ultima_compra"] = {"boletas": boletas, "asientos": seleccion, "total": total,
                                                 "titulo": funcion["titulo"], "sala": funcion["sala"],
                                                 "fecha": formato_fecha_hora(funcion["fecha_hora"])}
            st.rerun()
