-- Relational source schema. Primary and foreign keys also help Ontop optimise SPARQL-to-SQL.

CREATE TABLE suppliers (
    supplier_id       TEXT PRIMARY KEY,
    name              TEXT NOT NULL,
    country           TEXT NOT NULL,
    part_type         TEXT NOT NULL,
    part_description  TEXT NOT NULL
);

CREATE TABLE supplier_batches (
    batch_id                TEXT PRIMARY KEY,
    supplier_id             TEXT NOT NULL REFERENCES suppliers (supplier_id),
    part_type               TEXT NOT NULL,
    delivery_date           DATE NOT NULL,
    quantity                INTEGER NOT NULL,
    inspection_sample_size  INTEGER NOT NULL,
    inspection_defects      INTEGER NOT NULL,
    inspection_result       TEXT NOT NULL CHECK (inspection_result IN ('ACCEPTED', 'REJECTED'))
);

CREATE TABLE vehicles (
    vehicle_id       TEXT PRIMARY KEY,
    model            TEXT NOT NULL,
    plant            TEXT NOT NULL,
    line             TEXT NOT NULL,
    production_date  DATE NOT NULL,
    sale_date        DATE NOT NULL
);

CREATE TABLE vehicle_components (
    vehicle_id  TEXT NOT NULL REFERENCES vehicles (vehicle_id),
    part_type   TEXT NOT NULL,
    batch_id    TEXT NOT NULL REFERENCES supplier_batches (batch_id),
    PRIMARY KEY (vehicle_id, part_type)
);

CREATE TABLE test_results (
    test_id         TEXT PRIMARY KEY,
    vehicle_id      TEXT NOT NULL REFERENCES vehicles (vehicle_id),
    test_type       TEXT NOT NULL,
    station_id      TEXT NOT NULL,
    test_date       DATE NOT NULL,
    measured_value  NUMERIC(10, 3) NOT NULL,
    unit            TEXT NOT NULL,
    lower_limit     NUMERIC(10, 3),
    upper_limit     NUMERIC(10, 3),
    result          TEXT NOT NULL CHECK (result IN ('PASS', 'FAIL'))
);

CREATE TABLE customer_feedback (
    feedback_id    TEXT PRIMARY KEY,
    vehicle_id     TEXT NOT NULL REFERENCES vehicles (vehicle_id),
    feedback_date  DATE NOT NULL,
    channel        TEXT NOT NULL,
    category       TEXT NOT NULL,
    severity       SMALLINT NOT NULL,
    text           TEXT NOT NULL
);

CREATE INDEX ON supplier_batches (supplier_id);
CREATE INDEX ON vehicle_components (batch_id);
CREATE INDEX ON test_results (vehicle_id);
CREATE INDEX ON test_results (station_id, test_type);
CREATE INDEX ON customer_feedback (vehicle_id);
CREATE INDEX ON customer_feedback (category);
