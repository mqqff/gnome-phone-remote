# Remote Control

Controller browser untuk laptop Fedora 45 dengan GNOME. Panel HP berisi trackpad, klik kiri dan kanan, tombol panah, Spasi, Enter, dua pintasan desktop, volume, Play/Pause, Next, Prev, dan kecerahan layar bawaan.

## Menjalankan

1. Sambungkan laptop dan HP ke jaringan Wi-Fi tepercaya yang sama.
2. Di terminal desktop laptop, buka folder proyek dan jalankan:

   ```bash
   /usr/bin/python3 controller.py
   ```

3. Izinkan akses keyboard dan mouse jika GNOME menampilkan dialog. Halaman **Pairing HP** terbuka di browser laptop. Jika perlu, buka tautan pairing yang muncul di terminal.
4. Scan QR di laptop dengan kamera bawaan HP. Buka tautan dari kamera untuk langsung masuk ke controller.

Geser jari di trackpad pada bagian paling bawah untuk menggerakkan kursor. Ketuk **Klik kiri** untuk memilih atau **Klik kanan** untuk membuka menu konteks. Tahan tombol panah atau Volume +/− untuk mengulang.

## Mengelola pairing

QR berlaku lima menit dan habis setelah sekali dipakai. Browser menyimpan izin untuk alamat laptop. Untuk memindahkan akses ke HP lain, pilih **Buat QR baru** lalu scan. Untuk memutus akses, pilih **Cabut izin HP**.

Jika sesi izin GNOME berakhir, pilih **Minta izin** di halaman yang sama. Tekan Ctrl+C di terminal untuk menghentikan controller.

Controller mendengarkan di alamat IPv4 Wi-Fi pada port TCP 8765. Halaman pairing hanya dapat diakses dari laptop dan memakai `qrencode-libs` untuk membuat QR. Koneksi HP memakai HTTP lokal, jadi gunakan Wi-Fi tepercaya. Perintah dari HP ditolak saat layar laptop terkunci.

Play/Pause, Next, dan Prev memakai pemutar media terakhir yang mendukung MPRIS. Kalau beberapa pemutar sudah terbuka saat controller dimulai, putar media pada aplikasi yang ingin dikendalikan.

## Pengujian

```bash
/usr/bin/python3 -m unittest -v
```
