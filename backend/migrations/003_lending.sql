CREATE TABLE trays (
    id uuid PRIMARY KEY,
    name text NOT NULL UNIQUE,
    run_id uuid NOT NULL REFERENCES runs(id),
    created_by uuid REFERENCES users(id),
    state jsonb NOT NULL CHECK (jsonb_typeof(state) = 'object'),
    version integer NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE tray_receipts (
    tray_id uuid NOT NULL REFERENCES trays(id),
    receipt text NOT NULL,
    action text NOT NULL CHECK (action IN ('lend','return','label','reissue')),
    request jsonb NOT NULL,
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (tray_id, receipt)
);
CREATE INDEX trays_recent ON trays (created_at DESC, id DESC);
CREATE INDEX trays_run ON trays (run_id, created_at DESC);
