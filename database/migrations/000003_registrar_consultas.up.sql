CREATE TABLE consultas (
    id_consulta UUID PRIMARY KEY,
    registrada_em TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resultado TEXT NOT NULL CHECK (
        resultado IN ('localizada', 'nao_encontrada', 'erro')
    )
);

CREATE INDEX idx_consultas_registrada_em ON consultas (registrada_em);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_roles WHERE rolname = 'leitor_folha_processos'
    ) THEN
        GRANT INSERT, SELECT ON TABLE consultas TO leitor_folha_processos;
    END IF;
END
$$;
