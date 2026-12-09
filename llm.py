# =====================================================
# Cinepailas - llm.py
# Función para hablar con el modelo de lenguaje (LLM) por API.
# Usamos Groq, que es gratis y "compatible con OpenAI": se le manda
# una lista de mensajes y devuelve la respuesta en texto.
# =====================================================
# os: leer variables de entorno; time: esperar entre intentos
# requests: hacer peticiones HTTP a la API del LLM
import os
import time

import requests
from dotenv import load_dotenv

# Carga las variables del archivo .env (clave de la API, modelo...)
load_dotenv()

# Clave de Groq, dirección de la API y modelo principal (con valores por defecto)
LLM_API_KEY = os.getenv("LLM_API_KEY")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_MODEL = os.getenv("LLM_MODEL", "openai/gpt-oss-120b")
# Modelo de RESPALDO: Groq da un cupo diario por modelo. Si el del modelo principal se
# acaba (por ejemplo, porque el experimento de RAGAS lo usó como juez), la app sigue
# respondiendo con este otro modelo en vez de quedarse muda. "none" lo desactiva.
LLM_MODELO_RESPALDO = "openai/gpt-oss-20b"


def preguntar_llm(mensajes, temperatura=0.0, formato_json=False, intentos=8, esfuerzo="low"):
    """Pregunta al modelo principal y, si se le acabó el cupo diario, al de respaldo."""
    # Recibe: la lista de mensajes y opciones. Devuelve: el texto que respondió el LLM.
    try:
        return _preguntar_modelo(LLM_MODEL, mensajes, temperatura, formato_json, intentos, esfuerzo)
    except RuntimeError as error:
        # Se lee aquí (y no arriba) para que el experimento pueda desactivarlo
        respaldo = os.getenv("LLM_FALLBACK_MODEL", LLM_MODELO_RESPALDO)
        # Si el error no es de cupo diario, o no hay respaldo, se lanza el error tal cual
        if "CUPO DIARIO" not in str(error) or respaldo in ("", "none", LLM_MODEL):
            raise
        print(f"   (cupo diario de {LLM_MODEL} agotado; respondo con {respaldo})")
        return _preguntar_modelo(respaldo, mensajes, temperatura, formato_json, intentos, esfuerzo)


def _preguntar_modelo(modelo, mensajes, temperatura, formato_json, intentos, esfuerzo):
    """Envía los mensajes al LLM y devuelve el texto de la respuesta.

    mensajes: lista como [{"role": "system", "content": "..."}, {"role": "user", "content": "..."}]
    temperatura: 0 = respuestas iguales siempre; más alto = más creativo.
    formato_json: True obliga al modelo a responder un JSON válido.
    esfuerzo: cuánto "piensa" un modelo gpt-oss antes de responder ("low", "medium" o "high").
    """
    # Recibe: el modelo, los mensajes y opciones. Devuelve: el texto de la respuesta.
    # "datos" es el cuerpo (JSON) de la petición, en el formato estándar de OpenAI
    datos = {
        "model": modelo,
        "messages": mensajes,
        "temperature": temperatura,
    }
    if formato_json:
        datos["response_format"] = {"type": "json_object"}
    # Los modelos gpt-oss "piensan" antes de responder; con esfuerzo bajo responden más rápido
    if "gpt-oss" in modelo:
        datos["reasoning_effort"] = esfuerzo

    # Se intenta varias veces por si el servidor dice "espera un momento"
    for intento in range(1, intentos + 1):
        # POST a /chat/completions con la clave en el encabezado Authorization
        respuesta = requests.post(
            f"{LLM_BASE_URL}/chat/completions",
            headers={"Authorization": f"Bearer {LLM_API_KEY}"},
            json=datos,
            timeout=60,
        )
        # 429 = "demasiadas peticiones": el plan gratis tiene un límite por minuto.
        # Esperamos un rato y volvemos a intentar.
        if respuesta.status_code == 429:
            # Si lo que se acabó es el cupo DIARIO, no sirve esperar unos segundos
            if "per day" in respuesta.text:
                raise RuntimeError(f"CUPO DIARIO del LLM agotado: {respuesta.text[:300]}")
            espera = 10 * intento
            print(f"   (límite del LLM alcanzado, esperando {espera} s...)")
            time.sleep(espera)
            continue
        if respuesta.status_code != 200:
            # Mostramos el mensaje que manda el servidor (ej.: "el modelo no existe")
            raise RuntimeError(f"Error {respuesta.status_code} del LLM: {respuesta.text[:500]}")
        # Respuesta correcta: el texto está en choices[0].message.content
        return respuesta.json()["choices"][0]["message"]["content"]

    raise RuntimeError("El LLM no respondió después de varios intentos")
