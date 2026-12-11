# IAM — Asistente Integral para el Adulto Mayor

IAM es un asistente de voz para acompañar y orientar a personas adultas
mayores en Colombia y América Latina. Prioriza la seguridad, el lenguaje
sencillo y una experiencia de llamada telefónica.

## Áreas de ayuda

- **Salud (enfermería básica):** orientación sobre presión arterial,
  frecuencia cardíaca, glucosa, temperatura y saturación; recordatorios y
  educación general. **Nunca diagnostica ni ajusta medicamentos.**
- **Brigadista (emergencias):** terremoto, incendio, inundación, kit de
  emergencia y números locales (123 en Colombia).
- **Hogar:** guías simples de mantenimiento y prevención de caídas, con
  derivación a profesional ante gas, electricidad de alto riesgo o estructuras.
- **Apoyo cotidiano:** fecha y hora, clima, indicadores (dólar, euro, café),
  recetas sencillas, cultura general, música, radio, televisión y noticias.
- **Movilidad:** titulares recientes de tráfico, vías cerradas, paros y
  manifestaciones, aclarando que no son un reporte oficial en vivo.
- **Compañía:** conversación amable, escucha y seguimiento de rutinas.
- **Emergencias:** sirena, aviso a un contacto de confianza por SMS/WhatsApp,
  ubicación y foto/video opcionales, y respaldo con enlaces manuales si no hay
  Twilio.
- **Contactos y fotos:** hasta 8 contactos de confianza, llamada directa,
  avisos «estoy bien»/«necesito ayuda» y foto grupal con cuenta atrás.
- **Visión:** leer etiquetas, documentos o describir una escena con la cámara
  (requiere `GEMINI_API_KEY`); no diagnostica.

## Qué puedes decirle

- «Me llamo Ana y vivo en Cali».
- «Mi presión está en 120 sobre 80».
- «Mi glucosa es 110».
- «Recuérdame la cita del médico el 20 de diciembre a las 3 de la tarde».
- «¿Qué recordatorios tengo?» / «¿Cuáles son mis últimas mediciones?».
- «¿Cómo está el clima?» / «¿A cómo está el dólar?» / «¿Qué noticias hay?».
- «Dame el resumen del día» / «¿Cómo está el tráfico?» / «¿Hay paro?».
- «Dame una receta de sopa» / «Un remedio casero para la tos».
- «Llama a mi hermana» / «Avisa a mi hija que estoy bien».
- «Me siento mal» o «avisa que estoy mal» (IAM activa la sirena, prioriza el
  123 y prepara el aviso a un familiar).

Las mediciones y recordatorios se guardan con el nombre de la sesión; sin
`SUPABASE_URL` y `SUPABASE_KEY` la conversación funciona, pero el guardado
permanente no.

## Arquitectura

```
app.py          Orquestador Flask y rutas HTTP
config.py       Variables de entorno y valores seguros por defecto
prompts.py      System prompt único de IAM
llm.py          Cadena de proveedores LLM (OpenRouter → Gemini → Groq)
guion.py        Comprensión de intenciones, nombre/ciudad y fecha/hora
services.py     Voz (edge-tts) y datos gratuitos con caché TTL
emergency.py    Twilio SMS/WhatsApp, medios y enlaces manuales
contacts.py     Resolución de contactos por nombre o parentesco
vision.py       Lectura de etiquetas/documentos y descripción de imágenes
security.py     Autenticación de administración y rate limiting
database.py     Supabase (usuarios, conversaciones, recordatorios, mediciones,
                contactos y alertas)
rag.py          Base de conocimiento (Pinecone + embeddings)
templates/      Interfaz web (PWA, accesible)
static/         Avatar, manifest y service worker
migrations/     Cambios de esquema para Supabase
tests/          Pruebas con pytest
```

## Instalación

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # completar claves y secretos
python app.py
```

Abre `http://localhost:5000`. Para desarrollo con `http`, define
`SESSION_COOKIE_SECURE=0` en `.env`.

### Variables importantes

| Variable | Uso |
|---|---|
| `SECRET_KEY` | Firma de sesiones. **Obligatoria en producción.** |
| `ADMIN_TOKEN` | Protege `/api/knowledge/*` (cabecera `X-Admin-Token`). |
| `ALLOWED_ORIGINS` | CORS explícito; vacío = mismo origen. |
| `LLM_PROVIDER_CHAIN` | Orden de proveedores: `openrouter,gemini,groq`. |
| `GROQ_API_KEY` | Fallback gratuito de baja latencia. |
| `GEMINI_API_KEY` | Fallback del LLM y visión (`/api/vision`). |
| `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | Avisos de emergencia por SMS/WhatsApp. |
| `TWILIO_CHANNEL` | `sms` o `whatsapp` (por defecto `whatsapp`). |
| `EMERGENCY_CONTACT_NAME`, `EMERGENCY_CONTACT_PHONE` | Contacto de emergencia por defecto. |
| `PUBLIC_BASE_URL` | URL HTTPS pública para que Twilio descargue fotos/videos. |
| `SESSION_COOKIE_SECURE` | `1` en HTTPS, `0` en local. |

## Endpoints principales

| Método | Ruta | Descripción |
|---|---|---|
| POST | `/api/chat` | Turno de conversación (texto o acción). |
| POST | `/api/speak` | Síntesis de voz con edge-tts. |
| GET/POST | `/api/profile` | Nombre y ciudad de la sesión. |
| GET/POST | `/api/measurements` | Mediciones caseras del usuario. |
| GET/POST | `/api/reminders` | Recordatorios del usuario. |
| GET | `/api/briefing` | Resumen de clima, noticias y movilidad. |
| GET/POST/DELETE | `/api/contacts` | Contactos de confianza (máx. 8). |
| POST | `/api/notify` | Avisar «estoy bien» o «necesito ayuda». |
| GET/POST | `/api/emergency/contact` | Consultar o guardar el contacto de emergencia. |
| POST | `/api/emergency` | Enviar alerta con motivo, ubicación y medios. |
| POST | `/api/vision` | Leer o describir una imagen (Gemini). |
| POST | `/api/log-call` | Registro de sesión de voz. |
| POST | `/api/knowledge/upload` | Subir PDF (requiere `X-Admin-Token`). |
| GET | `/api/knowledge/documents` | Listar documentos (admin). |
| POST | `/api/knowledge/delete` | Borrar documento (admin). |
| GET | `/api/health` | Estado de proveedores y servicios. |

## Seguridad y privacidad

- Los endpoints de conocimiento exigen `ADMIN_TOKEN`.
- Sesiones con cookies `HttpOnly`, `SameSite=Lax` y `Secure` en producción.
- Rate limiting por IP en chat, voz, mediciones y recordatorios.
- No se solicitan documentos, claves ni datos de tarjeta.
- El texto de conversación se guarda para personalizar la atención; define una
  política de retención y consentimiento acorde con la **Ley 1581 de 2012**.
- En producción, activa RLS en Supabase y usa claves con permisos mínimos.
- Cada sesión recibe un `usuario_id` aleatorio firmado en la cookie; las
  mediciones y recordatorios se filtran por ese id, no solo por el nombre.
- Las alertas y contactos se guardan con el mismo `usuario_id`; sin Supabase
  funcionan en la sesión actual, pero no sobreviven a un reinicio.
- La cámara y la ubicación solo se usan cuando usted abre la foto grupal o
  confirma una emergencia; el navegador pide permiso explícito.
- Las fotos/videos de emergencia se guardan en `instance/emergency_media`.
  Asegúrese de que `instance/` esté fuera de Git y con permisos restringidos.
- Define una `SECRET_KEY` fija para conservar el acceso a los datos entre
  reinicios; con clave efímera la sesión se pierde.
- Esto protege el acceso casual entre visitantes, pero **no sustituye una
  autenticación real**: para uso multidispositivo o datos sensibles usa
  Supabase Auth + RLS.

## Base de datos

Ejecuta `schema_supabase.sql` en un proyecto nuevo o las migraciones
`migrations/001_security_y_mediciones.sql`,
`002_identidad_sesion.sql`, `003_alertas_emergencia.sql` y
`004_contactos.sql` sobre una base existente. La 002 añade `usuario_id`; las
filas antiguas quedan con ese campo vacío y no aparecen en las consultas
nuevas hasta que las asignes manualmente. La 003 registra alertas y la 004
contactos de confianza.

## Disponibilidad 24/7

La PWA solo puede cuidar mientras la pestaña o el teléfono estén activos. Para
una vigilancia real 24/7 hace falta un canal persistente (Telegram, WhatsApp o
llamada entrante) y un planificador en el servidor; eso aún no está incluido.
IAM lo dice con honestidad y recomienda mantener el teléfono cargado y a la
mano.

## Pruebas

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Despliegue

Con Docker:

```bash
docker build -t iam .
docker run --env-file .env -p 5000:5000 iam
```

También funciona con `Procfile`/`start.sh` (Gunicorn). No uses
`FLASK_DEBUG=1` en producción.

## Recursos gratuitos utilizados

- LLM: OpenRouter (`:free`), Google Gemini, Groq.
- Visión: Google Gemini (lectura de etiquetas y documentos).
- Voz: edge-tts (Microsoft Edge).
- Clima/geocodificación: Open-Meteo (sin clave).
- Divisas: open.er-api.com (sin clave).
- Noticias: Google News RSS (sin clave).
- Café: datos.gov.co (sin clave).
- Datos/RAG: Supabase y Pinecone (niveles gratuitos).
- Emergencias: Twilio solo para SMS/WhatsApp de alerta; sin credenciales se
  ofrecen enlaces manuales de WhatsApp/SMS.

## Próximos pasos sugeridos

- Canal persistente 24/7 (Telegram/WhatsApp) con planificador y recordatorios
  proactivos.
- Panel del cuidador con Supabase Auth y RLS.
- Radio real vía Radio Browser API.
- Streaming de voz por frases para menor latencia.
- Pruebas con adultos mayores y ajuste de accesibilidad.
