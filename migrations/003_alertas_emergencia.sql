-- ================================================
-- Migración 003: alertas de emergencia y contactos
-- Ejecutar en el SQL Editor de Supabase.
-- ================================================

ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS contacto_emergencia_nombre TEXT;
ALTER TABLE usuarios ADD COLUMN IF NOT EXISTS contacto_emergencia_telefono TEXT;

CREATE TABLE IF NOT EXISTS alertas_emergencia (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    usuario_id TEXT,
    usuario_nombre TEXT,
    contacto_nombre TEXT,
    contacto_telefono TEXT,
    motivo TEXT,
    estado TEXT,
    twilio_sid TEXT,
    medios INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alertas_usuario_id ON alertas_emergencia(usuario_id);
CREATE INDEX IF NOT EXISTS idx_alertas_fecha ON alertas_emergencia(created_at);
