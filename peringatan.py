nama_akun = input("Masukkan nama akun (Pribadi/Bisnis): ")
saldo_awal = int(input("Masukkan saldo awal (Rp): "))
batas_aman = int(input("Masukkan batas minimal saldo aman (Rp): "))
pengeluaran = int(input("Masukkan nominal pengeluaran baru (Rp): "))

sisa_saldo = saldo_awal - pengeluaran

print("\n--- HASIL PENGECEKAN ---")
print(f"Akun: {nama_akun} | Sisa Saldo: Rp{sisa_saldo:,}")
if sisa_saldo <= 0:
    print("BAHAYA: Saldo habis atau minus! Segera hentikan pengeluaran.")
elif sisa_saldo < batas_aman:
    print("WASPADA: Saldo sudah di bawah batas aman!")
else:
    print("AMAN: Kondisi keuangan masih terkendali.")