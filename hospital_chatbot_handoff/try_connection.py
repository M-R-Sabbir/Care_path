from connection import get_connection

conn = get_connection("P000001")
rows = conn.execute("SELECT patient_id, age, gender FROM patients").fetchall()
print(rows)
conn.close()