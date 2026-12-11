# PPh 21 — ERPNext / Frappe HR v15

Custom app PPh 21 Indonesia untuk PT PUP. Rilis **0.12.1**, kandidat untuk uji staging.

Nama tampilan: **PPh 21**. Menu default: **HR > PPh 21**. Nama repository: `frappe-hr-pph21`.
Nama teknis app, metadata project, dan Python package: `frappe_hr_pph21`; gunakan nama dengan underscore
pada perintah `install-app`, `build --app`, dan `run-tests --app`.

Menggunakan Salary Slip dan Payroll Entry standar; tidak mengubah source ERPNext/HRMS.
Memerlukan **Frappe v15 + ERPNext v15 + HRMS v15**, Python 3.10+, dan perusahaan/payroll IDR.

## Fitur

- Master TER A/B/C PP 58/2023 lengkap: 44/40/41 lapisan, PTKP dan tarif Pasal 17.
- Gross dan gross-up penuh. Gross-up memeriksa tarif atas bruto setelah tunjangan.
- Rekonsiliasi Desember atau bulan resign; PKP dibulatkan ke bawah ke ribuan rupiah.
- Pengembalian lebih potong sebagai komponen tersendiri, bukan tunjangan negatif.
- Profil pajak pegawai per tahun, saldo awal migrasi dari pemberi kerja yang sama.
- Pemetaan komponen tunai, noncash, pengurang tahunan, nonobjek dan potongan lainnya.
- Snapshot kertas kerja pada setiap slip; register dapat diekspor melalui fitur report Frappe.
- Hitung ulang idempotent, proteksi duplikasi masa, dan pembatalan dari bulan terbaru.
- Payroll off-cycle (Gaji ke-13/bonus terpisah) dengan PPh21 atas total bruto satu masa.
- Koreksi Payroll Entry submitted (mis. Posting Date salah) tanpa input ulang komponen manual slip.
- Aktivasi per pegawai dan perusahaan; instalasi tidak mengaktifkan payroll otomatis.

## Baru di 0.12.0: Koreksi Payroll Entry

Payroll Entry submitted yang salah (misalnya Posting Date sehingga masa pajak salah) dapat
dikoreksi lewat tombol **Koreksi Payroll Entry**. Pilih nilai baru untuk field Payroll Entry
(Posting Date, Start/End Date, akun, dimensi), isi alasan, lalu jalankan. App melakukan cancel
dan amend dalam satu transaksi, dan **menyalin seluruh Salary Slip termasuk komponen yang
diinput manual**; PPh21 dan komponen berformula dihitung ulang sesuai tanggal baru. Slip lama
tetap tersimpan sebagai Cancelled. Ringkasan lama vs baru per pegawai tersedia di Payroll Entry
baru. [Cara pakai, batasan, dan upgrade 0.12.0](docs/UPGRADE_0_12.md).

## Riwayat 0.11.0: payroll off-cycle untuk Gaji ke-13

Gaji ke-13 atau bonus kini dapat dibayar dengan **slip dan Payroll Entry terpisah** dari gaji
reguler pada bulan yang sama. Centang **Off-Cycle PPh21** pada Additional Salary dan pada
Payroll Entry khusus. Slip off-cycle hanya berisi Additional Salary off-cycle, sedangkan slip
reguler tidak pernah mengambilnya. PPh21 dihitung atas **total bruto masa**: slip berikutnya
memotong PPh21 total masa dikurangi pajak yang sudah dipotong slip sebelumnya, dalam urutan
mana pun dan termasuk rekonsiliasi Desember. Pembatalan dalam satu masa dimulai dari urutan
terakhir. [Konfigurasi, contoh angka, dan upgrade 0.11.0](docs/UPGRADE_0_11.md).

## Riwayat 0.10.1: tombol Hitung Ulang PPh21

Pada Salary Slip draft yang sudah tersimpan dan memiliki profil PPh21, pengguna dengan
izin Write dapat menekan **Hitung Ulang PPh21** setelah menambah komponen manual.
Tombol menyimpan perubahan form melalui validasi HRMS, menghitung ulang pajak, total,
dan kertas kerja di server. Tetap berfungsi pada draft tanpa perubahan untuk membaca
Settings terbaru. Komponen manual wajib dipetakan di Settings. [Cara penggunaan](docs/KONFIGURASI.md#hitung-ulang-pph21-pada-draft).

## Riwayat 0.10.0: noncash hanya membutuhkan akun pasangan

Pada **Salary Component > Accounts**, gunakan satu baris per Company:
**Account** untuk akun beban dan **Akun Utang Noncash** untuk akun utang.
Tidak perlu master Salary Component pasangan atau baris potongan penyeimbang pada slip.
App memasukkan debit beban dan kredit utang langsung dalam Journal Entry Payroll Entry
standar yang sama. Bank Entry tetap sebesar gaji bersih. Komponen pajak tetap dipilih manual.

Migration menyalin akun pasangan lama hanya bila tidak ambigu; konflik dicatat dalam File
private. Slip submitted lama tetap memakai pasangan tersimpan; draft yang dihitung ulang
memakai akun langsung. [Konfigurasi dan upgrade 0.10.0](docs/UPGRADE_0_10.md).

## Riwayat 0.9.0: seluruh komponen pajak dipilih dari master yang ada

Settings menyediakan pilihan Tunjangan, Potongan dan Pengembalian PPh21. Pilih tiga master
berbeda; komponen yang sama dapat dipakai untuk peran yang sama pada banyak Settings.
Install, Save, dan migrate tidak membuat Salary Component baru. Nama slip mengikuti master
pilihan, tanpa tambahan ID Settings. COA tetap dari Accounts per Company pada komponen.
Profil pegawai memilih Settings, sehingga master yang sama melayani payroll berbagai
Salary Structure tanpa perlu ditambahkan sebagai baris struktur lagi.

Pilihan komponen pajak lama tetap tersimpan; penggantian diperbolehkan sebelum Settings dipakai slip submitted.
[Konfigurasi dan upgrade 0.9.0](docs/UPGRADE_0_9.md).

## Baru di 0.8.1: cleansing pasangan otomatis lama

Saat migrate, patch satu kali menghapus pasangan `PPh21 Utang Noncash [kode]` buatan app
yang belum dipakai. Link pasangan tersebut pada mapping dikosongkan untuk dipilih ulang
secara manual. Komponen yang masih direferensikan slip, struktur, Additional Salary,
formula, atau dokumen lain dipertahankan. Laporan JSON disimpan sebagai File private.
Komponen manual, komponen pajak, dan master Account tidak dihapus.
[Langkah update dan hasil cleansing](docs/CLEANSING_0_8_1.md).

## Riwayat 0.8.0 (pasangan digantikan akun langsung pada 0.10.0): pilih komponen pasangan noncash yang sudah ada

Pada detail mapping PPh21 Settings, pilih **Komponen Pasangan Noncash** dari Salary Component.
Save maupun migrate tidak lagi membuat pasangan noncash baru. Rilis 0.8.0 mempertahankan
pilihan lama; rilis 0.8.1 menambahkan cleansing terbatas sebagaimana dijelaskan di atas.

Pasangan harus Deduction khusus jurnal: Do Not Include in Total = 1 dan Accounting Entries = 0.
Nominal pasangan diisi app, bukan formula/Amount master. Potongan tunai BPJS pegawai tidak
boleh dipakai sebagai pasangan kontribusi perusahaan. Satu pasangan boleh dipakai beberapa
Settings/sumber; nominal beberapa sumber digabung menjadi satu baris pada slip.

Semua COA tetap dibaca dari Accounts Salary Component per Company; Settings tidak mempunyai
pilihan Account. Sejak 0.9.0, tiga komponen pajak juga dipilih manual; tidak dibuat per Settings.
[Konfigurasi dan upgrade 0.8.0](docs/UPGRADE_0_8.md).

## Tampilan kertas kerja 0.5.2

Salary Slip menampilkan ringkasan tunjangan, potongan, dan pengembalian. Tombol **Kertas Kerja
PPh 21** membuka tabel komponen, perhitungan TER atau rekonsiliasi tahunan, akumulasi, saldo
awal dan akun. Nominal menggunakan format rupiah Indonesia. JSON tetap disimpan sebagai data
audit, tetapi disembunyikan dari form. [Cara memakai dan upgrade](docs/KERTAS_KERJA.md).

## Riwayat hotfix 0.5.1: checkbox komponen noncash (digantikan 0.6.0)

Untuk mapping Taxable Noncash, kedua flag pengecualian diambil dari master Salary Component
sebelum total gaji dihitung, lalu diterapkan pada baris slip yang sedang dihitung. Ini mengatasi
baris Salary Structure/draft yang masih menyimpan nilai lama walaupun master sudah dicentang.
Master tetap harus mengaktifkan Do Not Include in Total dan Do Not Include in Accounting Entries;
Statistical Component harus tidak dicentang. Tidak menulis ulang struktur atau slip submitted.
Lihat [penanganan error noncash](docs/HOTFIX_0_5_1.md).

## Baru di 0.5.0: payroll cutoff dan masa pembayaran

Periode 26 Agustus–25 September 2026 dengan Posting Date 25 September 2026
menggunakan masa pajak **September 2026**. Start/End Date tetap menjadi periode kerja
HRMS untuk absensi/prorata. Isi Posting Date dengan tanggal pembayaran yang benar;
app tidak membaca tanggal Bank Payment/Payment Entry untuk menggeser masa secara otomatis.
Riwayat, saldo awal, pemilihan profil tahunan, kunci duplikasi, dan rekonsiliasi mengikuti masa pajak.
Slip submitted lama tetap memakai masa tersimpan dan tidak dihitung ulang saat upgrade.

Lihat [panduan upgrade dan contoh tanggal](docs/UPGRADE_0_5.md).

## Perbaikan 0.4.3

Pemilihan Employee pada profil individual/bulk dapat dipakai role khusus yang memiliki
izin baca Employee. Fungsi lookup tidak lagi mewajibkan HR Manager/System Manager;
izin dokumen dan User Permissions tetap diperiksa. Lihat [izin bulk](docs/BULK_PROFILE.md).

## Perbaikan 0.4.2

Memperbaiki error migrasi `rename_doc() got an unexpected keyword argument 'ignore_permissions'`
saat upgrade workspace. Deploy commit baru sebelum menjalankan ulang migrate; retry dengan
source 0.4.1 akan mengulang error. Petunjuk pemulihan ada di [panduan upgrade](docs/UPGRADE_0_4.md).

## Baru di 0.4.1

Label app/workspace menjadi **PPh 21**, dengan menu default di bawah **HR**. Upgrade
menamai ulang workspace lama sebelum sync agar tidak muncul dua menu. Nama teknis app
dan Module Def tetap untuk kompatibilitas instalasi.

## Baru di 0.4.0

Satu Company dapat memiliki beberapa **PPh21 Settings** bernama, misalnya **PUP - Kantor**
dan **PUP - Produksi**. Pilih Settings pada profil pegawai atau baris bulk. Setiap konfigurasi
baru memiliki komponen pajak tersendiri agar akun beban/utang tidak saling menimpa.
[Upgrade 0.4.0 dan migrasi data lama](docs/UPGRADE_0_4.md).

## Sebelumnya di 0.3.0

Tahun dipilih dari DocType **Fiscal Year**, bukan diketik sebagai angka. Tahun internal
diambil dari periode Januari-Desember. **NIK/NPWP opsional** pada profil dan bulk;
identitas kosong tidak memblokir payroll Normal. [Panduan upgrade 0.3.0](docs/UPGRADE_0_3.md).

## Form dan bulk profile

Form 2-3 kolom, kode komponen pada mapping, COA pada Salary Component, dan
[Bulk PPh21 Employee Tax Profile](docs/BULK_PROFILE.md) dengan default PTKP dari Employee.
Untuk site yang sudah terpasang, ikuti [panduan upgrade 0.12.0](docs/UPGRADE_0_12.md), [0.11.0](docs/UPGRADE_0_11.md) dan [0.10.0](docs/UPGRADE_0_10.md).

## Memasang ke Frappe Cloud

**Custom app memerlukan Private Bench Group.** Public/shared bench biasa hanya mendukung app
Marketplace yang tersedia. App ini belum diterbitkan di Marketplace.

1. Upload **isi root repository ini** ke repository GitHub milik Anda. Di root harus ada
   `pyproject.toml`, `README.md`, dan folder `frappe_hr_pph21/`—jangan bungkus satu folder tambahan.
2. Di Frappe Cloud, buka **Private Bench Group → Apps → Add App → Add from GitHub**.
3. Beri akses Frappe Cloud GitHub App ke repository, pilih branch `main`.
4. Pastikan bench mempunyai `frappe`, `erpnext`, `hrms`, semuanya branch/major **version-15**.
5. Deploy pembaruan bench ke **site staging**. Buka site → Apps → Install App → `frappe_hr_pph21`.
6. Jalankan [konfigurasi](docs/KONFIGURASI.md), lalu [uji penerimaan](docs/UAT.md).
7. Setelah hasil staging cocok dengan payroll pembanding, pasang versi yang sama di produksi.

Frappe Cloud memasang app dari GitHub, **bukan mengunggah ZIP langsung ke site**. Arsip ZIP
rilis berisi source untuk diunggah ke repository tersebut. Tidak diperlukan Server Script.

Panduan resmi: [Installing an app](https://docs.frappe.io/cloud/installing-an-app) dan
[Private benches](https://docs.frappe.io/cloud/benches).

## Instalasi bench mandiri

```sh
bench get-app --branch main https://github.com/ORGANISASI_ANDA/frappe-hr-pph21.git
bench --site SITE_ANDA install-app frappe_hr_pph21
bench --site SITE_ANDA migrate
bench build --app frappe_hr_pph21
```

Ganti placeholder dengan repository/site Anda. Jangan menjalankan `bench init` di bench produksi.
App memblokir instalasi bila major version tidak cocok atau ada app lain yang override `Salary Slip` atau `Payroll Entry`.

## Mulai konfigurasi

Buka workspace **HR > PPh 21** sebagai **HR Manager** atau **System Manager**:

1. Buat `PPh21 Settings`: nama konfigurasi, perusahaan, dan pemetaan seluruh komponen. Isi Account beban dan Akun Utang Noncash pada baris Accounts sumber noncash per Company. Pilih tiga komponen pajak yang sudah ada, lengkapi Accounts-nya per Company, lalu Save.
2. Buat `PPh21 Employee Tax Profile` per pegawai/tahun, pilih Settings dan Fiscal Year, isi PTKP, NIK/NPWP jika tersedia, Gross Up/Gross,
   dan saldo awal bila mulai di tengah tahun.
3. Aktifkan `PPh21 Enabled` pada Employee serta pengaturan perusahaan.
4. Jalankan payroll biasa. App menambahkan komponen pajak ke slip secara otomatis.

**Komponen sumber BPJS tetap pada Salary Structure. Komponen hasil pajak diisi app; jangan tambahkan pasangan noncash lama.**
Detail pemetaan BPJS, contoh setup, jurnal, dan saldo awal ada di [KONFIGURASI.md](docs/KONFIGURASI.md).
Panduan langkah demi langkah dengan kasus taxable/nonobjek, Gross/Gross Up, BPJS, THR,
dan masa terakhir ada di [STUDI_KASUS_PAYROLL.md](docs/STUDI_KASUS_PAYROLL.md).
Versi siap baca/cetak: [Panduan PDF 0.10.0](docs/Panduan_PPh21_Payroll_PT_PUP.pdf).

## Batas rilis 0.10.0

- Pegawai tetap untuk tujuan PPh 21, WP dalam negeri sepanjang tahun, fasilitas Normal. NIK/NPWP opsional; app tetap memakai tarif Normal.
- Tahun yang dibundel: **2024–2026**. Tahun lain diblokir sampai master diperbarui.
- **Satu Salary Slip per pegawai/perusahaan/masa pembayaran.** Periode kerja boleh lintas bulan (maksimum 31 hari); masa pajak mengikuti Posting Date. THR/bonus melalui Additional Salary ke slip tersebut.
  Gaji dan THR dalam dua slip terpisah/off-cycle belum didukung. Tidak mengubah transaksi lama otomatis.
- Tidak mencakup DTP, PPh 26, pegawai tidak tetap, pesangon final, gross-up sebagian,
  perubahan kewajiban pajak subjektif, rehire dalam tahun yang sama, dan penggabungan pemberi kerja lain.
- App menghitung pajak dari nominal BPJS yang sudah dihitung payroll. **Bukan kalkulator iuran BPJS**.
- Noncash membentuk debit beban dan kredit utang dalam jurnal payroll; tidak mengubah THP. Wajib melengkapi Account beban dan Akun Utang Noncash pada Salary Component sumber.
- Tidak mengirim data ke DJP, tidak memvalidasi NIK secara online, dan tidak menghasilkan XML Coretax/bukti potong resmi.
- Metode pembulatan nominal pajak wajib dicocokkan dengan hasil pelaporan yang digunakan PT PUP.
  Pilihan awal `Floor IDR`; tersedia `Half Up IDR`. PKP tetap floor ribuan rupiah.
- Lihat [VALIDASI.md](docs/VALIDASI.md) untuk pengujian yang telah/belum dilakukan.

## Pengembangan dan pengujian

```sh
python3 -m unittest discover -s tests -v
node --test tests/test_form_scripts.cjs
```

Untuk contract test menggunakan metode kalkulasi asli HRMS v15:

```sh
curl -L --fail https://raw.githubusercontent.com/frappe/hrms/2238ff627439b0ca0b02badbebed7ffd00273637/hrms/payroll/doctype/salary_slip/salary_slip.py -o /tmp/pph21-v15-salary-slip.py
HRMS_SALARY_SLIP_SOURCE=/tmp/pph21-v15-salary-slip.py python3 -m unittest discover -s tests -v
```

Tanpa variabel tersebut, contract test ditandai skipped; uji mesin tetap berjalan. CI memakai
commit sumber yang sama. Smoke test pada site testing yang sudah menginstal app:

```sh
bench --site SITE_TESTING run-tests --app frappe_hr_pph21 --module frappe_hr_pph21.tests.test_installation
```

Jangan mengaktifkan `allow_tests` di site produksi. Perubahan aturan pajak harus menjadi rilis
baru dengan versi/hash baru; snapshot slip submitted tidak ditulis ulang saat migrate.

## Sumber aturan

- [PP 58/2023](https://jdih.kemenkeu.go.id/dok/pp-58-tahun-2023), Lampiran A–C.
- [PMK 168/2023](https://jdih.kemenkeu.go.id/dok/pmk-168-tahun-2023), masa terakhir dan pengurangan.
- [Buku DJP PPh 21/26](https://static.pajak.go.id/download/kalkulator/Buku_PPh2126_Release_20240108.pdf).
- [Identitas NIK/NPWP dan tarif normal](https://www.pajak.go.id/en/node/104597).
- [HRMS v15 source](https://github.com/frappe/hrms/tree/version-15).

Lisensi MIT. Tidak ada kredensial, data pegawai, atau koneksi ke site produksi di repository ini.
# frappe-hr-pph21-15
