import sqlite3
import csv
import os

db_path = 'data/surabayasambat_unified.db'
export_dir = 'data/exports'

if not os.path.exists(export_dir):
    os.makedirs(export_dir)

conn = sqlite3.connect(db_path)
cur = conn.cursor()

# Get all table names
cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
tables = cur.fetchall()

exported_files = []

for table_tuple in tables:
    table_name = table_tuple[0]
    
    # Get column names
    cur.execute(f"PRAGMA table_info({table_name})")
    columns = [col[1] for col in cur.fetchall()]
    
    # Get all rows
    cur.execute(f"SELECT * FROM {table_name}")
    rows = cur.fetchall()
    
    csv_file_path = os.path.join(export_dir, f"{table_name}.csv")
    with open(csv_file_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(columns)  # header
        writer.writerows(rows)    # data
        
    exported_files.append((table_name, csv_file_path, len(rows)))

conn.close()

print("Export completed!")
for table, path, row_count in exported_files:
    print(f"- {table}: {row_count} rows -> {path}")
