-- Load the generated CSVs (mounted at /data/csv). Order respects foreign keys.
COPY suppliers          FROM '/data/csv/suppliers.csv'          WITH (FORMAT csv, HEADER true);
COPY supplier_batches   FROM '/data/csv/supplier_batches.csv'   WITH (FORMAT csv, HEADER true);
COPY vehicles           FROM '/data/csv/vehicles.csv'           WITH (FORMAT csv, HEADER true);
COPY vehicle_components FROM '/data/csv/vehicle_components.csv' WITH (FORMAT csv, HEADER true);
COPY test_results       FROM '/data/csv/test_results.csv'       WITH (FORMAT csv, HEADER true);
COPY customer_feedback  FROM '/data/csv/customer_feedback.csv'  WITH (FORMAT csv, HEADER true);

ANALYZE;
