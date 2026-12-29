# Screen Translator

A Windows app that translates any text on the screen in real time: a picture, a video, a window that cannot be copied, the live captions of a Microsoft Teams meeting.

Text recognition and translation run on your own PC. Nothing that appears on the screen is sent to an online service; the internet is needed only once, to download the languages.

[Italiano](#italiano)

## What it does

- **Any area of the screen.** Draw a rectangle: what is written inside is read four times a second and translated.
- **Teams captions.** The window of the meeting and the area of its captions are found automatically. A caption grows while the person speaks: the app follows it and keeps one entry instead of repeating it.
- **Offline.** [Tesseract](https://github.com/tesseract-ocr/tesseract) reads the text, [Argos Translate](https://github.com/argosopentech/argos-translate) translates it, on the CPU: no graphics card needed.
- **Fast or accurate.** One slider chooses between speed and precision.
- **History.** Original and translation side by side, to be saved as a text file.
- The interface is in English and Italian.

## Run it from the source

You need Windows 10 or 11 and Python 3.12.

1. Install [Tesseract for Windows](https://github.com/UB-Mannheim/tesseract/wiki) with the languages you want to read.
2. In the folder of this repository:

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python ScreenTranslate.py
```

3. Draw the area to translate, choose the two languages and press **Install missing languages** the first time.

## Build the program

```powershell
pip install pyinstaller==6.12.0
pyinstaller --clean --noconfirm VisualTranslate.spec
```

The program is in `dist\Visual Translate`. To make a setup, copy the folder where Tesseract is installed here as `Tesseract-OCR` and compile `installer.iss` with [Inno Setup 6](https://jrsoftware.org/isinfo.php).

## How it is made

Everything is in `ScreenTranslate.py`.

| Part | What it does |
|---|---|
| `TeamsDetector` | finds the meeting window and the area of the captions with the Win32 API |
| `OCREngine` | prepares the picture (OpenCV, or Pillow without it) and reads it with Tesseract |
| `IncrementalTextTracker` | tells a text that is growing from a new one, and ignores small misreadings |
| `OCRWorker` | captures, reads and translates in a thread of its own, so the window never stops |
| `TranslationManager` | loads the languages of Argos Translate and keeps the translators ready |
| `VisualTranslateApp` | the window (tkinter) |

## Contributing

Issues and pull requests are welcome, in English or Italian. Useful things to work on: tests for `IncrementalTextTracker`, better reading of subtitles over moving pictures, more languages for the interface.

## Licence

[MIT](LICENSE). Tesseract, Argos Translate, OpenCV, Pillow, mss, NumPy and pytesseract are separate projects with their own licences. Microsoft Teams is a trademark of Microsoft; this project is not affiliated with Microsoft.

---

## Italiano

Un'app per Windows che traduce in tempo reale il testo di qualsiasi area dello schermo: un'immagine, un video, una finestra da cui non si può copiare, i sottotitoli di una riunione di Microsoft Teams.

Il riconoscimento del testo e la traduzione avvengono sul tuo PC. Niente di quello che appare sullo schermo viene mandato a un servizio online; internet serve una volta sola, per scaricare le lingue.

Per provarla: installa [Tesseract per Windows](https://github.com/UB-Mannheim/tesseract/wiki) con le lingue che vuoi leggere, poi

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python ScreenTranslate.py
```

Disegna l'area da tradurre, scegli le due lingue e la prima volta premi **Installa lingue mancanti**.
