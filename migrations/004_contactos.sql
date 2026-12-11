-- ================================================
-- Migración 004: contactos de confianza
-- Ejecutar en el SQL Editor de Supabase.
-- ================================================

CREATE TABLE IF NOT EXISTS contactos (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    usuario_id TEXT,
    contacto_id TEXT,
    nombre TEXT NOT NULL,
    parentesco TEXT,
    telefono TEXT NOT NULL,
    emergencia BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_contactos_usuario_contacto
    ON contactos(usuario_id, contacto_id);
CREATE INDEX IF NOT EXISTS idx_contactos_usuario ON contactos(usuario_id);
