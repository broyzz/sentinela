CREATE TABLE IF NOT EXISTS verificacoes (
    id                      uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    id_externo              text,
    origem                  text NOT NULL,
    modelo                  text NOT NULL,
    versao_prompt           text NOT NULL,
    pergunta                text NOT NULL,
    resposta                text NOT NULL,
    trechos                 jsonb NOT NULL,
    situacao                text NOT NULL DEFAULT 'pendente'
                            CHECK (situacao IN ('pendente', 'concluida', 'falhou')),
    tentativas              integer NOT NULL DEFAULT 0,
    motivo_falha            text,
    criada_em               timestamptz NOT NULL DEFAULT now(),
    concluida_em            timestamptz,
    modelo_avaliador        text,
    versao_prompt_avaliador text,
    tempo_ms                integer,
    tokens_entrada          integer,
    tokens_saida            integer,
    custo_usd               double precision,
    -- Impede análise duplicada. Pedidos sem id_externo (nulo) não entram na regra.
    UNIQUE (origem, id_externo)
);

CREATE TABLE IF NOT EXISTS afirmacoes (
    verificacao_id uuid NOT NULL REFERENCES verificacoes (id) ON DELETE CASCADE,
    ordem          integer NOT NULL,
    texto          text NOT NULL,
    classificacao  text NOT NULL CHECK (classificacao IN ('apoiada', 'contradita', 'sem_apoio')),
    trecho_id      text,
    justificativa  text NOT NULL,
    PRIMARY KEY (verificacao_id, ordem)
);

CREATE INDEX IF NOT EXISTS verificacoes_por_modelo
    ON verificacoes (modelo, versao_prompt, criada_em);
