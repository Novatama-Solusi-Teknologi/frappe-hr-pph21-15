# Konfigurasi PT PUP - rilis 0.11.0

Form master memakai 2-3 kolom; tabel mapping tetap selebar form.
Profil massal dapat dibuat melalui [Bulk PPh21 Employee Tax Profile](BULK_PROFILE.md).

## 1. Komponen dan akun

Pilih tiga Salary Component yang sudah ada pada bagian **Pilihan Komponen PPh21**.
Nama bebas; satu master dapat dipakai untuk peran yang sama pada banyak Settings dan
payroll dari berbagai Salary Structure. Install/Save/migrate tidak membuat master baru.
Contoh peran dan akun:

| Komponen | Tipe | Taxable | Accounts yang diisi di Salary Component |
|---|---|---|---|
| PPh21 Tunjangan Pajak | Earning | Ya | Beban Tunjangan PPh 21 |
| PPh21 Potongan Pajak | Deduction | Tidak | Utang PPh 21 |
| PPh21 Pengembalian Pajak | Earning | Tidak | Utang PPh 21 |

Semua tidak bergantung pada payment days, tidak statistical, dan tidak memakai formula.
Komponen ditambahkan otomatis setelah HRMS menghitung gaji aktual. **Jangan memasukkannya ke
Salary Structure/Additional Salary.** Pengaturan ini diperiksa kembali pada setiap kalkulasi.

Di PPh21 Settings isi **Nama Pengaturan**, Company, tiga pilihan komponen pajak dan mapping.
Lengkapi Accounts per Company langsung pada master sebelum Save: akun aktif, IDR, non-group;
Expense untuk tunjangan, Liability untuk potongan/refund. Save tidak menimpa Accounts.
Abbreviation wajib; Amount nol; Formula/Condition kosong; kedua Do Not Include, Depends on
Payment Days, Statistical, Variable Tax, Flexible Benefit, Only Tax Impact dan Amount Based
on Formula tidak dicentang. Ketiga master harus berbeda dan aktif.
Satu Company boleh memiliki beberapa Settings dengan komponen bersama atau berbeda.
Jika COA berbeda dalam Company sama, gunakan komponen berbeda untuk peran terkait saja.
Contoh:

| Nama Settings | Company | Beban tunjangan | Utang PPh21 | Profil pegawai |
|---|---|---|---|---|
| PUP - Kantor | PT PUP | Beban PPh21 Kantor | Utang PPh21 Kantor | Kelompok kantor |
| PUP - Produksi | PT PUP | Beban PPh21 Produksi | Utang PPh21 Produksi | Kelompok produksi |

Nama akun di atas ilustrasi; pilih akun COA yang benar-benar ada. Kedua Settings tetap
memerlukan mapping semua komponen yang muncul pada slip kelompoknya.
PPh21 Settings tidak memiliki pilihan akun. Setiap komponen harus mempunyai tepat satu
baris Accounts untuk Company payroll. Beberapa baris untuk Company berbeda diperbolehkan.
Company tidak dapat diganti setelah Settings disimpan.
Tidak ada Company, Chart of Accounts atau Journal Entry yang dibuat otomatis oleh instalasi.

Pengaturan pembulatan awal Floor IDR (ke bawah rupiah penuh). Pilih Half Up IDR bila itu
kebijakan payroll yang telah dicocokkan dengan pelaporan. Setelah ada slip submitted,
perubahan akun komponen/pembulatan Settings yang digunakan diblokir. Pembulatan PKP ke ribuan rupiah tetap wajib di engine.

## 2. Pemetaan komponen

Dropdown Salary Component menampilkan nama, kode abbreviation, dan tipe komponen.
Kode juga tampil pada kolom Kode Komponen; pencarian bisa memakai nama atau kode.

Seluruh komponen yang muncul pada slip pegawai PPh21 wajib dipetakan secara eksplisit.
Checkbox Is Tax Applicable bawaan tidak menjadi sumber keputusan pajak app; mapping ini
adalah sumbernya. Selaraskan checkbox bawaan untuk menghindari kebingungan pengguna.

| Contoh | Treatment | Catatan |
|---|---|---|
| Gaji pokok, tunjangan, lembur | Taxable Cash | Penghasilan tunai objek pajak |
| THR, bonus | Taxable Cash | Additional Salary pada bulan yang sama |
| Gaji ke-13 dibayar terpisah | Taxable Cash | Additional Salary dengan Off-Cycle PPh21, lewat Payroll Entry off-cycle |
| JKK/JKM/BPJS Kesehatan pemberi kerja | Taxable Noncash | Masuk bruto pajak, tidak dibayar tunai |
| Natura kena pajak | Taxable Noncash | Hanya yang objek pajak setelah pengecualian |
| JHT/JP pegawai yang memenuhi syarat | Annual Deduction | Pengurang tahunan; tetap potongan THP bulanan |
| Zakat wajib yang memenuhi syarat melalui pemberi kerja | Annual Deduction | Periksa penerima dan bukti pembayaran |
| Reimbursement/nonobjek yang memenuhi syarat | Non Taxable | Bukan blanket exemption untuk seluruh reimbursement |
| BPJS Kesehatan pegawai, kasbon, potongan lain | Ignore | Tetap mengurangi THP; bukan pengurang fiskal tahunan |

Biaya jabatan dan PTKP **tidak perlu dibuat sebagai komponen deduction**; engine
menghitungnya pada masa terakhir. JHT/JP perusahaan yang memenuhi pengecualian tidak masuk
bruto pajak; jangan memetakannya sebagai Taxable Noncash.

Untuk Noncash gunakan Salary Component **Earning** dengan:

- `Do Not Include in Total = 1`
- `Do Not Include in Accounting Entries = 0`
- `Statistical Component = 0`

HRMS v15 tidak menyimpan Statistical Component sebagai baris Salary Slip; karena itu
komponen sumber noncash bukan Statistical. Pada **Accounts komponen sumber**, isi satu
baris per Company: **Account** = akun Expense, **Akun Utang Noncash** = akun Liability.
Kedua akun aktif, non-group, IDR, dan Company sama. Tidak perlu master pasangan Deduction
atau pilihan pasangan pada Settings. Jika dua akun saat ini berada pada dua baris dengan
Company sama, susun menjadi dua kolom pada satu baris tersebut.

App memasukkan debit beban dan kredit utang langsung pada Journal Entry Payroll Entry
yang sama. Bank Entry tidak membayar nominal noncash. Berlaku juga untuk Earning noncash
Non Taxable/Ignore. Potongan BPJS pegawai tetap komponen tunai tersendiri.
Akun dibekukan dalam snapshot; slip submitted lama tetap memakai alur pasangan lamanya.
Lihat [upgrade dan migrasi akun 0.10.0](UPGRADE_0_10.md).

Formula BPJS yang ada tetap dikelola Salary Structure. App tidak menentukan batas upah,
persentase iuran, atau klasifikasi risiko JKK. Jangan membuat formula komponen dasar bergantung
pada abbreviation komponen pajak pilihan atau field pph21_tax_* karena menyebabkan ketergantungan melingkar.

## 3. Profil pegawai

Buat satu PPh21 Employee Tax Profile per Employee/tahun. Pilih **PPh21 Settings** yang aktif
untuk Company pegawai. Saat pilihan kosong, app mengisi otomatis hanya bila ada satu Settings
aktif yang dapat diakses; jika beberapa, pilih sendiri. Pilihan dikunci setelah profil dipakai slip submitted.
 Pilih Link **Fiscal Year** dari master ERPNext;
angka tahun dihitung dari tanggal periode, bukan nama record. Periode harus Januari-Desember, aktif,
berlaku untuk Company pegawai, dan berada dalam tahun 2024-2026. Company mengikuti Employee. PTKP default dari `Employee.custom_ptkp` jika ada dan dikenali,
namun tetap dapat dikoreksi. Nilai kosong/tidak dikenali perlu dipilih manual.
Pilih status PTKP berdasarkan keadaan yang berlaku untuk tahun pajak itu, dengan bukti HR.
Kategori TER otomatis: A = TK/0,TK/1,K/0; B = TK/2,TK/3,K/1,K/2; C = K/3.

NIK/NPWP **opsional**. Jika diisi, app memeriksa format 15/16 digit.
Checkbox verifikasi identitas hanya catatan manual; kosong/tidak terverifikasi tidak memblokir
penyimpanan profil atau payroll. App tidak menghubungi DJP dan tidak otomatis menandai identitas
sebagai terverifikasi. Perhitungan tetap memakai skema Normal yang didukung app.

Mulai v0.3.1, **Pegawai tetap untuk tujuan PPh 21** dan **WP dalam negeri sepanjang tahun pajak**
otomatis tercentang pada profil baru. Nilai profil yang sudah tersimpan tidak diubah.
Periksa kesesuaiannya dengan kondisi pegawai; validasi cakupan perhitungan tetap berlaku.
Pegawai mulai Juli atau
resign April tetap dapat termasuk WP dalam negeri sepanjang tahun; ini berbeda dari baru
menjadi/berhenti sebagai subjek pajak dalam negeri. Kasus kedua tidak dicakup rilis ini.
Pilih fasilitas Normal; DTP diblokir karena memerlukan mekanisme pembayaran dan pelaporan berbeda.

Tanggal mulai/resign berasal dari Employee. Isi relieving date **sebelum** membuat slip akhir.
Perubahan status pajak/profile setelah digunakan pada slip submitted diblokir; koreksi dengan
pembatalan/amendment berurutan dan pembetulan pelaporan bila diperlukan.

## 4. Migrasi pertengahan tahun

Contoh mulai memakai app September 2026:

- Opening through month = 8.
- Opening gross = bruto Januari–Agustus **termasuk tunjangan pajak** dan komponen noncash objek pajak.
- Opening allowance = tunjangan pajak Januari–Agustus (bagian dari opening gross, bukan penambahan kedua).
- Opening deductions = JHT/JP/iuran pensiun/zakat yang diperbolehkan Januari–Agustus.
- Opening tax = PPh 21 yang sudah dipotong Januari–Agustus, dalam rupiah penuh.
- Opening reference = nomor/path kertas kerja yang sudah diperiksa payroll.

Jangan masukkan biaya jabatan atau PTKP sebagai opening deductions. Jangan masukkan
penghasilan dari pemberi kerja lain. Setiap bulan setelah cutoff harus mempunyai satu slip PPh21
submitted berurutan; sistem menolak histori yang berlubang. Untuk bulan bekerja dengan gaji
nihil, buat slip nihil agar riwayat lengkap.

Jika ada slip lama non-PPh21 sebelum cutoff dalam ERPNext, saldo awal tetap diisi dari kertas
kerja dan slip tersebut tidak dijumlah ulang. Saldo awal tidak boleh tumpang tindih dengan
slip PPh21 submitted. Masa terakhir/resign tidak boleh dimasukkan sebagai saldo awal.

## 5. Payroll bulanan dan THR

Pakai Payroll Frequency Monthly. Periode kerja boleh lintas bulan dengan panjang maksimum
31 hari, misalnya 26 Agustus–25 September 2026. Start/End Date tetap untuk absensi/prorata HRMS.
**Posting Date adalah tanggal pembayaran yang dipakai app untuk tahun dan masa pajak.**
Contoh Posting Date 25 September 2026 masuk September, memakai Tax Profile Fiscal Year 2026.
Tanggal klik Submit maupun tanggal Bank Payment terpisah tidak mengubah masa pajak otomatis.
Pastikan Posting Date sesuai administrasi pembayaran/masa terutang perusahaan. Payroll Period
HRMS tetap dikonfigurasi sesuai kebutuhan HRMS; Fiscal Year profil pajak harus Januari–Desember.

Saldo awal sampai Agustus berarti masa pembayaran Januari–Agustus. Riwayat mulai September
harus berurutan. Karyawan baru yang mulai bekerja dalam periode kerja pertama boleh menerima
gaji pertama pada bulan berikutnya tanpa slip nihil pada bulan join; bulan pembayaran pertama
disimpan dalam kertas kerja. Bila pegawai sudah bekerja sebelum periode pertama yang diinput,
riwayat sebelumnya tetap diperlukan atau harus dicakup saldo awal.

Untuk resign, slip terakhir harus mencakup sampai tanggal berhenti dan dibayar dalam bulan
resign. Pembayaran setelah bulan resign masih di luar cakupan. Jangan memaksakan tanggal palsu;
tinjau proses payroll final. Lihat [contoh cutoff dan upgrade](UPGRADE_0_5.md).

Tambahkan THR/bonus melalui Additional Salary sebelum slip masa tersebut disubmit.
Payroll Date Additional Salary harus masuk Start/End Date slip agar dipungut HRMS. Bila ada
pembayaran THR lebih dulu, proses pembayaran/advance mengikuti akuntansi perusahaan, tetapi
kertas kerja pajak bulan tetap satu slip gabungan.

Mulai 0.11.0, pembayaran yang harus memiliki slip terpisah pada bulan yang sama (misalnya
Gaji ke-13) memakai **payroll off-cycle**: centang **Off-Cycle PPh21** pada Additional Salary
dan pada Payroll Entry khusus. PPh21 slip off-cycle dan slip reguler dihitung atas total
bruto masa sesuai urutan submit. Lihat [payroll off-cycle 0.11.0](UPGRADE_0_11.md).

Hapus komponen income tax lama dari struktur pegawai yang memakai PPh21. Jangan menggunakan
Variable Based On Taxable Salary untuk komponen pajak PPh21. Pegawai tanpa PPh21 Enabled
mempertahankan kalkulasi native; pegawai PPh21 membutuhkan Settings yang aktif.

### Hitung ulang PPh21 pada draft

Mulai 0.10.1, buka detail Salary Slip draft dari Payroll Entry, lalu:

1. Tambahkan komponen manual dan isi nominalnya pada Earnings/Deductions. Pastikan
   komponen tersebut sudah dipetakan di PPh21 Settings yang dipakai profil pegawai.
2. Klik **Hitung Ulang PPh21**. Perubahan yang belum disimpan ikut disimpan sebagai
   draft. Tidak perlu menekan Save terlebih dahulu. Tombol juga dapat dipakai pada
   draft tanpa perubahan, misalnya setelah mapping Settings diperbarui.
3. Periksa komponen pajak, Gross Pay, Total Deduction, Net Pay, serta Kertas Kerja PPh21.

Tombol hanya tersedia untuk slip yang sudah tersimpan, memiliki profil PPh21,
berstatus Draft, dan dapat ditulis oleh pengguna. Slip baru mendapat perhitungan
pertama saat Save. Submitted/Cancelled tidak mendapat tombol ini. Validasi dan
izin Save standar tetap berlaku; bila mapping belum lengkap, lengkapi lalu ulangi.
Tidak ada submit atau jurnal yang dibuat oleh tombol.

Gunakan komponen manual tersendiri untuk tambahan di luar struktur. Komponen yang
berasal dari formula Salary Structure atau Additional Salary tetap dihitung ulang
sesuai sumbernya oleh HRMS; tombol ini bukan pengunci override nominal komponen
berformula. Nominal manual yang dimasukkan langsung adalah nominal aktual slip.
Komponen pajak otomatis diganti dengan hasil terbaru, sehingga klik berulang tidak
menambah duplikat tunjangan/potongan pajak. Masa pajak tetap mengikuti Posting Date.

Contoh: tambahkan bonus manual Rp1.000.000 (Taxable Cash) pada gaji Rp10.000.000,
lalu hitung ulang. Bruto sebelum tunjangan PPh21 menjadi Rp11.000.000. Untuk Gross Up,
tunjangan dan potongan pajak dihitung kembali atas bruto baru; bonus tetap ada pada slip.

Deploy source 0.10.1, jalankan migrate/build assets, lalu reload Desk untuk memuat
tombol baru. Tidak ada patch data baru pada rilis ini.

## 6. Masa terakhir dan pengembalian

Engine menjumlah riwayat aktual, menghitung biaya jabatan 5% (maksimum 500.000 × bulan bekerja),
pengurang yang diperbolehkan, PTKP, PKP floor ribuan, dan tarif progresif Pasal 17.
Untuk Gross Up, tunjangan masa terakhir diselesaikan dengan menghitung ulang PKP pada setiap
iterasi sampai tunjangan = tambahan pajak. Tidak memakai TER pada masa terakhir.

Jika lebih potong, tunjangan masa terakhir nol dan selisih dibayar sebagai PPh21 Pengembalian
PPh 21. **Tidak ada clawback otomatis atas tunjangan sebelumnya.** Refund bukan penghasilan
kena pajak baru. Dengan desain ini THP masa terakhir bisa meningkat karena pengembalian.

## 7. Jurnal ilustratif

Untuk bruto tunai 10 juta TK/0 dengan gross-up Floor IDR:

| Account | Debit | Kredit |
|---|---:|---:|
| Beban gaji | 10.000.000 | |
| Beban tunjangan PPh 21 | 230.179 | |
| Utang PPh 21 | | 230.179 |
| Utang gaji | | 10.000.000 |

Jika ada refund 100.000: debit Utang PPh 21, kredit Utang Gaji 100.000 melalui komponen
pengembalian. Penyetoran pajak/debit saldo pajak dan kompensasi pelaporan tetap ditangani
proses akuntansi dan pajak perusahaan. Uji jurnal Payroll Entry pada staging sebelum produksi.

## 8. Koreksi dan audit

Kertas kerja JSON menyimpan versi/hash aturan, metode pembulatan, mapping/nominal, saldo awal,
referensi slip sebelumnya, akun, dan hasil. Buka tombol Kertas Kerja PPh 21 pada Salary Slip.
PPh21 Register hanya menampilkan slip submitted dan mengikuti permission Salary Slip.
PPh21 TER Reference menampilkan seluruh master tarif.

Untuk koreksi bulan lampau, batalkan dari bulan terbaru ke bulan yang perlu diperbaiki,
amend, lalu proses ulang secara kronologis. Jangan mengedit database langsung. Migrate tidak
mengubah snapshot submitted, saldo awal atau payroll yang telah diposting.

Pemetaan dan akun perusahaan dapat memengaruhi slip draft berikutnya. Hindari mengubah
account Salary Component saat Payroll Entry belum selesai diposting; selesaikan jurnal dahulu.


## Checkbox noncash setelah perubahan Salary Component

Mulai 0.6.0, noncash tetap tidak masuk total tunai tetapi masuk jurnal. App menyelaraskan
flag baris; sejak 0.10.0 debit beban dan kredit utang memakai akun langsung. Statistical
Component harus tidak dicentang pada master maupun baris struktur. [Langkah konfigurasi](UPGRADE_0_10.md).


## Membaca kertas kerja

Mulai 0.5.2, tombol **Kertas Kerja PPh 21** pada Salary Slip menampilkan tabel yang dapat
langsung dibaca. Ringkasan nominal tampil pada form; JSON audit disembunyikan.
Lihat [panduan kertas kerja](KERTAS_KERJA.md) untuk rincian bagian dan slip versi lama.
