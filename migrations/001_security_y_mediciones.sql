-- ================================================
-- Migración 001: seguridad de datos y mediciones
-- Ejecutar en el SQL Editor de Supabase.
-- ================================================

-- 1) UNIQUE en email para permitir upsert por email.
--    Si hay emails duplicados, primero limpia los duplicados:
--    DELETE FROM usuarios a USING usuarios b
--      WHERE a.id > b.id AND a.email = b.email;
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'usuarios_email_key'
    ) THEN
        ALTER TABLE usuarios ADD CONSTRAINT usuarios_email_key UNIQUE (email);
    END IF;
END $$;

-- 2) Tabla de mediciones caseras (seguimiento orientativo, no diagnóstico).
CREATE TABLE IF NOT EXISTS mediciones (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    usuario_nombre TEXT NOT NULL,
    tipo TEXT NOT NULL,
    valor TEXT NOT NULL,
    unidad TEXT,
    notas TEXT,
    medido_en TIMESTAMPTZ DEFAULT NOW(),
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_mediciones_nombre ON mediciones(usuario_nombre);
CREATE INDEX IF NOT EXISTS idx_mediciones_fecha ON mediciones(medido_en);

COMMENT ON TABLE mediciones IS
    'Mediciones caseras del adulto mayor con fines orientativos (no diagnóstico).';

-- 3) Índices que faltaban para las sesiones de voz.
CREATE INDEX IF NOT EXISTS idx_llamadas_nombre ON llamadas(usuario_nombre);
CREATE INDEX IF NOT EXISTS idx_llamadas_fecha ON llamadas(created_at);

-- 4) (Recomendado en producción) Activar RLS y crear políticas acordes a la app.
-- ALTER TABLE usuarios ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE recordatorios ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE mediciones ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE conversaciones ENABLE ROW LEVEL SECURITY;
-- ALTER TABLE llamadas ENABLE ROW LEVEL SECURITY;
