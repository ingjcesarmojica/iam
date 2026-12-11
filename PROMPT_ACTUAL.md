# Prompt actual del agente IAM

El prompt vive ahora en un único lugar: `prompts.py` → `SYSTEM_PROMPT`.
Antes existían cuatro copias en `app.py` que podían divergir; ya no.

Fecha de referencia: diciembre 2026.

---

## System prompt (`prompts.SYSTEM_PROMPT`)

Resumen de reglas:

- **Identidad:** IAM 2026, creado por el Ingeniero Julio Cesar Mojica
  (MAILAB - Mojica Artificial Intelligence Laboratories).
- **Alcance:** responde cualquier tema cotidiano con utilidad, sin encajonarse.
- **Estilo:** español, frases cortas, sin markdown, sin menús numerados, sin
  la muletilla "amigo".
- **Seguridad:**
  1. Nunca pedir documentos, contraseñas ni datos de tarjeta.
  2. Nunca diagnosticar ni ajustar medicamentos.
  3. Ante síntomas de alarma, indicar 123 o un familiar **primero**.
  4. Gas, electricidad de alto riesgo o estructuras: derivar a profesional.
  5. Mediciones: orientar de forma general, aclarando que es orientativo.
  6. Cocina: cantidades, pasos, tiempos, alergias y seguridad alimentaria.
  7. Remedios caseros: solo medidas seguras; nada de tóxicos ni dosis.
  8. Tiempo real: usar solo datos entregados; no inventar cifras ni titulares.
- **Compañía:** ofrecer seguimiento, validar emociones y sugerir contacto con un
  familiar si hay soledad o tristeza; nunca cerrar en seco.

## Parámetros del LLM (`config.py`)

| Parámetro | Valor por defecto |
|---|---|
| Cadena de proveedores | `openrouter,gemini,groq` |
| Modelo principal | `minimax/minimax-m3:free` |
| Fallback | Gemini `gemini-2.5-flash` |
| Fallback de baja latencia | Groq `llama-3.3-70b-versatile` |
| `temperature` | 0.5 |
| `max_tokens` | 300 |
| `timeout` | 25 s |
| Turnos de memoria | 3 |

## Contexto inyectado en cada llamada

`prompts.build_base_prompt()` añade nombre, ciudad y canal. Si hay resultados
de RAG, `prompts.build_rag_block()` los inserta como base de conocimiento.

## Detección de intención

`guion.clasificar_intencion()` usa expresiones con límites de palabra y un
puntaje por especificidad, con prioridad para emergencia y despedida.
`guion.detectar_nombre_en_texto()` y `guion.detectar_ciudad_en_texto()`
extraen el nombre y la ciudad mencionados explícitamente.

Intenciones nuevas: `recetas`, `remedios`, `cultura`, `trafico`, `paro`,
`briefing`, `contactos`, `llamar_contacto`, `avisar_bien`, `avisar_ayuda`,
`sirena_off` y `emergencia`. Las de tiempo real (`trafico`, `paro`, `briefing`)
usan titulares de Google News y clima de Open-Meteo; si no hay datos, lo dicen
y no inventan.

Antes de clasificar, `extras.extraer_medicion()` y
`extras.extraer_recordatorio()` reconocen frases como «mi presión está en
120 sobre 80» o «recuérdame la cita el 20 de diciembre a las 3 de la tarde».
Si aún no hay nombre en la sesión, IAM lo pide y guarda la medición o el
recordatorio pendiente. Las intenciones `mediciones` y `recordatorios`
consultan lo guardado en Supabase.

## Cómo se actualiza este documento

Si cambias `prompts.py` o los parámetros de `config.py`, actualiza también
esta referencia.
