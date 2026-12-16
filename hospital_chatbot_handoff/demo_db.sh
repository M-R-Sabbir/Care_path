#!/bin/sh
# Builds a demo database with three made-up patients. No real data.
set -e
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v pw="$DB_PASSWORD" <<'SQL'
CREATE TABLE patients (patient_id text PRIMARY KEY, age int, age_group text, gender text,
  has_diabetes text, has_hypertension text, has_heart_disease text, conditions text, status text);
CREATE TABLE health_measurements (measurement_id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  patient_id text NOT NULL REFERENCES patients, bmi numeric, hba1c_pct numeric, glucose_mg_dl numeric,
  total_cholesterol_mg_dl numeric, systolic_bp_mmhg numeric, diastolic_bp_mmhg numeric, heart_rate_bpm numeric);
INSERT INTO patients VALUES
  ('P900001', 34, '30-39', 'Female', 'No', 'No', 'No', 'None recorded', 'Active'),
  ('P900002', 52, '50-59', 'Male', 'No', 'Yes', 'No', 'Hypertension', 'Active'),
  ('P900003', 67, '60-69', 'Female', 'Yes', 'Yes', 'No', 'Diabetes, hypertension', 'Active');
INSERT INTO health_measurements (patient_id, bmi, hba1c_pct, glucose_mg_dl, total_cholesterol_mg_dl,
  systolic_bp_mmhg, diastolic_bp_mmhg, heart_rate_bpm) VALUES
  ('P900001', 22.4, 5.2, 92, 172, 116, 76, 72),
  ('P900002', 28.1, 5.9, 108, 224, 148, 94, 80),
  ('P900003', 31.5, 8.4, 196, 241, 182, 104, 88);
CREATE ROLE chatbot_ro LOGIN PASSWORD :'pw';
ALTER ROLE chatbot_ro SET default_transaction_read_only = on;
ALTER ROLE chatbot_ro SET statement_timeout = '5s';
GRANT SELECT ON patients, health_measurements TO chatbot_ro;
ALTER TABLE patients ENABLE ROW LEVEL SECURITY;
ALTER TABLE health_measurements ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_row ON patients FOR SELECT TO chatbot_ro USING (patient_id = current_setting('app.patient_id', true));
CREATE POLICY own_rows ON health_measurements FOR SELECT TO chatbot_ro USING (patient_id = current_setting('app.patient_id', true));
SQL
