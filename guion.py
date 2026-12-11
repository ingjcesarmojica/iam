"""
Guion conversacional y comprensión de intenciones de IAM.

El clasificador anterior hacía coincidencia por subcadena y dependía del orden
del diccionario (por ejemplo "temperatura" caía siempre en clima, y "qué es"
convertía casi cualquier pregunta en salud). Ahora se usan expresiones con
límites de palabra y un puntaje por especificidad: las frases más largas y
concretas pesan más. Además se detecta el nombre del usuario de forma directa.
"""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

TZ_COLOMBIA = ZoneInfo("America/Bogota")

# ── Intenciones ─────────────────────────────────────────────────────
# Cada lista contiene frases relativamente específicas. Evitamos palabras
# sueltas demasiado genéricas ("qué es", "todo", "me duele") que generaban
# falsos positivos.
INTENCIONES = {
    "emergencia": [
        "no puedo respirar", "no me da el aire", "no respiro", "me estoy ahogando",
        "me ahogo", "dolor en el pecho", "dolor de pecho", "me duele el pecho",
        "dolor fuerte en el pecho", "me desmayé", "me desmaye", "perdí el conocimiento",
        "perdi el conocimiento", "debilidad en un lado", "no puedo mover un lado",
        "se me torció la boca", "se me torcio la boca", "me sangra mucho",
        "me estoy desangrando", "sangrado abundante", "me caí y no puedo moverme",
        "me cai y no puedo moverme", "me caí fuerte", "me cai fuerte",
        "auxilio", "socorro", "emergencia", "emergencia médica", "emergencia medica",
        "necesito ayuda urgente", "ayuda urgente", "ayuda ya", "vengan rápido",
        "vengan rapido", "llama a una ambulancia", "llame a una ambulancia",
        "me siento muy mal",
        "avisa que estoy mal", "avisa que me siento mal", "avise que estoy mal",
        "avisa a alguien que estoy mal", "que alguien venga", "ven pronto",
        "me estoy sintiendo mal", "estoy mal", "me siento mal", "necesito ayuda",
        "activa la sirena", "prende la sirena", "enciende la sirena", "sirena",
        "necesito que alguien me ayude", "no me siento bien",
    ],
    "sirena_off": [
        "apaga la sirena", "apague la sirena", "detén la sirena", "deten la sirena",
        "pare la sirena", "para la sirena", "silencio", "calla la sirena",
        "quita la sirena", "desactiva la sirena",
    ],
    "despedida": [
        "adiós", "adios", "chao", "hasta luego", "nos vemos",
        "eso es todo", "ya no necesito nada", "ya está", "ya esta",
        "muchas gracias eso es todo", "gracias eso es todo", "bye",
    ],
    "fecha_hora": [
        "qué día es", "que dia es", "qué fecha es", "que fecha es",
        "en qué día estamos", "en que dia estamos", "qué hora es", "que hora es",
        "dime la fecha", "dime la hora", "qué día de la semana",
        "que dia de la semana", "en qué fecha estamos", "en que fecha estamos",
        "qué día es hoy", "que dia es hoy", "a qué hora", "a que hora",
        "qué horas son", "que horas son", "la hora actual", "la fecha de hoy",
    ],
    "mediciones": [
        "mis mediciones", "mis últimas mediciones", "mis ultimas mediciones",
        "mi última medición", "mi ultima medicion", "cómo está mi presión",
        "como esta mi presion", "cómo va mi presión", "como va mi presion",
        "cómo está mi glucosa", "como esta mi glucosa", "mi saturación",
        "mi saturacion", "mi oxígeno", "mi oxigeno",
    ],
    "recordatorios": [
        "mis recordatorios", "qué recordatorios tengo", "que recordatorios tengo",
        "qué tengo pendiente", "que tengo pendiente", "qué me toca hoy",
        "que me toca hoy", "mis citas", "mis compromisos",
        "qué citas tengo", "que citas tengo",
    ],
    "saludo": [
        "hola", "buenos días", "buenos dias", "buen día", "buen dia",
        "buenas tardes", "buenas noches", "buenas", "qué tal", "que tal",
        "cómo está", "como esta", "cómo estás", "como estas", "saludos",
    ],
    "llamar_contacto": [
        "llama a", "llamar a", "llámale a", "llamale a", "comunícame con",
        "comunicame con", "marca el número de", "marca el numero de",
        "quiero hablar con", "hazme una llamada a", "hazme una llamada con",
    ],
    "avisar_bien": [
        "avísale que estoy bien", "avisale que estoy bien",
        "avísales que estoy bien", "avisales que estoy bien",
        "dile que estoy bien", "diles que estoy bien",
        "avisa que estoy bien", "que sepa que estoy bien",
        "que sepan que estoy bien",
    ],
    "avisar_ayuda": [
        "avísale que necesito ayuda", "avisale que necesito ayuda",
        "avísales que necesito ayuda", "avisales que necesito ayuda",
        "dile que necesito ayuda", "diles que necesito ayuda",
        "avisa que necesito ayuda", "pídele ayuda a", "pidale ayuda a",
        "pide ayuda a",
    ],
    "contactos": [
        "mis contactos", "lista de contactos", "a quién puedo llamar",
        "a quien puedo llamar", "muéstrame mis contactos",
        "muestrame mis contactos", "qué contactos tengo", "que contactos tengo",
    ],
    "recetas": [
        "receta", "recetas", "cocinar", "cómo cocino", "como cocino",
        "qué puedo cocinar", "que puedo cocinar", "preparar de comer",
        "qué hago de comer", "que hago de comer", "ingredientes para",
        "sopa", "guiso", "postre", "almuerzo", "desayuno",
    ],
    "recetas_tradicionales": [
        "receta de la abuela", "recetas de la abuela", "receta tradicional",
        "recetas tradicionales", "receta colombiana", "recetas colombianas",
        "sancocho", "ajiaco", "bandeja paisa", "lechona", "tamales", "tamal",
        "empanadas", "empanada", "arepas", "arepa", "mazamorra", "natilla",
        "buñuelos", "buñuelo", "arroz con leche", "chocolate santafereño",
        "caldo de costilla", "mute santandereano", "cuchuco", "envueltos",
        "envuelto", "cómo hacer sancocho", "como hacer sancocho",
        "cómo hacer ajiaco", "como hacer ajiaco", "cómo hacer arepas",
        "como hacer arepas", "cómo hacer empanadas", "como hacer empanadas",
        "cómo hacer tamales", "como hacer tamales", "cómo hacer buñuelos",
        "como hacer buñuelos", "cómo hacer natilla", "como hacer natilla",
        "cómo hacer arroz con leche", "como hacer arroz con leche",
        "cómo hacer bandeja paisa", "como hacer bandeja paisa",
    ],
    "cortes_servicios": [
        "corte de energía", "cortes de energía", "corte de luz", "cortes de luz",
        "corte de agua", "cortes de agua", "corte de gas", "cortes de gas",
        "racionamiento", "se va la luz", "se va el agua", "se va la energía",
        "se va la energia", "cuándo cortan la luz", "cuando cortan la luz",
        "cuándo cortan el agua", "cuando cortan el agua", "mantenimiento de luz",
        "mantenimiento de energía", "mantenimiento de energia", "suspensión del servicio",
        "suspension del servicio", "cortes programados", "corte programado",
        "apagón", "apagon", "sin energía", "sin energia", "sin agua", "sin luz",
    ],
    "precios_alimentos": [
        "precio de la gasolina", "precios de la gasolina", "cuánto está la gasolina",
        "cuanto esta la gasolina", "precio del combustible", "precio de la canasta",
        "precios de alimentos", "precio de los alimentos", "alza de precios",
        "alzas de precios", "subió la gasolina", "subio la gasolina",
        "subió el arroz", "subio el arroz", "subió la leche", "subio la leche",
        "subió el huevo", "subio el huevo", "subió la carne", "subio la carne",
        "precio del arroz", "precio de la leche", "precio del huevo",
        "precio de la carne", "precio del pan", "precio de la papa",
        "precio del tomate", "precio de la cebolla", "precio del aceite",
        "precio del azúcar", "precio del azucar", "precio del café",
        "precio de la arepa", "precio del plátano", "precio del platano",
        "precio del pollo", "precio de la yuca", "precio del frijol",
        "precio de la lenteja", "precio del mercado", "cuánto cuesta el mercado",
        "cuanto cuesta el mercado", "canasta familiar", "canasta básica",
        "cuánto está el arroz", "cuanto esta el arroz", "cuánto está la leche",
        "cuanto esta la leche", "cuánto está el huevo", "cuanto esta el huevo",
        "cuánto está la carne", "cuanto esta la carne", "cuánto está la gasolina",
        "cuanto esta la gasolina",
    ],
    "alertas_tempranas": [
        "va a llover", "va a llover hoy", "lloverá", "llovera", "va a hacer frío",
        "va a hacer frio", "va a hacer calor", "tormenta", "granizo", "vendaval",
        "vientos fuertes", "ola de calor", "ola de frío", "ola de frio",
        "alerta climática", "alerta climatica", "alerta de lluvias",
        "alerta de lluvia", "inundación", "inundacion", "deslizamiento",
        "creciente", "avenida", "qué me espera hoy", "que me espera hoy",
        "cómo estará el clima", "como estara el clima", "pronóstico del clima",
        "pronostico del clima", "pronóstico de lluvia", "pronostico de lluvia",
        "me avisas si va a llover", "avísame si va a llover", "avisame si va a llover",
        "me avisas si hay paro", "avísame si hay paro", "avisame si hay paro",
        "me avisas si hay corte", "avísame si hay corte", "avisame si hay corte",
        "me avisas si sube la gasolina", "avísame si sube la gasolina",
        "avisame si sube la gasolina", "me avisas si suben los precios",
        "avísame si suben los precios", "avisame si suben los precios",
        "prepárame para el clima", "preparame para el clima",
        "qué debo tener en casa", "que debo tener en casa", "kit de lluvia",
        "kit de emergencia por lluvia", "qué hago si se inunda", "que hago si se inunda",
        "qué hago si hay tormenta", "que hago si hay tormenta",
    ],
    "tomar_foto": [
        "toma una foto", "tome una foto", "tomar una foto", "toma foto",
        "tome foto", "saca una foto", "saque una foto", "sacar una foto",
        "toma una fotografía", "tome una fotografía", "tomar una fotografía",
        "foto grupal", "foto de familia", "foto familiar", "toma una foto grupal",
        "tome una foto grupal", "tomar una foto grupal", "foto con temporizador",
        "toma una foto en 5 segundos", "toma una foto en 10 segundos",
        "tome una foto en 5 segundos", "tome una foto en 10 segundos",
        "foto en 5 segundos", "foto en 10 segundos", "foto en cinco segundos",
        "foto en diez segundos", "toma una foto en cinco segundos",
        "toma una foto en diez segundos", "tome una foto en cinco segundos",
        "tome una foto en diez segundos", "cámbiame una foto", "cambieme una foto",
        "retrato", "toma un retrato", "tome un retrato",
    ],
    "grabar_video": [
        "graba un video", "grabe un video", "grabar un video", "graba video",
        "grabe video", "grabar video", "graba un vídeo", "grabe un vídeo",
        "grabar un vídeo", "graba un video de 5 segundos", "graba un video de 10 segundos",
        "grabe un video de 5 segundos", "grabe un video de 10 segundos",
        "video en 5 segundos", "video en 10 segundos", "vídeo en 5 segundos",
        "vídeo en 10 segundos", "graba un video en 5 segundos",
        "graba un video en 10 segundos", "grabe un video en 5 segundos",
        "grabe un video en 10 segundos", "graba un vídeo en 5 segundos",
        "graba un vídeo en 10 segundos", "grabe un vídeo en 5 segundos",
        "grabe un vídeo en 10 segundos", "grabar un video en 5 segundos",
        "grabar un video en 10 segundos", "grabar un vídeo en 5 segundos",
        "grabar un vídeo en 10 segundos", "grabar un video de 5 segundos",
        "grabar un video de 10 segundos", "grabar un vídeo de 5 segundos",
        "grabar un vídeo de 10 segundos",
    ],
    "reconocer_persona": [
        "quién soy", "quien soy", "reconóceme", "reconceme", "reconocimiento facial",
        "reconoce mi cara", "reconozca mi cara", "reconocer mi cara",
        "quién está conmigo", "quien esta conmigo", "quién está aquí",
        "quien esta aqui", "reconoce a esta persona", "reconozca a esta persona",
        "reconocer a esta persona", "quién es esta persona", "quien es esta persona",
        "quién es", "quien es", "reconoce quién soy", "reconozca quién soy",
        "reconocer quién soy", "reconoce mi rostro", "reconozca mi rostro",
        "reconocer mi rostro", "reconoce a mi familia", "reconozca a mi familia",
        "reconocer a mi familia", "reconoce a las personas", "reconozca a las personas",
        "reconocer a las personas", "reconocimiento de personas",
        "reconocimiento de rostros", "reconocimiento facial de personas",
        "sabes quién soy", "sabes quien soy", "me reconoces", "me reconoce",
        "reconoce a mi esposa", "reconoce a mi esposo", "reconoce a mi hijo",
        "reconoce a mi hija", "reconoce a mi mamá", "reconoce a mi mama",
        "reconoce a mi papá", "reconoce a mi papa", "reconoce a mi hermana",
        "reconoce a mi hermano", "reconoce a mi nieto", "reconoce a mi nieta",
        "reconoce a mi cuidador", "reconoce a mi cuidadora",
    ],
    "remedios": [
        "remedio casero", "remedios caseros", "truco casero", "trucos caseros",
        "remedio para", "remedios para", "cómo quito", "como quito",
        "quitar una mancha", "limpiar con", "infusión", "infusion",
        "té de", "te de", "agua de", "para la tos", "para el dolor de garganta",
        "para la gripe", "para el resfriado",
    ],
    "cultura": [
        "cultura general", "dato curioso", "datos curiosos", "quién fue",
        "quien fue", "qué significa", "que significa", "historia de",
        "capital de", "sabías que", "sabias que", "trivia",
        "cuéntame algo interesante", "cuentame algo interesante",
    ],
    "trafico": [
        "tráfico", "trafico", "trancón", "trancon", "trancones",
        "vías", "vias", "vía cerrada", "via cerrada", "movilidad",
        "pico y placa", "accidente de tránsito", "accidente de transito",
        "cómo está el tráfico", "como esta el trafico",
        "cómo están las vías", "como estan las vias",
        "hay trancón", "hay trancon", "hay trancones", "hay accidentes",
    ],
    "paro": [
        "paro", "paros", "huelga", "huelgas", "manifestación", "manifestacion",
        "manifestaciones", "protesta", "protestas", "bloqueo", "bloqueos",
        "marcha", "marchas", "cómo está el paro", "como esta el paro",
        "hay un paro", "hay paro", "hay una marcha", "hay protestas",
        "qué se sabe del paro", "que se sabe del paro",
        "qué pasa con el paro", "que pasa con el paro",
    ],
    "briefing": [
        "resumen del día", "resumen del dia", "cómo está todo", "como esta todo",
        "qué debo saber hoy", "que debo saber hoy", "novedades de hoy",
        "informe del día", "informe del dia", "cómo va el día", "como va el dia",
    ],

    "salud": [
        "presión arterial", "presion arterial", "la presión", "la presion",
        "tensiómetro", "tensiometro", "me tomé la presión", "me tome la presion",
        "tengo la presión alta", "tengo la presion alta",
        "tengo la presión baja", "tengo la presion baja",
        "frecuencia cardíaca", "frecuencia cardiaca", "los latidos",
        "corazón rápido", "corazon rapido", "corazón lento", "corazon lento",
        "el pulso", "oxímetro", "oximetro", "saturación de oxígeno",
        "saturacion de oxigeno", "nivel de oxígeno", "nivel de oxigeno",
        "glucosa", "azúcar en la sangre", "azucar en la sangre", "glicemia",
        "hemoglobina", "temperatura corporal", "tengo fiebre", "tengo temperatura",
        "me siento afiebrado", "termómetro", "termometro",
        "medicamento", "medicamentos", "pastilla", "pastillas", "remedio",
        "remedios", "la dosis", "recordar medicamento", "recordatorio de pastilla",
        "diabetes", "hipertensión", "hipertension", "colesterol", "tiroides",
        "me duele la cabeza", "me duele la espalda", "me duele la rodilla",
        "me duele el estómago", "me duele el estomago", "tengo dolor",
    ],
    "brigadista": [
        "terremoto", "temblor", "sismo", "sacudida", "tembló", "temblo",
        "se mueve todo", "se está moviendo", "se esta moviendo",
        "incendio", "se quemó", "se quemo", "hay humo", "inundación", "inundacion",
        "se inundó", "se inundo", "desbordamiento", "deslave", "deslizamiento",
        "kit de emergencia", "mochila de emergencia", "maletín de emergencia",
        "maletin de emergencia", "número de emergencia", "numero de emergencia",
        "línea 123", "linea 123", "a quién llamo", "a quien llamo",
        "bomberos", "policía", "policia", "ambulancia", "cruz roja",
        "defensa civil", "qué hago si tiembla", "que hago si tiembla",
        "qué hago si hay un temblor", "que hago si hay un temblor",
        "cómo me preparo", "como me preparo", "evacuar", "evacuación", "evacuacion",
        "salida de emergencia", "ruta de escape", "rcp", "reanimación",
        "reanimacion", "masaje cardíaco", "masaje cardiaco", "paro cardíaco",
        "paro cardiaco", "ahogamiento", "se ahogó", "se ahogo", "mordedura",
        "me mordió un perro", "me mordio un perro",
    ],
    "hogar": [
        "se fundió el foco", "se fundio el foco", "cambiar foco", "cambiar bombilla",
        "cambiar bombillo", "no enciende la luz", "no hay luz", "se fue la luz",
        "se fue la energía", "se fue la energia", "el breaker", "el interruptor",
        "el flipón", "el flipon", "caja de breakers", "resetear breaker",
        "se rompió una tubería", "se rompio una tuberia", "tubería rota",
        "tuberia rota", "fuga de agua", "fuga en el baño", "gotea", "goteo",
        "agua en el piso", "se está inundando la casa", "se esta inundando la casa",
        "destapador", "el sifón", "el sifon", "problema con el wifi",
        "no me conecta el wifi", "no me conecta el internet", "se cayó el internet",
        "se cayo el internet", "no funciona el control", "el control remoto",
        "no enciende la tele", "no enciende el tv", "no suena el timbre",
        "la puerta está atascada", "la puerta esta atascada", "la cerradura",
        "cómo me conecto al wifi", "como me conecto al wifi", "contraseña del wifi",
        "contraseña wifi", "olvidé la clave", "olvide la clave",
        "olvidé la contraseña", "olvide la contrasena", "me caí", "me cai",
        "prevenir caídas", "prevenir caidas", "el tapete", "el pasamanos",
        "el barandal", "la escalera", "enchufe", "toma corriente",
        "toma de corriente", "no sirve la estufa", "la estufa", "el refrigerador",
        "la nevera", "la lavadora",
    ],
    "clima": [
        "el clima", "el tiempo", "la temperatura", "va a llover", "hace frío",
        "hace frio", "hace calor", "la lluvia", "el paraguas", "el abrigo",
        "el saquito", "hace sol", "está nublado", "esta nublado",
        "el pronóstico", "el pronostico", "cómo está el clima",
        "como esta el clima", "qué temperatura hace", "que temperatura hace",
    ],
    "dolar": [
        "dólar", "dolar", "el precio del dólar", "el precio del dolar",
        "cuánto está el dólar", "cuanto esta el dolar", "valor del dólar",
        "valor del dolar", "tasa de cambio", "las divisas", "la divisa",
    ],
    "euro": ["el euro", "los euros", "precio del euro", "cuánto está el euro", "cuanto esta el euro"],
    "cafe": [
        "el café", "el cafe", "precio del café", "precio del cafe",
        "precio interno del café", "precio interno del cafe",
        "federación de cafeteros", "federacion de cafeteros",
    ],
    "noticias": [
        "noticias", "noticia", "qué pasó", "que paso", "qué sucede", "que sucede",
        "información de hoy", "informacion de hoy", "el noticiero", "última hora",
        "ultima hora", "últimas noticias", "ultimas noticias", "novedades",
        "qué hay de nuevo", "que hay de nuevo", "cuéntame las noticias",
        "cuentame las noticias", "dame las noticias", "dime las noticias",
        "qué se sabe", "que se sabe", "qué hay en colombia", "que hay en colombia",
        "la actualidad", "resumen del día", "resumen del dia", "resumen de hoy",
        "qué ocurre", "que ocurre", "hoy en las noticias",
    ],
    "musica": [
        "música", "musica", "una canción", "una cancion", "un cantante",
        "ponme una canción", "ponme una cancion", "quiero escuchar música",
        "quiero escuchar musica", "pon música", "pon musica", "algo de música",
        "algo de musica",
    ],
    "radio": [
        "la radio", "una emisora", "sintonizar", "una frecuencia", "pon la radio",
        "pon la emisora", "escuchar radio",
    ],
    "tv": [
        "televisión", "television", "la tele", "un canal", "la programación",
        "la programacion", "ver televisión", "ver television", "cambiar el canal",
        "el canal de noticias", "caracol", "rcn",
    ],
    "conversacion": [
        "estoy solo", "estoy sola", "me siento solo", "me siento sola",
        "me siento muy solo", "me siento muy sola", "la soledad", "me siento triste",
        "estoy triste", "solo quiero hablar", "solo quiero conversar",
        "quiero conversar", "me aburro", "hablemos", "conversemos",
    ],
}

_PRIORIDAD = {
    "emergencia": 100,
    "sirena_off": 95,
    "despedida": 90,
    "fecha_hora": 80,
    "salud": 70,
    "mediciones": 68,
    "recordatorios": 68,
    "saludo": 30,
    "avisar_ayuda": 85,
    "briefing": 82,
    "llamar_contacto": 75,
    "avisar_bien": 75,
    "contactos": 60,
    "recetas": 66,
    "recetas_tradicionales": 67,
    "cortes_servicios": 64,
    "precios_alimentos": 63,
    "alertas_tempranas": 72,
    "remedios": 66,
    "cultura": 55,
    "trafico": 65,
    "paro": 65,
    "brigadista": 70,
    "hogar": 60,
    "clima": 60,
    "dolar": 55,
    "euro": 55,
    "cafe": 55,
    "noticias": 50,
    "musica": 40,
    "radio": 40,
    "tv": 40,
    "conversacion": 30,
}


def _compilar_patrones():
    compiladas = {}
    for intencion, frases in INTENCIONES.items():
        patrones = []
        for frase in frases:
            patron = re.compile(r"(?<!\w)" + re.escape(frase) + r"(?!\w)", re.IGNORECASE)
            patrones.append((frase, patron))
        compiladas[intencion] = patrones
    return compiladas


_PATRONES = _compilar_patrones()


def clasificar_intencion(texto: str):
    """Clasifica la intención del usuario y devuelve la más específica.

    Puntúa cada intención sumando la longitud de las frases encontradas; ante
    empate, gana la de mayor prioridad (emergencia > despedida > ...).
    """
    if not texto:
        return None
    texto_norm = texto.lower().strip()
    mejor = None
    mejor_puntaje = 0
    for intencion, patrones in _PATRONES.items():
        puntaje = 0
        for frase, patron in patrones:
            if patron.search(texto_norm):
                puntaje += len(frase)
        if puntaje > mejor_puntaje or (
            puntaje == mejor_puntaje
            and puntaje > 0
            and _PRIORIDAD[intencion] > _PRIORIDAD.get(mejor, -1)
        ):
            mejor = intencion
            mejor_puntaje = puntaje
    return mejor


# ── Detección del nombre del usuario ────────────────────────────────
_NOMBRE_STOPWORDS = {
    "de", "del", "la", "el", "los", "las", "un", "una", "unos", "unas",
    "muy", "bien", "mal", "adulto", "adulta", "mayor", "colombiano",
    "colombiana", "contento", "contenta", "triste", "solo", "sola", "aquí",
    "aqui", "listo", "listo", "gracias", "señor", "senor", "señora", "senora",
}

_PATRONES_NOMBRE = [
    re.compile(
        r"(?:me llamo|mi nombre es|puedes llamarme|puede llamarme|llámame|llamame)\s+"
        r"([a-záéíóúñü]{2,}(?:\s+[a-záéíóúñü]{2,})?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bsoy\s+([A-ZÁÉÍÓÚÑÜ][a-záéíóúñü]{1,}(?:\s+[A-ZÁÉÍÓÚÑÜ][a-záéíóúñü]{1,})?)\b"
    ),
]


def detectar_nombre_en_texto(texto: str):
    """Extrae un nombre propio mencionado de forma explícita, o None."""
    if not texto:
        return None
    for patron in _PATRONES_NOMBRE:
        match = patron.search(texto)
        if not match:
            continue
        candidatos = []
        for token in re.split(r"\s+", match.group(1).strip()):
            if token.lower() in _NOMBRE_STOPWORDS:
                break
            candidatos.append(token)
        if not candidatos:
            continue
        nombre = " ".join(candidatos[:2])
        if len(nombre) < 2:
            continue
        return " ".join(p.capitalize() for p in nombre.split())
    return None


# ── Ciudades conocidas ──────────────────────────────────────────────
_CIUDADES_VARIANTES = [
    ("bogotá", "Bogotá"), ("bogota", "Bogotá"),
    ("medellín", "Medellín"), ("medellin", "Medellín"),
    ("cali", "Cali"), ("barranquilla", "Barranquilla"), ("cartagena", "Cartagena"),
    ("cúcuta", "Cúcuta"), ("cucuta", "Cúcuta"), ("bucaramanga", "Bucaramanga"),
    ("pereira", "Pereira"), ("manizales", "Manizales"), ("ibagué", "Ibagué"),
    ("ibague", "Ibagué"), ("neiva", "Neiva"), ("villavicencio", "Villavicencio"),
    ("pasto", "Pasto"), ("montería", "Montería"), ("monteria", "Montería"),
    ("sincelejo", "Sincelejo"), ("popayán", "Popayán"), ("popayan", "Popayán"),
    ("valledupar", "Valledupar"), ("tunja", "Tunja"), ("riohacha", "Riohacha"),
    ("quibdó", "Quibdó"), ("quibdo", "Quibdó"), ("armenia", "Armenia"),
    ("palmira", "Palmira"), ("buenaventura", "Buenaventura"), ("tuluá", "Tuluá"),
    ("tulua", "Tuluá"), ("duitama", "Duitama"), ("sogamoso", "Sogamoso"),
    ("yopal", "Yopal"), ("florencia", "Florencia"), ("mocoa", "Mocoa"),
    ("arauca", "Arauca"), ("leticia", "Leticia"), ("mitú", "Mitú"), ("mitu", "Mitú"),
    ("san andrés", "San Andrés"), ("san andres", "San Andrés"),
    ("providencia", "Providencia"), ("santa marta", "Santa Marta"),
    ("santamarta", "Santa Marta"), ("tumaco", "Tumaco"), ("ipiales", "Ipiales"),
    ("soacha", "Soacha"), ("zipaquirá", "Zipaquirá"), ("zipaquira", "Zipaquirá"),
    ("girón", "Girón"), ("giron", "Girón"), ("barrancabermeja", "Barrancabermeja"),
    ("chía", "Chía"), ("chia", "Chía"), ("mosquera", "Mosquera"),
    ("facatativá", "Facatativá"), ("facatativa", "Facatativá"), ("funza", "Funza"),
    ("cajicá", "Cajicá"), ("cajica", "Cajicá"), ("melgar", "Melgar"),
    ("girardot", "Girardot"), ("fusagasugá", "Fusagasugá"),
    ("fusagasuga", "Fusagasugá"),
    ("lima", "Lima"), ("quito", "Quito"), ("santiago", "Santiago"),
    ("buenos aires", "Buenos Aires"), ("ciudad de méxico", "Ciudad de México"),
    ("caracas", "Caracas"), ("la paz", "La Paz"), ("montevideo", "Montevideo"),
    ("asunción", "Asunción"), ("asuncion", "Asunción"), ("guayaquil", "Guayaquil"),
    ("san josé", "San José"), ("san jose", "San José"), ("panamá", "Panamá"),
    ("panama", "Panamá"), ("barcelona", "Barcelona"), ("miami", "Miami"),
    ("orlando", "Orlando"), ("nueva york", "Nueva York"), ("new york", "Nueva York"),
]
_CIUDADES_NORM = sorted([v[0] for v in _CIUDADES_VARIANTES], key=len, reverse=True)
_CIUDADES_NORM_TO_BONITO = {v[0]: v[1] for v in _CIUDADES_VARIANTES}
_PATRONES_CIUDAD = {
    ciudad: re.compile(r"(?<!\w)" + re.escape(ciudad) + r"(?!\w)")
    for ciudad in _CIUDADES_NORM
}


def detectar_ciudad_en_texto(texto: str):
    """Devuelve el nombre bonito de una ciudad mencionada, o None."""
    if not texto:
        return None
    texto_norm = texto.lower().strip()
    for ciudad in _CIUDADES_NORM:
        if _PATRONES_CIUDAD[ciudad].search(texto_norm):
            return _CIUDADES_NORM_TO_BONITO[ciudad]
    return None


# ── Pasos del guion ─────────────────────────────────────────────────
PASOS = {
    "saludo_inicial": {
        "id": "saludo_inicial",
        "siguiente": "conversacion_libre",
        "mensaje": "Hola. ¿En qué le puedo ayudar hoy?",
        "validar": None,
        "botones": None,
    },
    "ofrecer_ayuda": {
        "id": "ofrecer_ayuda",
        "siguiente": "conversacion_libre",
        "mensaje": None,
        "validar": None,
        "botones": None,
    },
    "conversacion_libre": {
        "id": "conversacion_libre",
        "siguiente": "conversacion_libre",
        "mensaje": None,
        "validar": None,
        "botones": None,
    },
    "despedida": {
        "id": "despedida",
        "siguiente": None,
        "mensaje": (
            "Ha sido un gusto acompañarle. Aquí estaré siempre que me necesite. "
            "Que le vaya bien."
        ),
        "validar": None,
        "botones": None,
    },
}


def obtener_paso(paso_id):
    return PASOS.get(paso_id)


def formatear_mensaje(paso, datos):
    mensaje = paso.get("mensaje", "")
    if mensaje is None:
        return ""
    try:
        return mensaje.format(**datos)
    except KeyError:
        return mensaje


def obtener_momento_del_dia():
    hora = datetime.now(TZ_COLOMBIA).hour
    if 6 <= hora < 12:
        return "días"
    if 12 <= hora < 18:
        return "tardes"
    return "noches"


def obtener_dia_semana():
    dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    return dias[datetime.now(TZ_COLOMBIA).weekday()]


def obtener_mes():
    meses = [
        "", "enero", "febrero", "marzo", "abril", "mayo", "junio",
        "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
    ]
    return meses[datetime.now(TZ_COLOMBIA).month]


def obtener_fecha_completa():
    ahora = datetime.now(TZ_COLOMBIA)
    return f"{obtener_dia_semana()} {ahora.day} de {obtener_mes()} de {ahora.year}"


def obtener_hora_actual():
    ahora = datetime.now(TZ_COLOMBIA)
    hora = ahora.hour
    minutos = ahora.minute
    if hora == 1:
        hora_str = "la una"
    elif hora == 0:
        hora_str = "las doce de la noche"
    elif hora < 12:
        hora_str = f"las {hora} de la mañana"
    elif hora == 12:
        hora_str = "las doce del mediodía"
    elif hora < 19:
        hora_str = f"las {hora - 12} de la tarde"
    else:
        hora_str = f"las {hora - 12} de la noche"
    if minutos == 0:
        return f"Son {hora_str} en punto."
    if minutos == 1:
        return f"Es {hora_str} y un minuto."
    return f"Son {hora_str} y {minutos} minutos."


def validar_nombre(respuesta):
    MENSAJE = (
        "No alcancé a escuchar bien su nombre. "
        "¿Podría repetirlo con calma, por favor?"
    )
    if not respuesta:
        return False, MENSAJE
    respuesta = re.sub(r"[^\wáéíóúñüÁÉÍÓÚÑÜ\s]", "", respuesta.strip()).strip()
    if len(respuesta) < 2 or not re.search(r"[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", respuesta):
        return False, MENSAJE
    if respuesta.replace(" ", "").isdigit():
        return False, MENSAJE
    return True, " ".join(p.capitalize() for p in respuesta.split())


def validar_ciudad(respuesta):
    MENSAJE = (
        "No escuché bien la ciudad. ¿Me la repite con calma, por favor? "
        "Solo dígame el nombre de la ciudad donde vive."
    )
    if not respuesta:
        return False, MENSAJE
    respuesta = re.sub(r"[^\wáéíóúñüÁÉÍÓÚÑÜ\s]", "", respuesta.strip()).strip()
    if len(respuesta) < 2 or not re.search(r"[a-zA-ZáéíóúñüÁÉÍÓÚÑÜ]", respuesta):
        return False, MENSAJE
    return True, " ".join(p.capitalize() for p in respuesta.split())


def validar_respuesta(paso, respuesta):
    tipo = paso.get("validar")
    if tipo is None:
        return True, respuesta
    if tipo == "nombre":
        return validar_nombre(respuesta)
    if tipo == "ciudad":
        return validar_ciudad(respuesta)
    return True, respuesta
