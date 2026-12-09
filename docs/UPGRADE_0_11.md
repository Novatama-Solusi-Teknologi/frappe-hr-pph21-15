# Upgrade 0.11.0 — payroll off-cycle (Gaji ke-13, bonus terpisah)

Rilis ini memungkinkan **dua payroll dalam satu bulan** untuk pegawai yang sama:
slip gaji reguler dan slip off-cycle (misalnya Gaji ke-13), masing-masing dengan
Payroll Entry, jurnal accrual, dan Bank Entry sendiri. PPh21 tetap dihitung **per masa
pajak**, yaitu atas total bruto seluruh slip pada bulan pembayaran yang sama.

## Mengapa perlu perhitungan gabungan

TER berlaku atas penghasilan bruto **satu masa**. Jika Gaji ke-13 dihitung sebagai slip
tersendiri tanpa memperhatikan gaji reguler, tarif yang dipakai terlalu rendah dan pajak
kurang dipotong. Contoh TK/0, gaji reguler Rp10.000.000 dan Gaji ke-13 Rp10.000.000
dibayar pada Juni:

| Metode | Slip reguler (urutan 1) | Slip Gaji ke-13 (urutan 2) | Total masa Juni | Jika dihitung terpisah |
|---|---:|---:|---:|---:|
| Gross — PPh21 dipotong | 200.000 (TER 2%) | 1.600.000 | 1.800.000 (TER 9% × 20.000.000) | 400.000 |
| Gross Up — tunjangan = PPh21 | 230.179 | 1.747.842 | 1.978.021 (TER 9% × 21.978.021) | 460.358 |

Slip kedua memotong **PPh21 total masa dikurangi PPh21 yang sudah dipotong** slip
sebelumnya pada masa yang sama. Hasil total sama walaupun Gaji ke-13 diproses lebih dulu
daripada gaji reguler; yang berbeda hanya pembagian antar-slip. Desember (atau bulan
resign) tetap memakai rekonsiliasi tahunan; slip kedua di Desember menghitung PPh21 setahun
termasuk slip pertama Desember sebagai masa sebelumnya.

## Konfigurasi sekali

1. **Salary Component** "Gaji ke-13": Type Earning, **Depends on Payment Days tidak
   dicentang**, Accounts berisi akun beban per Company. Komponen tidak perlu ditambahkan
   ke Salary Structure.
2. **PPh21 Settings → Component Mapping**: petakan "Gaji ke-13" sebagai **Taxable Cash**
   pada setiap Settings yang dipakai pegawai penerima.
3. Deploy source **0.11.0**, jalankan `bench --site <site> migrate`, build assets, reload
   Desk. Migrate menambahkan field:
   - Payroll Entry: **Off-Cycle PPh21 (Gaji ke-13/Bonus)**
   - Additional Salary: **Off-Cycle PPh21**
   - Salary Slip: **Payroll Off-Cycle** dan **Urutan Slip dalam Masa** (read only)

Tidak ada data payroll lama yang diubah. Slip lama dianggap reguler dengan urutan 1.

## Proses setiap pembayaran

1. Buat **Additional Salary** per pegawai (atau Data Import massal): Salary Component
   "Gaji ke-13", Amount, **Payroll Date** di dalam periode payroll bulan pembayaran,
   centang **Off-Cycle PPh21**, lalu Submit. Tidak boleh recurring.
2. Buat **Payroll Entry** baru: Posting Date = tanggal pembayaran Gaji ke-13, Start/End
   Date = periode payroll bulan tersebut (boleh sama dengan payroll reguler), centang
   **Off-Cycle PPh21**, lalu **Get Employees**. Hanya pegawai PPh21 Enabled yang memiliki
   Additional Salary off-cycle yang belum dibayar yang masuk daftar. Absensi tidak diperiksa.
3. Submit Payroll Entry, buat slip, periksa **Kertas Kerja PPh21** pada slip, lalu
   **Submit Salary Slip**. Jurnal accrual dan Bank Entry dibuat terpisah dari payroll reguler.

Slip off-cycle hanya berisi Additional Salary off-cycle beserta komponen PPh21 otomatis;
tidak ada gaji pokok, tunjangan struktur, benefit, atau potongan struktur. Additional
Salary yang dicentang Off-Cycle PPh21 tidak pernah masuk slip reguler. Satu Additional
Salary hanya dibayar satu kali walaupun ada beberapa run off-cycle pada periode yang sama.

Payroll reguler berjalan seperti biasa. Slip off-cycle yang sudah submitted tidak
menghalangi **Get Employees** payroll reguler periode yang sama, dan sebaliknya.

## Urutan, pembatalan, dan koreksi

- Setiap slip menyimpan **Urutan Slip dalam Masa** saat submit. Pajak slip berikutnya
  bergantung pada slip sebelumnya, jadi pembatalan harus dimulai dari urutan terbesar
  pada masa yang sama, dan dari masa terbaru untuk masa yang berbeda.
- Slip draft dihitung ulang saat submit. Bila slip lain pada masa yang sama disubmit
  setelah draft dibuat, nilai pajak draft dapat berubah saat submit; periksa ulang
  Kertas Kerja setelah submit.
- Tetap hanya **satu slip reguler** per masa. Slip reguler kedua pada masa yang sama
  ditolak seperti sebelumnya.
- Satu masa wajib memakai metode pajak (Gross/Gross Up) yang sama untuk semua slip.
- Off-cycle tidak bisa ditambahkan ke masa yang sudah memiliki slip submitted pada
  masa yang lebih baru; batalkan berurutan dari masa terbaru bila perlu.

## Pelaporan

Report **PPh21 Register** menampilkan kolom **Off-Cycle** dan **Urutan**. Satu masa dapat
terdiri atas beberapa baris; jumlahkan bruto dan PPh21 per pegawai per masa untuk SPT
Masa. Kertas Kerja slip off-cycle menampilkan bruto gabungan masa, PPh21 seluruh masa,
PPh21 yang sudah dipotong slip lain, dan selisih yang dipotong slip ini.

## Batasan

- Hanya pegawai PPh21 Enabled dan payroll Monthly tanpa timesheet.
- Komponen off-cycle tidak boleh bergantung pada payment days (tidak diprorata absensi).
- Slip off-cycle tidak memproses pinjaman/loan repayment, benefit, atau komponen struktur.
- Tombol **Hitung Ulang PPh21** pada slip off-cycle hanya menghitung ulang dari Additional
  Salary; baris manual tanpa Additional Salary dihapus pada slip off-cycle.
