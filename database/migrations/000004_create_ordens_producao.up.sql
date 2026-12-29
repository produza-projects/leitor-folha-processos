CREATE TABLE ordens_producao (
    ordem_producao TEXT PRIMARY KEY,
    caminho_id BIGINT NOT NULL REFERENCES caminhos (id)
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'leitor_folha_processos') THEN
        GRANT SELECT ON TABLE ordens_producao TO leitor_folha_processos;
    END IF;

    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'leitor_folha_processos_data_sync') THEN
        GRANT SELECT, INSERT ON TABLE ordens_producao TO leitor_folha_processos_data_sync;
    END IF;
END
$$;
