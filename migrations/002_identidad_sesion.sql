-- ================================================
-- Migración 002: identidad de sesión por dispositivo
-- Ejecutar en el SQL Editor de Supabase sobre bases existentes.
--
-- Cada sesión recibe un `usuario_id` aleatorio (cookie firmada). Las
-- mediciones y recordatorios se consultan por ese identificador, no por el
-- nombre, para que un visitante no pueda leer datos de otra persona solo
-- escribiendo su nombre. Esto NO sustituye una autenticación real: para uso
-- multidispositivo o datos sensibles, activa Supabase Auth + RLS.
-- ================================================

ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS usuario_id TEXT;
ALTER TABLE recordatorios ADD COLUMN IF NOT EXISTS usuario_id TEXT;
ALTER TABLE mediciones ADD COLUMN IF NOT EXISTS usuario_id TEXT;
ALTER TABLE conversaciones ADD COLUMN IF NOT EXISTS usuario_id TEXT;
ALTER TABLE llamadas ADD COLUMN IF NOT EXISTS usuario_id TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_usuarios_usuario_id
    ON usuarios(usuario_id) WHERE usuario_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_recordatorios_usuario_id ON recordatorios(usuario_id);
CREATE INDEX IF NOT EXISTS idx_mediciones_usuario_id ON mediciones(usuario_id);
CREATE INDEX IF NOT EXISTS idx_conversaciones_usuario_id ON conversaciones(usuario_id);
CREATE INDEX IF NOT EXISTS idx_llamadas_usuario_id ON llamadas(usuario_id);

-- Nota: las filas antiguas quedan con usuario_id NULL y no se muestran en las
-- consultas nuevas. Si necesitas conservarlas, asigna un usuario_id manual a
-- cada persona y actualiza sus filas antes de desplegar.

-- (Recomendado en producción) RLS y políticas con Supabase Auth.
-- ALTER TABLE usuarios ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE recordatorios ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE mediciones ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE conversaciones ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE llamadas ENABLE ROW LEVEL SECURITY;
