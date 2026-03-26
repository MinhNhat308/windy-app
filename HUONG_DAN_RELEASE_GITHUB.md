# Huong dan release tren GitHub va cho ban tai 1 file de chay

## 1) Ban release ban moi (build tren GitHub)

1. Cap nhat version trong app_version.json, vi du: 1.0.1.
2. Cap nhat release_notes.txt cho noi dung ban moi.
3. Push code len nhanh chinh.
4. Tao tag va push tag:

```bash
git tag v1.0.1
git push origin v1.0.1
```

5. Vao tab Actions tren GitHub, cho workflow Build Windows Release chay xong.
6. Vao tab Releases, mo release tag vua tao va tai file zip:
   - Windy-VPT-Release-v1.0.1.zip

## 2) Ban gui cho ban cua ban

Gui link release hoac gui truc tiep file zip vua build.

## 3) Ban cua ban chi can bam 1 file la chay

1. Tai file zip ve may.
2. Giai nen file zip (Extract All).
3. Mo thu muc da giai nen.
4. Bam file:
   - Run Windy - VPT App.bat

File nay se tu dong mo app chinh: Windy - VPT App.exe.

## 4) Neu Windows chan app

- Neu hien SmartScreen: bam More info -> Run anyway.
- Neu antivirus canh bao file PyInstaller, can add exception cho thu muc app hoac ky so code-signing cho file exe de giam canh bao.
