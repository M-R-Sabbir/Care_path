from connection import get_connection
from tools import get_patient_profile, get_health_measurements

conn = get_connection("P000001")
print(get_patient_profile(conn))
print(get_health_measurements(conn))
conn.close()

from tools import get_patient_context

print(get_patient_context("P000001"))
print(get_patient_context("P999999"))