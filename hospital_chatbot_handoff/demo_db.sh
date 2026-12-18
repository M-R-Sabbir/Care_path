#!/bin/sh
# Builds a demo database with three made-up patients. No real data.
set -e
psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v pw="$DB_PASSWORD" <<'SQL'
CREATE TABLE patients (patient_id text PRIMARY KEY, source_dataset text NOT NULL, age int NOT NULL,
  age_group text, gender text, education_level text, employment_status text, family_history text,
  has_diabetes text, has_hypertension text, has_heart_disease text, condition_code text, conditions text,
  status text, password text);
CREATE TABLE health_measurements (measurement_id int GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  patient_id text NOT NULL REFERENCES patients, bmi numeric, bmi_category text, smoking_status text,
  hba1c_pct numeric, glucose_mg_dl numeric, total_cholesterol_mg_dl numeric, triglycerides_mg_dl numeric,
  hdl_mg_dl numeric, ldl_mg_dl numeric, low_hdl_cholesterol text, high_ldl_cholesterol text,
  systolic_bp_mmhg numeric, diastolic_bp_mmhg numeric, blood_pressure_mmhg numeric, high_blood_pressure text,
  heart_rate_bpm numeric, crp_mg_l numeric, homocysteine_umol_l numeric, sleep_hours numeric,
  physical_activity text, stress_level text, sugar_consumption text, alcohol_intake numeric,
  salt_intake numeric, visit_date date NOT NULL);
CREATE INDEX idx_measurements_patient_date ON health_measurements (patient_id, visit_date);
INSERT INTO patients (patient_id, source_dataset, age, age_group, gender, family_history,
  has_diabetes, has_hypertension, has_heart_disease, condition_code, conditions, status) VALUES
  ('P900001', 'diabetes', 34, 'Middle', 'Female', NULL, 'No', 'No', 'No', 'N', 'No chronic condition recorded', 'Normal'),
  ('P900002', 'heart', 52, 'Mature', 'Male', 'Yes', 'No', 'Yes', 'No', 'HY', 'Hypertension only', 'Abnormal'),
  ('P900003', 'hypertension', 67, 'Senior', 'Female', 'Yes', 'Yes', 'Yes', NULL, 'DI_HY', 'Diabetes and hypertension', 'Abnormal');
INSERT INTO health_measurements (patient_id, bmi, bmi_category, smoking_status, hba1c_pct, glucose_mg_dl, visit_date) VALUES
  ('P900001', 22.4, 'Normal', 'Never', 5.2, 92, '2026-03-10');
INSERT INTO health_measurements (patient_id, bmi, bmi_category, smoking_status, glucose_mg_dl, total_cholesterol_mg_dl,
  triglycerides_mg_dl, low_hdl_cholesterol, high_ldl_cholesterol, blood_pressure_mmhg, high_blood_pressure, crp_mg_l,
  homocysteine_umol_l, sleep_hours, physical_activity, stress_level, sugar_consumption, visit_date) VALUES
  ('P900002', 28.1, 'Overweight', 'Former', 108, 224, 180, 'Yes', 'No', 148, 'Yes', 4.2, 12.5, 6.4, 'Low', 'High', 'Medium', '2026-05-02');
INSERT INTO health_measurements (patient_id, bmi, bmi_category, smoking_status, glucose_mg_dl, total_cholesterol_mg_dl,
  triglycerides_mg_dl, hdl_mg_dl, ldl_mg_dl, low_hdl_cholesterol, high_ldl_cholesterol, systolic_bp_mmhg, diastolic_bp_mmhg,
  heart_rate_bpm, sleep_hours, physical_activity, stress_level, alcohol_intake, salt_intake, visit_date) VALUES
  ('P900003', 31.5, 'Obese', 'Never', 172, 236, 190, 44, 150, 'No', 'No', 164, 98, 84, 6.0, 'Low', 'Medium', 2.0, 9.5, '2025-11-20'),
  ('P900003', 31.0, 'Obese', 'Never', 196, 241, 210, 41, 158, 'No', 'Yes', 182, 104, 88, 5.8, 'Low', 'High', 2.0, 10.2, '2026-06-15');
CREATE ROLE chatbot_ro LOGIN PASSWORD :'pw';
ALTER ROLE chatbot_ro SET default_transaction_read_only = on;
ALTER ROLE chatbot_ro SET statement_timeout = '5s';
GRANT SELECT ON patients, health_measurements TO chatbot_ro;
ALTER TABLE patients ENABLE ROW LEVEL SECURITY;
ALTER TABLE health_measurements ENABLE ROW LEVEL SECURITY;
CREATE POLICY own_row ON patients FOR SELECT TO chatbot_ro USING (patient_id = current_setting('app.patient_id', true));
CREATE POLICY own_rows ON health_measurements FOR SELECT TO chatbot_ro USING (patient_id = current_setting('app.patient_id', true));
SQL
