"""Build one self-contained GrabDeck executable into dist/. Run on the target system."""
import os
from pathlib import Path

import deno
import PyInstaller.__main__

root = Path(__file__).resolve().parent.parent
os.chdir(root)
sep = os.pathsep
PyInstaller.__main__.run([
    "packaging/app.py", "--name=GrabDeck", "--onefile", "--windowed", "--noconfirm", "--clean",
    f"--paths={root}", f"--icon={root / 'packaging' / 'grabdeck.ico'}",
    f"--add-data={root / 'grabdeck' / 'web'}{sep}grabdeck/web",
    f"--add-data={root / 'extension'}{sep}extension",
    f"--add-binary={deno.find_deno_bin()}{sep}.",
    "--collect-all=yt_dlp_ejs", "--collect-submodules=yt_dlp", "--collect-data=imageio_ffmpeg",
    "--copy-metadata=yt-dlp",
])
