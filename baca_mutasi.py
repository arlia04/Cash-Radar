import csv

nama_akun = input("Masukkan nama akun (Pribadi/Bisnis): ")
batas_aman = int(input("Masukkan batas minimal saldo aman (Rp): "))

total_masuk = 0
total_keluar = 0

# Membuka dan membaca file mutasi.csv baris demi baris
with open("mutasi.csv", mode="r", encoding="utf-8") as file:
    pembaca = csv.DictReader(file)
    for baris in pembaca:
        nominal = int(baris["nominal"])
        if baris["tipe"] == "masuk":
            total_masuk += nominal
        elif baris["tipe"] == "keluar":
            total_keluar += nominal

sisa_saldo = total_masuk - total_keluar

print("\n--- LAPORAN ANALISIS MUTASI ---")
print(f"Akun          : {nama_akun}")
print(f"Total Masuk   : Rp{total_masuk:,}")
print(f"Total Keluar  : Rp{total_keluar:,}")
print(f"Sisa Saldo    : Rp{sisa_saldo:,}")

if sisa_saldo <= 0:
    print("STATUS: BAHAYA - Saldo habis atau minus!")
elif sisa_saldo < batas_aman:
    print("STATUS: WASPADA - Saldo di bawah batas aman!")
else:
    print("STATUS: AMAN - Keuangan masih terkendali.")