CREATE TABLE capsules (
    id          UUID                        PRIMARY KEY,
    title       VARCHAR(120)                NOT NULL,
    author      VARCHAR(60),
    created_at  TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    unlock_at   TIMESTAMP(6) WITH TIME ZONE NOT NULL,
    key_id      VARCHAR(64)                 NOT NULL,
    nonce       BYTEA                       NOT NULL,
    ciphertext  BYTEA                       NOT NULL,
    commitment  VARCHAR(64)                 NOT NULL,
    CONSTRAINT ck_capsules_nonce_length CHECK (OCTET_LENGTH(nonce) = 12),
    CONSTRAINT ck_capsules_unlock_after_creation CHECK (unlock_at > created_at)
);

CREATE INDEX idx_capsules_unlock_at ON capsules (unlock_at);
