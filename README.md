# YPMD (GUI + CLI)

YouTube single URL болон playlist URL-ээс audio/video татах нэг файлын хэрэгсэл.

Энэ төсөл нь:
- GUI (Tkinter) болон CLI-г нэг хөдөлгүүрээр ажиллуулна
- downloads.sqlite ашиглан video_id-оор өмнө татсаныг алгасна
- Windows дээр ffmpeg байхгүй бол bin/ руу автоматаар татаж задлана
- yt-dlp module байхгүй бол pip install -U yt-dlp гэж автоматаар суулгана

Анхаарах: Хэрэглээ нь тухайн платформын нөхцөл болон зохиогчийн эрхтэй холбоотой байж болно.

## Feature

- URL автоматаар танина: single эсвэл playlist
- Mark/Select дээр mass download (GUI)
- CLI дээр --all эсвэл --range 1-50 гэж сонгож татна
- Audio:
  - AAC 256 (M4A) (default)
  - MP3 192 (сонголтоор)
- Video:
  - MP4 merge
  - Video quality: best, 1080, 720, 480, 360
- Filename цэвэрлэлт:
  - OST, underscore, хашилт устгана
  - (), [], {}, 【】 доторх текстийг арилгана
  - Windows-д хориотой тэмдэгтийг _ болгоно
  - Давхардвал (2), (3) гэж автоматаар нэмнэ
- Metadata (audio дээр): artist, album, year, track (боломжтой үед)

## Requirements

- Python 3.10+
- ffmpeg
  - Windows: автоматаар татаж задлана (bin/ дотор)
  - Linux: package manager-ээр суулгана
- deno 

Deno шалгах:
deno --version

## Setup (Windows)

1) Repo-г татна
2) Terminal:

python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

3) Ажиллуулах:
GUI:
python app.py --gui

CLI:
python app.py --url "https://www.youtube.com/..." --out "./out" --all --workers 6

CLI video:
python app.py --url "https://www.youtube.com/..." --out "./out" --mode video --vquality 720 --all --workers 3

Deno суулгах
winget install DenoLand.Deno

## Setup (Linux)

1) ffmpeg суулгана

Debian/Ubuntu:
sudo apt update && sudo apt install -y ffmpeg

Fedora:
sudo dnf install -y ffmpeg

Arch:
sudo pacman -S ffmpeg

2) Repo-г татна:

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

3) Ажиллуулах:
GUI:
python app.py --gui

CLI audio:
python app.py --url "https://www.youtube.com/..." --out "./out" --all --workers 6

CLI video:
python app.py --url "https://www.youtube.com/..." --out "./out" --mode video --vquality 720 --all --workers 3

## CLI option

- --mode audio|video
- --aac256 (audio default)
- --mp3
- --vquality best|1080|720|480|360
- --all (playlist бүхийг татна)
- --range 1-50 (playlist хэсэгчлэн)
- --workers N (parallel)
- --out folder

Жишээ:
python app.py --url "..." --out "./out" --mode video --vquality 1080 --range 1-20 --workers 3

## Database

Output folder дотор downloads.sqlite үүснэ.
video_id бүртгэлтэй бол дараа дахиж татахгүй (skip(db)).

## Troubleshooting

- Signature/JS challenge warning их гарвал:
  pip install -U yt-dlp
  deno --version шалгах
- 429 rate limit гарвал:
  хэсэг хүлээгээд дахин оролдох
- Linux дээр GUI ажиллахгүй бол:
  tk package суулгах 
